"""Business/database logic for pipeline telemetry.

Route handlers in `app/api/telemetry.py` stay thin and delegate all
database access here, per the project's clean-architecture rule.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.telemetry import TelemetryRecord
from app.schemas.telemetry import TelemetryCreate


def create_telemetry_record(db: Session, telemetry_in: TelemetryCreate) -> TelemetryRecord:
    """Persist one telemetry observation and return the stored record."""
    record = TelemetryRecord(
        pipeline_id=telemetry_in.pipeline_id,
        timestamp=telemetry_in.timestamp,
        cpu_utilization=telemetry_in.cpu_utilization,
        memory_utilization=telemetry_in.memory_utilization,
        kafka_lag=telemetry_in.kafka_lag,
        retry_count=telemetry_in.retry_count,
        processing_time_seconds=telemetry_in.processing_time_seconds,
        task_failures=telemetry_in.task_failures,
        pipeline_status=telemetry_in.pipeline_status.value,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def get_telemetry_for_pipeline(
    db: Session, pipeline_id: str, limit: int = 50, offset: int = 0
) -> list[TelemetryRecord]:
    """Return telemetry history for a pipeline, newest first.

    Returns an empty list if the pipeline has no recorded telemetry —
    there is no separate pipeline registry in this phase, so "unknown
    pipeline" and "pipeline with no telemetry yet" are indistinguishable,
    and both are represented the same way.
    """
    stmt = (
        select(TelemetryRecord)
        .where(TelemetryRecord.pipeline_id == pipeline_id)
        .order_by(TelemetryRecord.timestamp.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.execute(stmt).scalars().all())


def get_recent_telemetry(db: Session, pipeline_id: str, limit: int = 10) -> list[TelemetryRecord]:
    """Return the most recent telemetry observations for a pipeline."""
    stmt = (
        select(TelemetryRecord)
        .where(TelemetryRecord.pipeline_id == pipeline_id)
        .order_by(TelemetryRecord.timestamp.desc())
        .limit(limit)
    )
    return list(db.execute(stmt).scalars().all())
