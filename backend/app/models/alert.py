"""SQLAlchemy model for pipeline alerts (Phase 6.5).

An alert represents a HIGH-risk condition persisting on one pipeline. It
is opened by the first observation whose stored prediction is HIGH, updated
by further HIGH observations, and resolved either automatically, after a
configured number of consecutive non-HIGH predictions, or manually.

At most one alert per pipeline is active (open or acknowledged) at a time.
That is enforced by a partial unique index, so it holds even when several
ingestion requests for one pipeline run concurrently.

Alerts reference telemetry with ON DELETE SET NULL rather than CASCADE: an
alert is history, and should outlive any future telemetry retention.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

ACTIVE_STATUSES = ("open", "acknowledged")
_ACTIVE_CONDITION = text("status IN ('open', 'acknowledged')")


class PipelineAlert(Base):
    """A HIGH-risk condition on one pipeline, from open to resolved."""

    __tablename__ = "pipeline_alerts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'acknowledged', 'resolved')", name="ck_pipeline_alerts_status"
        ),
        CheckConstraint(
            "resolution IS NULL OR resolution IN ('auto', 'manual')",
            name="ck_pipeline_alerts_resolution",
        ),
        # One active alert per pipeline, enforced by the database.
        Index(
            "uq_pipeline_alerts_one_active",
            "pipeline_id",
            unique=True,
            postgresql_where=_ACTIVE_CONDITION,
            sqlite_where=_ACTIVE_CONDITION,
        ),
        Index("ix_pipeline_alerts_pipeline_status", "pipeline_id", "status"),
        Index("ix_pipeline_alerts_opened_at", "opened_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    pipeline_id: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)

    first_telemetry_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("telemetry_records.id", ondelete="SET NULL"), nullable=True
    )
    last_telemetry_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("telemetry_records.id", ondelete="SET NULL"), nullable=True
    )

    # Observation timestamps of the first and the latest HIGH observation.
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    high_observation_count: Mapped[int] = mapped_column(Integer, nullable=False)
    peak_failure_probability: Mapped[float] = mapped_column(Float, nullable=False)
    latest_failure_probability: Mapped[float] = mapped_column(Float, nullable=False)
    # Internal: consecutive non-HIGH predictions since the last HIGH.
    consecutive_non_high: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(16), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return (
            f"PipelineAlert(id={self.id!r}, pipeline_id={self.pipeline_id!r}, "
            f"status={self.status!r}, high_observation_count={self.high_observation_count!r})"
        )
