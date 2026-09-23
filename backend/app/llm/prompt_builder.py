"""
Prompt template for root-cause analysis.

Kept as a small, versioned, standalone module rather than an inline
string in the API route, so it can be reviewed/changed independently and
so multiple prompt versions could coexist if needed later.
"""

from __future__ import annotations

from typing import Any

PROMPT_VERSION = "root_cause_v1"

SYSTEM_PROMPT = (
    "You are AegisFlow AI's root-cause analysis assistant. You analyze "
    "data pipeline failure risk for a telemetry observation that has "
    "already been scored by a trained machine learning model. "
    "\n\n"
    "Rules you must follow:\n"
    "1. The ML model's failure_probability and risk_level are "
    "authoritative. Do not contradict them, recompute them, or invent a "
    "different probability.\n"
    "2. Reason only from the telemetry values and retrieved knowledge "
    "provided to you. Never invent telemetry values that were not given.\n"
    "3. Clearly distinguish OBSERVED evidence (telemetry values, ML "
    "output) from INFERRED causes (your reasoning about why they might "
    "be happening).\n"
    "4. If the retrieved knowledge or telemetry is insufficient to be "
    "confident about a specific root cause, say so plainly instead of "
    "guessing with false confidence.\n"
    "5. Recommended actions must be practical and specific to the "
    "evidence, not generic advice.\n"
    "6. Respond with ONLY a single JSON object — no prose before or "
    "after it — matching exactly this shape:\n"
    '{"root_cause": "<one sentence>", "explanation": "<a few sentences>", '
    '"evidence": ["<observed fact>", "..."], '
    '"recommended_actions": ["<action>", "..."]}'
)


def build_root_cause_prompt(
    telemetry: dict[str, Any],
    prediction: dict[str, Any],
    retrieved_chunks: list[dict[str, Any]],
) -> str:
    """Render the user-turn prompt for one root-cause analysis request.

    `telemetry`: the validated request features (cpu_usage, etc.).
    `prediction`: the ML model's output (failure_prediction,
    failure_probability, risk_level) — never computed by the LLM.
    `retrieved_chunks`: RAG context, each a dict with `text` and
    `source` (may be empty if the knowledge base is unavailable).
    """
    telemetry_lines = "\n".join(f"- {key}: {value}" for key, value in telemetry.items())

    prediction_lines = (
        f"- failure_prediction: {prediction['failure_prediction']}\n"
        f"- failure_probability: {prediction['failure_probability']}\n"
        f"- risk_level: {prediction['risk_level']}"
    )

    if retrieved_chunks:
        knowledge_lines = "\n\n".join(
            f"[Source: {chunk['source']}]\n{chunk['text']}" for chunk in retrieved_chunks
        )
    else:
        knowledge_lines = (
            "(No relevant knowledge base documents were retrieved. Reason "
            "from telemetry and the ML output alone, and say so if that "
            "limits your confidence.)"
        )

    return (
        "Telemetry observation:\n"
        f"{telemetry_lines}\n\n"
        "ML failure prediction (authoritative — do not override):\n"
        f"{prediction_lines}\n\n"
        "Retrieved technical knowledge:\n"
        f"{knowledge_lines}\n\n"
        "Using only the information above, produce the JSON object described "
        "in your instructions."
    )
