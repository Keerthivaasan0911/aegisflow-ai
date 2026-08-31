"""SQLAlchemy model for pipeline telemetry observations.

A telemetry record represents a single point-in-time observation of a
data pipeline's health metrics (CPU/memory utilization, Kafka consumer
lag, retries, processing time, task failures, and overall status). These
records are the raw signal that later phases (feature engineering, ML
failure prediction) will consume — this model intentionally does not
compute or store any derived/aggregated values yet.
"""

from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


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

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return (
            f"TelemetryRecord(id={self.id!r}, pipeline_id={self.pipeline_id!r}, "
            f"timestamp={self.timestamp!r}, pipeline_status={self.pipeline_status!r})"
        )
