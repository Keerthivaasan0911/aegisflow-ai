"""Server-side checks on the Copilot's model output (Phase 7).

Prompt instructions alone do not stop a model from inventing evidence, risk
figures or completed actions, so every reply is checked here before use:

- the reply must have the expected shape, or it is rejected outright and
  the Copilot answers from stored evidence instead;
- citations to evidence that is not in this response are removed, and
  evidence references in the answer text that do not exist are replaced;
- probability figures and risk levels that no stored prediction supports,
  and claims that an action was performed, are flagged as warnings;
- suggested actions are capped, and classified as routine or high-impact.

The checks for numbers and wording are deliberately simple pattern matches.
They flag likely problems; they cannot prove an answer correct.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.schemas.copilot import RiskSnapshot, SuggestedAction

MAX_ANSWER_CHARS = 3000
MAX_ACTIONS = 5
MAX_ACTION_CHARS = 300
MAX_RATIONALE_CHARS = 500
MAX_MODEL_LIMITATIONS = 4
MAX_LIMITATION_CHARS = 300
# A mentioned probability within this distance of a stored value counts as supported.
PROBABILITY_TOLERANCE = 0.006
UNVERIFIED_REFERENCE = "[unverified reference]"

# A dot belongs to the ID only when more ID characters follow ("x.md"),
# never when it ends a sentence ("see telemetry:12.").
EVIDENCE_REFERENCE = re.compile(
    r"\b(?:telemetry|prediction|alert|rca|kb):"
    r"[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*(?:#[0-9a-f]{8})?"
)

HIGH_IMPACT = re.compile(
    r"\b("
    r"restart\w*|reboot\w*|redeploy\w*|deploy\w*|roll(?:ing|ed)?\s*back|rollback|kill\w*|"
    r"terminat\w*|shut\w*\s*down|shutdown|stop(?:ping)?\s+the|delet\w*|drop\w*|truncat\w*|"
    r"purg\w*|wip\w*|eras\w*|overwrit\w*|repair\w*|migrat\w*|fail\s*over|failover|"
    r"scal(?:e|ing|ed)\s+(?:up|down|out|in)|disabl\w*|reset\w*|reconfigur\w*|"
    r"(?:change|modify|update|edit|adjust|increase|decrease|set)\w*\b[^.;\n]{0,40}?"
    r"\b(?:config\w*|setting\w*|parameter\w*)|"
    r"execut\w*|run\s+(?:a\s+|the\s+)?(?:sql|query|script|command)|alter\w*|flush\w*|"
    r"kubectl|sudo|rm\s+-"
    r")\b",
    re.IGNORECASE,
)

CLAIMED_EXECUTION = re.compile(
    r"\b(?:I|we)\s+(?:have\s+|'ve\s+|already\s+)?(?:restarted|rebooted|deleted|executed|ran|"
    r"applied|changed|modified|resolved|acknowledged|fixed|scaled|deployed|rolled back|cleared)\b",
    re.IGNORECASE,
)

_NUMBER = r"(\d{1,3}(?:\.\d+)?\s?%|\b[01]?\.\d{1,4}\b)"
PROBABILITY_MENTION = re.compile(
    r"(?:probability|likelihood|chance)[^.;\n]{0,40}?" + _NUMBER
    + r"|" + _NUMBER + r"[^.;\n]{0,20}?(?:probability|likelihood|chance)",
    re.IGNORECASE,
)
RISK_MENTION = re.compile(
    r"\b(LOW|MEDIUM|HIGH)[-\s]+risk\b"
    r"|\brisk(?:\s+level)?\s+(?:is\s+|was\s+|of\s+|:\s*)?(LOW|MEDIUM|HIGH)\b",
    re.IGNORECASE,
)
CURRENT_RISK = re.compile(
    r"\b(?:currently|now|at present)\b[^.;\n]{0,40}?\b(LOW|MEDIUM|HIGH)\b", re.IGNORECASE
)


class CopilotOutputError(ValueError):
    """The model's reply cannot be used at all."""


@dataclass(frozen=True)
class ValidatedOutput:
    answer: str
    cited_evidence_ids: list[str]
    suggested_actions: list[SuggestedAction]
    limitations: list[str]
    warnings: list[str]


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def classify_impact(action: str) -> str:
    """'high_impact' for actions that change or restart something, else 'routine'."""
    return "high_impact" if HIGH_IMPACT.search(action) else "routine"


def make_action(action: str, rationale: str, evidence_ids: list[str]) -> SuggestedAction:
    impact = classify_impact(action)
    return SuggestedAction(
        action=_clip(action, MAX_ACTION_CHARS),
        rationale=_clip(rationale, MAX_RATIONALE_CHARS),
        evidence_ids=evidence_ids,
        impact=impact,  # type: ignore[arg-type]
        requires_human_approval=impact == "high_impact",
    )


def _as_probability(text: str) -> float:
    text = text.strip()
    return float(text.rstrip("%").strip()) / 100 if text.endswith("%") else float(text)


