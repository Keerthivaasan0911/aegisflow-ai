"""Pydantic schemas for the operations Copilot (Phase 7).

The Copilot answers an operator's question about one pipeline from stored
evidence. Everything that describes risk comes from stored ML predictions,
never from the language model: `risk_snapshot` and `trend` are computed by
the server, and the model's answer is checked against the evidence before it
is returned.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_PIPELINE_ID_CHARS = 255
MAX_QUESTION_CHARS = 1000
MAX_HISTORY_TURNS = 6
MAX_HISTORY_CHARS = 2000
DEFAULT_OBSERVATION_WINDOW = 20
MAX_OBSERVATION_WINDOW = 50

RiskLevelName = Literal["LOW", "MEDIUM", "HIGH"]
TrendDirection = Literal["improving", "worsening", "stable", "insufficient_data"]
EvidenceKind = Literal["telemetry", "prediction", "alert", "rca", "knowledge"]
# What kind of statement a piece of evidence supports.
EvidenceCategory = Literal["observed", "ml_prediction", "rca_conclusion", "retrieved_knowledge"]


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------


class CopilotTurn(BaseModel):
    """One earlier turn, kept by the browser. Conversation context only:
    never treated as evidence."""

    role: Literal["operator", "copilot"]
    content: str = Field(..., min_length=1, max_length=MAX_HISTORY_CHARS)


class CopilotRequest(BaseModel):
    pipeline_id: str = Field(..., min_length=1, max_length=MAX_PIPELINE_ID_CHARS)
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_CHARS)
    history: list[CopilotTurn] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)
    observation_window: int = Field(
        DEFAULT_OBSERVATION_WINDOW, ge=1, le=MAX_OBSERVATION_WINDOW
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "pipeline_id": "orders_pipeline",
                "question": "Why is this pipeline showing HIGH risk?",
                "history": [],
                "observation_window": 20,
            }
        }
    )

    @field_validator("pipeline_id", "question")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped


# ---------------------------------------------------------------------------
# Evidence (built by the server from stored records)
# ---------------------------------------------------------------------------


class RiskSnapshot(BaseModel):
    """The latest observation's stored ML prediction, copied as stored."""

    telemetry_id: str
    prediction_id: str
    observed_at: datetime
    failure_probability: float
    risk_level: RiskLevelName
    failure_prediction: bool
    source: Literal["stored_ml_prediction"] = "stored_ml_prediction"


class PredictionTrend(BaseModel):
    """Transparent summary of stored predictions; not a risk score."""

    observation_count: int
    prediction_count: int
    risk_counts: dict[str, int]
    earliest_observed_at: datetime | None
    latest_observed_at: datetime | None
    direction: TrendDirection
    basis: str


class EvidenceFact(BaseModel):
    label: str
    value: str


class EvidenceItem(BaseModel):
    """One piece of evidence the answer may cite, by `id`."""

    id: str
    kind: EvidenceKind
    category: EvidenceCategory
    title: str
    summary: str
    observed_at: datetime | None = None
    facts: list[EvidenceFact] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Response
# ---------------------------------------------------------------------------


class SuggestedAction(BaseModel):
    """Advice for a human to review. Never executed by AegisFlow."""

    action: str
    rationale: str
    evidence_ids: list[str]
    impact: Literal["routine", "high_impact"]
    requires_human_approval: bool


class CopilotResponse(BaseModel):
    pipeline_id: str
    question: str
    answer: str
    answer_source: Literal["llm", "evidence_only"]
    risk_snapshot: RiskSnapshot | None
    trend: PredictionTrend
    evidence: list[EvidenceItem]
    cited_evidence_ids: list[str]
    suggested_actions: list[SuggestedAction]
    limitations: list[str]
    warnings: list[str]
    llm_provider: str
    prompt_version: str
    generated_at: datetime
