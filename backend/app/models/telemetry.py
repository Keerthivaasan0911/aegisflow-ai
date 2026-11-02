"""SQLAlchemy model for pipeline telemetry observations.

A telemetry record represents a single point-in-time observation of a
data pipeline's health metrics (CPU/memory utilization, Kafka consumer
lag, retries, processing time, task failures, and overall status). These
records are the raw signal that later phases (feature engineering, ML
failure prediction) will consume — this model intentionally does not
compute or store any derived/aggregated values yet.

The automatic failure prediction for an observation (Phase 6.2) is stored
in its own table, `telemetry_predictions`, and reached through the
one-to-one `prediction` relationship below. Likewise, the automatic
root-cause analysis of a high-risk observation (Phase 6.3) is stored in
`telemetry_root_cause_analyses`, reached through `root_cause_analysis`.
No prediction or analysis columns live on this table.
"""

from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.prediction import TelemetryPrediction
from app.models.root_cause import TelemetryRootCauseAnalysis


class TelemetryRecord(Base):
    """A single pipeline telemetry observation."""

    __tablename__ = "telemetry_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    pipeline_id: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    cpu_utilization: Mapped[float] = mapped_column(Float, nullable=False)
    memory_utilization: Mapped[float] = mapped_column(Float, nullable=False)
    kafka_lag: Mapped[int] = mapped_column(Integer, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False)
    processing_time_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    task_failures: Mapped[int] = mapped_column(Integer, nullable=False)
    pipeline_status: Mapped[str] = mapped_column(String(32), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # ORM relationship only — no column on this table. None when no
    # prediction was stored (model unavailable, or ingested before Phase 6.2).
    prediction: Mapped[TelemetryPrediction | None] = relationship(
        back_populates="telemetry",
        uselist=False,
        cascade="all, delete-orphan",
    )
    # ORM relationship only — no column on this table. None unless the stored
    # prediction was HIGH risk and the automatic analysis succeeded.
    root_cause_analysis: Mapped[TelemetryRootCauseAnalysis | None] = relationship(
        back_populates="telemetry",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return (
            f"TelemetryRecord(id={self.id!r}, pipeline_id={self.pipeline_id!r}, "
            f"timestamp={self.timestamp!r}, pipeline_status={self.pipeline_status!r})"
        )
