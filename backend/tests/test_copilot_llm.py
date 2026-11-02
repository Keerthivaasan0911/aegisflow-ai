"""Phase 7: the Copilot's use of the LLM layer.

The Copilot shares the provider's HTTP and JSON handling with root-cause
analysis but has its own system prompt and reply validation. The RCA
contract itself is pinned in test_llm_provider_contract.py.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.llm.base import LLMResponseError, LLMService, LLMUnavailableError
from app.llm.copilot_prompt import (
    COPILOT_PROMPT_VERSION,
    COPILOT_SYSTEM_PROMPT,
    PROMPT_MAX_OBSERVATIONS,
    build_copilot_prompt,
)
from app.llm.mock_provider import MockLLMService
from app.llm.openai_compatible_provider import OpenAICompatibleProvider
from app.llm.prompt_builder import SYSTEM_PROMPT

VALID_REPLY = {
    "answer": "Lag is high.",
    "cited_evidence_ids": ["telemetry:1"],
    "suggested_actions": [],
    "limitations": [],
}


def _recorder(content: str, calls: list[dict[str, Any]]) -> Any:
    def post(url: str, *, json: dict[str, Any], timeout: float) -> httpx.Response:
        calls.append(json)
        body = {"choices": [{"message": {"content": content}}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    return post


@pytest.fixture
def provider() -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(base_url="http://llm.test/v1", model="phi-4-test", timeout=5)


def test_copilot_request_uses_its_own_system_prompt(
    provider: OpenAICompatibleProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(httpx, "post", _recorder(json.dumps(VALID_REPLY), calls))

    assert provider.generate_copilot_answer("Q", {}) == VALID_REPLY
    messages = calls[0]["messages"]
    assert messages[0] == {"role": "system", "content": COPILOT_SYSTEM_PROMPT}
    assert messages[1] == {"role": "user", "content": "Q"}
    assert COPILOT_SYSTEM_PROMPT != SYSTEM_PROMPT
    assert calls[0]["temperature"] == 0.2 and calls[0]["model"] == "phi-4-test"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("plain prose, no JSON", "not valid JSON"),
        (json.dumps(["a", "list"]), "not a JSON object"),
        (json.dumps({"answer": "only an answer"}), "missing required key"),
    ],
)
def test_copilot_rejects_unusable_replies(
    provider: OpenAICompatibleProvider, monkeypatch: pytest.MonkeyPatch, content: str, message: str
) -> None:
    monkeypatch.setattr(httpx, "post", _recorder(content, []))
    with pytest.raises(LLMResponseError, match=message):
        provider.generate_copilot_answer("Q", {})


def test_copilot_accepts_a_fenced_reply(
    provider: OpenAICompatibleProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    fenced = "```json\n" + json.dumps(VALID_REPLY) + "\n```"
    monkeypatch.setattr(httpx, "post", _recorder(fenced, []))
    assert provider.generate_copilot_answer("Q", {})["answer"] == "Lag is high."


def test_copilot_maps_http_failures_to_unavailable(
    provider: OpenAICompatibleProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(url: str, *, json: dict[str, Any], timeout: float) -> httpx.Response:
        raise httpx.ConnectError("refused", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", refused)
    with pytest.raises(LLMUnavailableError):
        provider.generate_copilot_answer("Q", {})


def test_providers_without_copilot_support_report_unavailable() -> None:
    class AnalysisOnly(LLMService):
        def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
            return {}

    with pytest.raises(LLMUnavailableError, match="does not support Copilot"):
        AnalysisOnly().generate_copilot_answer("Q", {})


def _context(**overrides: Any) -> dict[str, Any]:
    context: dict[str, Any] = {
        "question": "Why is it HIGH?",
        "history": [],
        "risk_snapshot": {
            "telemetry_id": "telemetry:3",
            "prediction_id": "prediction:3",
            "observed_at": "2026-10-07T09:02:00+00:00",
            "failure_probability": 0.9,
            "risk_level": "HIGH",
        },
        "trend": {"direction": "worsening", "basis": "b"},
        "observations": [
            {
                "id": "telemetry:3",
                "prediction_id": "prediction:3",
                "observed_at": "2026-10-07T09:02:00+00:00",
                "cpu_utilization": 50,
                "memory_utilization": 50,
                "kafka_lag": 7500,
                "retry_count": 1,
                "processing_time_seconds": 100,
                "task_failures": 0,
                "pipeline_status": "running",
                "risk_level": "HIGH",
                "failure_probability": 0.9,
            }
        ],
        "alerts": [],
        "rca": None,
        "knowledge": [],
        "evidence_ids": ["telemetry:3", "prediction:3"],
    }
    context.update(overrides)
    return context


def test_mock_copilot_is_deterministic_and_cites_only_valid_ids() -> None:
    mock = MockLLMService()
    first = mock.generate_copilot_answer("", _context())
    assert first == mock.generate_copilot_answer("", _context())
    assert set(first["cited_evidence_ids"]) <= {"telemetry:3", "prediction:3"}
    assert "HIGH" in first["answer"] and "0.9" in first["answer"]


def test_mock_copilot_without_a_prediction_states_no_risk() -> None:
    reply = MockLLMService().generate_copilot_answer("", _context(risk_snapshot=None))
    assert "no current risk" in reply["answer"].lower()


def test_prompt_is_versioned_bounded_and_lists_valid_ids() -> None:
    observations = [
        dict(_context()["observations"][0], id=f"telemetry:{i}", prediction_id=f"prediction:{i}")
        for i in range(50)
    ]
    history = [{"role": "operator", "content": "x" * 2000}] * 6
    prompt = build_copilot_prompt(
        _context(
            observations=observations,
            history=history,
            question="q" * 1000,
            knowledge=[
                {"id": f"kb:d{i}.md#00000000", "source": "d.md", "score": 0.5, "text": "t" * 5000}
                for i in range(3)
            ],
            evidence_ids=[o["id"] for o in observations],
        )
    )
    assert COPILOT_PROMPT_VERSION == "copilot_v1"
    assert prompt.count("- telemetry:") == PROMPT_MAX_OBSERVATIONS  # newest only
    assert f"({50 - PROMPT_MAX_OBSERVATIONS} older observation(s) not listed.)" in prompt
    assert "telemetry:49" in prompt.split("Valid evidence IDs:")[1]
    assert len(prompt) < 12_000  # bounded although every input is at its maximum
    assert "not evidence" in prompt  # history is labelled as context only
