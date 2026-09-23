"""
Mock LLM provider.

A deterministic, rule-based stand-in for Qwen 3, used by default (see
`Settings.llm_provider`, default `"mock"`) and in all automated tests so
nothing in this project requires a running LLM server to be exercised.
It reasons directly over the structured `context` dict (not the
free-text prompt) — telemetry, the ML prediction, and retrieved
knowledge-base sources — using fixed thresholds, so its output is
reproducible and inspectable.

This is intentionally simple: it is NOT meant to demonstrate the quality
of real root-cause reasoning, only to prove the request/response
contract (`app.schemas.root_cause`) and the surrounding architecture
work end to end without Qwen 3 actually running. Per the project's
architecture rules, this mock is a development/testing fallback ONLY —
it never replaces Qwen 3 as the intended production reasoning engine,
and no other production LLM is introduced.
"""

from __future__ import annotations

from typing import Any

from app.llm.base import LLMService

# Fixed thresholds used only by the mock to decide which signals to call
# out — not related to, and not a substitute for, the ML model's own
# thresholds (see app/ml/predictor.py), which remain authoritative for
# the actual probability/risk level.
HIGH_CPU = 80.0
HIGH_MEMORY = 80.0
HIGH_KAFKA_LAG = 1000
HIGH_RETRY_COUNT = 3
HIGH_PROCESSING_TIME = 300.0

CATEGORY_LABELS = {
    "cpu": "CPU resource pressure",
    "memory": "memory resource pressure",
    "kafka_lag": "Kafka consumer lag",
    "retry_count": "elevated task retries/failures",
    "processing_time": "processing time degradation",
}

CATEGORY_ACTIONS = {
    "cpu": [
        "Check for CPU-intensive operations or noisy-neighbor contention on the pipeline's compute nodes.",
        "Determine whether this is sustained workload growth (needs more capacity) or an inefficient operation (needs optimization).",
    ],
    "memory": [
        "Check for OOM-kill events in container/orchestrator logs around this time window.",
        "Look for data skew (a few unusually large records/partitions) or unbounded buffers.",
    ],
    "kafka_lag": [
        "Compare message production rate vs. consumption rate for the affected topic.",
        "Check consumer group health and rebalance frequency; consider scaling out consumers.",
    ],
    "retry_count": [
        "Inspect recent error logs/stack traces to see if failures are transient or persistent.",
        "If failures correlate with resource pressure, address that first rather than just retrying.",
    ],
    "processing_time": [
        "Compare current processing time against the historical baseline for the same task/data volume.",
        "Profile the task to find which stage is contributing most of the added time.",
    ],
}


def _score_signals(telemetry: dict[str, Any]) -> list[tuple[str, float]]:
    """Return (category, excess_ratio) for telemetry fields over threshold."""
    scored: list[tuple[str, float]] = []

    def add(category: str, value: float | None, threshold: float) -> None:
        if value is not None and threshold > 0 and value > threshold:
            scored.append((category, value / threshold))

    add("cpu", telemetry.get("cpu_usage"), HIGH_CPU)
    add("memory", telemetry.get("memory_usage"), HIGH_MEMORY)
    add("kafka_lag", telemetry.get("kafka_lag"), HIGH_KAFKA_LAG)
    add("retry_count", telemetry.get("retry_count"), HIGH_RETRY_COUNT)
    add("processing_time", telemetry.get("processing_time"), HIGH_PROCESSING_TIME)

    return sorted(scored, key=lambda item: item[1], reverse=True)


class MockLLMService(LLMService):
    """Deterministic rule-based root-cause analysis, no network required."""

    def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        telemetry = context.get("telemetry", {})
        prediction = context.get("prediction", {})
        retrieved_chunks = context.get("retrieved_chunks", [])

        signals = _score_signals(telemetry)

        evidence = [
            f"Observed {field.replace('_', ' ')} = {value}"
            for field, value in telemetry.items()
        ]
        evidence.append(
            f"ML model: failure_prediction={prediction.get('failure_prediction')}, "
            f"failure_probability={prediction.get('failure_probability')}, "
            f"risk_level={prediction.get('risk_level')}"
        )

        if not signals:
            root_cause = "No single telemetry signal is clearly abnormal."
            explanation = (
                "None of the observed telemetry values exceed this analysis's "
                "reference thresholds. The ML model's prediction should be "
                "treated as the primary signal here; there isn't enough "
                "evidence in the telemetry alone to point to a specific "
                "inferred cause."
            )
            recommended_actions = [
                "Monitor the pipeline for trend changes rather than reacting "
                "to a single observation.",
            ]
        else:
            top_category, _ = signals[0]
            secondary = [CATEGORY_LABELS[c] for c, _ in signals[1:3]]

            root_cause = (
                f"Likely driven by {CATEGORY_LABELS[top_category]}"
                + (f", with contributing {', '.join(secondary)}" if secondary else "")
                + "."
            )
            explanation = (
                f"{CATEGORY_LABELS[top_category].capitalize()} is the most "
                "significant deviation from normal in the observed telemetry "
                "for this request. This is an INFERRED interpretation based "
                "on which metrics exceed reference thresholds, not a "
                "certainty — the ML model's failure_probability and "
                "risk_level remain the authoritative risk assessment."
            )
            recommended_actions = list(CATEGORY_ACTIONS[top_category])

        if retrieved_chunks:
            sources = sorted({chunk["source"] for chunk in retrieved_chunks})
            evidence.append(
                f"Retrieved {len(retrieved_chunks)} relevant knowledge-base "
                f"excerpt(s) from: {', '.join(sources)}."
            )
        else:
            evidence.append(
                "No knowledge-base context was retrieved for this request; "
                "analysis relies on telemetry and the ML prediction alone."
            )

        return {
            "root_cause": root_cause,
            "explanation": explanation,
            "evidence": evidence,
            "recommended_actions": recommended_actions,
        }
