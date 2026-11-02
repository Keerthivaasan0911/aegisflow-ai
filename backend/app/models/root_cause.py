"""SQLAlchemy model for automatic root-cause analyses (Phase 6.3).

When an ingested observation's stored prediction is HIGH risk, the
existing root-cause pipeline (RAG retrieval, then the configured LLM) is
run on it and the result is stored here: at most one analysis per
observation, tied to both the observation and the prediction it explains.

Like predictions, analyses live in their own table: telemetry rows hold
no derived values, and `Base.metadata.create_all()` adds new tables to an
existing database but never alters existing ones. Telemetry readings are
not copied here; they are reached through the `telemetry` relationship.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base

if TYPE_CHECKING:
    from app.models.prediction import TelemetryPrediction
    from app.models.telemetry import TelemetryRecord


class TelemetryRootCauseAnalysis(Base):
    """The automatic root-cause analysis of one high-risk observation."""

    __tablename__ = "telemetry_root_cause_analyses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # Both links are unique, required, and cascade on delete: one analysis per
    # observation, never without its observation or the prediction it explains.
    telemetry_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("telemetry_records.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    prediction_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("telemetry_predictions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )

    root_cause: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    recommended_actions: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    # [{"source": ..., "score": ...}], as returned by the root-cause service.
    retrieved_sources: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    llm_provider: Mapped[str] = mapped_column(String(64), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    telemetry: Mapped[TelemetryRecord] = relationship(back_populates="root_cause_analysis")
    prediction: Mapped[TelemetryPrediction] = relationship(back_populates="root_cause_analysis")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return (
            f"TelemetryRootCauseAnalysis(id={self.id!r}, telemetry_id={self.telemetry_id!r}, "
            f"prediction_id={self.prediction_id!r}, llm_provider={self.llm_provider!r})"
        )
