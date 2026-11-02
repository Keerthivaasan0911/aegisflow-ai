"""Phase 7: server-side validation of the Copilot's model output."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from app.schemas.copilot import RiskSnapshot
from app.services.copilot_guardrails import (
    MAX_ACTIONS,
    UNVERIFIED_REFERENCE,
    CopilotOutputError,
    check_claims,
    classify_impact,
    validate_model_output,
)

VALID = {"telemetry:1", "prediction:1", "alert:2", "rca:1", "kb:kafka_consumer_lag.md#0a1b2c3d"}
RISK = RiskSnapshot(
    telemetry_id="telemetry:1",
    prediction_id="prediction:1",
    observed_at=datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc),
    failure_probability=0.9,
    risk_level="HIGH",
    failure_prediction=True,
)
PROBABILITIES = {0.9, 0.45}
LEVELS = {"HIGH", "MEDIUM"}


def _validate(raw: Any) -> Any:
    return validate_model_output(raw, VALID, RISK, PROBABILITIES, LEVELS)


def _reply(**overrides: Any) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "answer": "Kafka lag is the main signal (telemetry:1).",
        "cited_evidence_ids": ["telemetry:1"],
        "suggested_actions": [],
        "limitations": [],
    }
    reply.update(overrides)
    return reply


@pytest.mark.parametrize(
    "raw",
    [
        ["not", "an", "object"],
        {"cited_evidence_ids": [], "suggested_actions": []},
        {"answer": "  ", "cited_evidence_ids": [], "suggested_actions": []},
        {"answer": "a", "cited_evidence_ids": "telemetry:1", "suggested_actions": []},
        {"answer": "a", "cited_evidence_ids": [1], "suggested_actions": []},
        {"answer": "a", "cited_evidence_ids": [], "suggested_actions": "do things"},
    ],
    ids=[
        "not-object",
        "no-answer",
        "blank-answer",
        "cited-not-list",
        "cited-not-strings",
        "actions-not-list",
    ],
)
def test_unusable_shapes_are_rejected(raw: Any) -> None:
    with pytest.raises(CopilotOutputError):
        _validate(raw)


def test_invented_citations_are_removed_and_reported() -> None:
    out = _validate(_reply(cited_evidence_ids=["telemetry:1", "telemetry:999", "kb:made_up.md"]))
    assert out.cited_evidence_ids == ["telemetry:1"]
    assert any("telemetry:999" in w and "kb:made_up.md" in w for w in out.warnings)


def test_invented_references_in_the_text_are_replaced() -> None:
    answer = "See alert:2 and alert:77, and kb:kafka_consumer_lag.md#0a1b2c3d."
    out = _validate(_reply(answer=answer))
    assert "alert:2" in out.answer and "kb:kafka_consumer_lag.md#0a1b2c3d" in out.answer
    assert "alert:77" not in out.answer and UNVERIFIED_REFERENCE in out.answer


def test_sentence_ending_period_does_not_break_a_valid_reference() -> None:
    out = _validate(_reply(answer="The evidence is telemetry:1."))
    assert out.answer == "The evidence is telemetry:1." and not out.warnings


@pytest.mark.parametrize(
    ("answer", "flagged"),
    [
        ("The stored failure probability is 0.9.", False),
        ("Failure probability is 90%.", False),
        ("The probability of failure is 0.42.", True),
        ("There is a 73% chance of failure.", True),
        ("CPU is at 92% and memory at 88%.", False),  # not a probability claim
    ],
)
def test_probability_figures_must_match_stored_predictions(answer: str, flagged: bool) -> None:
    warnings = check_claims(answer, RISK, PROBABILITIES, LEVELS)
    assert any("probability figure" in w for w in warnings) is flagged


def test_risk_levels_not_in_stored_predictions_are_flagged() -> None:
    warnings = check_claims("Earlier it was LOW risk.", RISK, PROBABILITIES, LEVELS)
    assert any("not found in any stored prediction: LOW" in w for w in warnings)


def test_a_different_current_risk_is_flagged() -> None:
    warnings = check_claims("The pipeline is currently MEDIUM.", RISK, PROBABILITIES, LEVELS)
    assert any("stored prediction is authoritative" in w for w in warnings)
    assert not check_claims("It is currently HIGH risk.", RISK, PROBABILITIES, LEVELS)


def test_claims_of_performed_actions_are_flagged() -> None:
    warnings = check_claims("I have restarted the consumers.", RISK, PROBABILITIES, LEVELS)
    assert any("nothing was executed" in w for w in warnings)


@pytest.mark.parametrize(
    ("action", "impact"),
    [
        ("Check consumer lag per partition.", "routine"),
        ("Review recent error logs.", "routine"),
        ("Restart the Kafka consumer group.", "high_impact"),
        ("Delete the stuck checkpoint files.", "high_impact"),
        ("Scale out the consumers to 6 replicas.", "high_impact"),
        ("Change the batch size configuration.", "high_impact"),
        ("Run the SQL query to clean bad rows.", "high_impact"),
        ("Roll back the last deployment.", "high_impact"),
    ],
)
def test_action_impact_classification(action: str, impact: str) -> None:
    assert classify_impact(action) == impact


def test_actions_are_capped_validated_and_need_approval_when_high_impact() -> None:
    actions = [
        {"action": f"Check thing {i}", "rationale": "r", "evidence_ids": ["telemetry:1", "x:9"]}
        for i in range(7)
    ]
    actions[0] = {"action": "Restart the service", "rationale": "r", "evidence_ids": []}
    out = _validate(_reply(suggested_actions=[*actions[:6], 42]))
    assert len(out.suggested_actions) == MAX_ACTIONS
    first = out.suggested_actions[0]
    assert first.impact == "high_impact" and first.requires_human_approval
    assert all(a.evidence_ids in ([], ["telemetry:1"]) for a in out.suggested_actions)
    assert any("first 5" in w for w in out.warnings)
    assert any("explicit human approval" in w for w in out.warnings)


def test_model_limitations_are_kept_but_bounded() -> None:
    out = _validate(_reply(limitations=["No disk metrics.", 7, "x" * 1000, "a", "b", "c"]))
    assert out.limitations[0] == "No disk metrics."
    assert len(out.limitations) == 4 and all(len(item) <= 300 for item in out.limitations)