def check_claims(
    answer: str,
    risk: RiskSnapshot | None,
    stored_probabilities: set[float],
    stored_levels: set[str],
) -> list[str]:
    """Warnings for figures, risk levels and actions the evidence does not support."""
    warnings: list[str] = []

    unsupported = []
    for match in PROBABILITY_MENTION.finditer(answer):
        raw = next(group for group in match.groups() if group)
        value = _as_probability(raw)
        if not any(abs(value - p) <= PROBABILITY_TOLERANCE for p in stored_probabilities):
            unsupported.append(raw.strip())
    if unsupported:
        warnings.append(
            "The answer mentions probability figure(s) that match no stored prediction: "
            + ", ".join(dict.fromkeys(unsupported))
            + ". Only the stored ML prediction is authoritative."
        )

    mentioned = {
        (match.group(1) or match.group(2)).upper() for match in RISK_MENTION.finditer(answer)
    }
    if mentioned - stored_levels:
        warnings.append(
            "The answer mentions risk level(s) not found in any stored prediction: "
            + ", ".join(sorted(mentioned - stored_levels))
            + "."
        )
    if risk is not None:
        current = {match.group(1).upper() for match in CURRENT_RISK.finditer(answer)}
        if current - {risk.risk_level}:
            warnings.append(
                f"The answer describes the current risk differently from the stored ML "
                f"prediction, which is {risk.risk_level}. The stored prediction is authoritative."
            )

    if CLAIMED_EXECUTION.search(answer):
        warnings.append(
            "The answer claims that an action was performed. The Copilot cannot perform "
            "actions; nothing was executed."
        )
    return warnings


def validate_model_output(
    raw: Any,
    valid_ids: set[str],
    risk: RiskSnapshot | None,
    stored_probabilities: set[float],
    stored_levels: set[str],
) -> ValidatedOutput:
    """Check and clean a model reply, or raise CopilotOutputError."""
    if not isinstance(raw, dict):
        raise CopilotOutputError("The reply is not a JSON object.")
    answer = raw.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        raise CopilotOutputError("The reply has no answer.")
    cited = raw.get("cited_evidence_ids")
    if not isinstance(cited, list) or not all(isinstance(c, str) for c in cited):
        raise CopilotOutputError("The reply's cited_evidence_ids is not a list of strings.")
    raw_actions = raw.get("suggested_actions")
    if not isinstance(raw_actions, list):
        raise CopilotOutputError("The reply's suggested_actions is not a list.")

    warnings: list[str] = []

    kept = [c for c in dict.fromkeys(cited) if c in valid_ids]
    dropped = [c for c in dict.fromkeys(cited) if c not in valid_ids]

    unknown_in_text: list[str] = []

    def replace(match: re.Match[str]) -> str:
        if match.group(0) in valid_ids:
            return match.group(0)
        unknown_in_text.append(match.group(0))
        return UNVERIFIED_REFERENCE

    answer = EVIDENCE_REFERENCE.sub(replace, _clip(answer, MAX_ANSWER_CHARS))
    invented = list(dict.fromkeys([*dropped, *unknown_in_text]))
    if invented:
        warnings.append(
            f"Removed {len(invented)} reference(s) to evidence that does not exist: "
            + ", ".join(invented[:5])
            + "."
        )

    warnings.extend(check_claims(answer, risk, stored_probabilities, stored_levels))

    actions: list[SuggestedAction] = []
    skipped = 0
    for item in raw_actions[:MAX_ACTIONS]:
        if isinstance(item, str) and item.strip():
            text, rationale, ids = item, "", []
        elif (
            isinstance(item, dict)
            and isinstance(item.get("action"), str)
            and item["action"].strip()
        ):
            text = item["action"]
            rationale = item.get("rationale") if isinstance(item.get("rationale"), str) else ""
            ids = item.get("evidence_ids") if isinstance(item.get("evidence_ids"), list) else []
        else:
            skipped += 1
            continue
        supported = [i for i in ids if isinstance(i, str) and i in valid_ids]
        actions.append(make_action(text, rationale, supported))
    if len(raw_actions) > MAX_ACTIONS:
        warnings.append(f"Only the first {MAX_ACTIONS} suggested actions are shown.")
    if skipped:
        warnings.append(
            f"Ignored {skipped} suggested action(s) that were not in the expected form."
        )
    if any(a.impact == "high_impact" for a in actions):
        warnings.append(
            "Some suggested actions would change or restart production systems; they need "
            "explicit human approval and have not been carried out."
        )

    raw_limitations = raw.get("limitations")
    limitations = [
        _clip(item, MAX_LIMITATION_CHARS)
        for item in (raw_limitations if isinstance(raw_limitations, list) else [])
        if isinstance(item, str) and item.strip()
    ][:MAX_MODEL_LIMITATIONS]

    return ValidatedOutput(
        answer=answer,
        cited_evidence_ids=kept,
        suggested_actions=actions,
        limitations=limitations,
        warnings=warnings,
    )
