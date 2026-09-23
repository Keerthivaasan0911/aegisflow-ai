"""Pydantic schemas for root-cause analysis (Phase 4).

`RootCauseAnalysisRequest` reuses `PredictionRequest`'s telemetry fields
exactly (same validation) rather than duplicating them: the endpoint
computes the ML prediction itself, by reusing the existing prediction
service (`app.services.prediction_service`), instead of accepting a
client-supplied probability — the failure probability must always come
from the ML model, never from the LLM or the caller.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.prediction import PredictionRequest, PredictionResponse


class RootCauseAnalysisRequest(PredictionRequest):
    """Telemetry observation to analyze. Same fields/validation as PredictionRequest."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "cpu_usage": 92,
                "memory_usage": 88,
                "kafka_lag": 7500,
                "retry_count": 8,
                "processing_time": 420,
            }
        }
    )


class RetrievedSource(BaseModel):
    """One piece of retrieved knowledge-base context, for transparency."""

    source: str
    score: float


class RootCauseAnalysisResponse(BaseModel):
    """Structured root-cause analysis for one telemetry observation."""

    prediction: PredictionResponse = Field(
        ..., description="The authoritative ML prediction this analysis is based on."
    )
    root_cause: str
    explanation: str
    evidence: list[str]
    recommended_actions: list[str]
    retrieved_sources: list[RetrievedSource] = Field(
        default_factory=list,
        description="Knowledge-base documents used as context, if any (empty if the RAG index was unavailable).",
    )
    prompt_version: str = Field(
        ..., description="Identifies which prompt template produced this analysis."
    )
    llm_provider: str = Field(
        ...,
        description=(
            "Which LLM backend produced this analysis: 'mock' (deterministic "
            "development/testing fallback) or '' 'openai_compatible' (real local OpenAI-compatible LLM "
            "server). Mirrors the configured LLM_PROVIDER setting at request "
            "time — never fabricated."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "prediction": {
                    "failure_prediction": True,
                    "failure_probability": 0.8434,
                    "risk_level": "HIGH",
                },
                "root_cause": "Likely driven by Kafka consumer lag, with contributing elevated task retries/failures.",
                "explanation": (
                    "Kafka consumer lag is the most significant deviation from "
                    "normal in the observed telemetry. This is an inferred "
                    "interpretation, not a certainty."
                ),
                "evidence": [
                    "Observed kafka lag = 7500",
                    "Observed retry count = 8",
                    "ML model: failure_prediction=True, failure_probability=0.8434, risk_level=HIGH",
                ],
                "recommended_actions": [
                    "Compare message production rate vs. consumption rate for the affected topic.",
                    "Check consumer group health and rebalance frequency.",
                ],
                "retrieved_sources": [
                    {"source": "kafka_consumer_lag.md", "score": 0.41}
                ],
                "prompt_version": "root_cause_v1",
                "llm_provider": "mock",
            }
        }
    )
