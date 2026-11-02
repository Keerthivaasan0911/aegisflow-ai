"""Pipeline alert lifecycle (Phase 6.5).

Alerts follow the model's stored predictions; nothing here scores risk.

- A stored HIGH prediction opens an alert for its pipeline, or updates the
  pipeline's active one: at most one alert per pipeline is active (open or
  acknowledged) at a time.
- A stored non-HIGH prediction counts towards recovery of the active alert;
  after `auto_resolve_after` consecutive ones the alert resolves itself.
- An observation without a stored prediction is not passed here at all:
  unknown is not recovery, so it neither counts nor resets anything.
- Resolved is terminal: a later HIGH opens a new alert.

Ingestion calls `process_prediction` after the telemetry and its prediction
are committed. It commits its own changes and raises on failure; the caller
treats alerts as best-effort, so a failure here never affects ingestion.
"""

import logging
from collections.abc import Sequence
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.alert import ACTIVE_STATUSES, PipelineAlert
from app.models.prediction import TelemetryPrediction
from app.models.telemetry import TelemetryRecord
from app.schemas.alert import AlertResolution, AlertStatus, AlertStatusFilter
from app.schemas.prediction import RiskLevel

logger = logging.getLogger(__name__)


class AlertNotFoundError(LookupError):
    """No alert has the requested ID."""


class AlertStateError(RuntimeError):
    """The requested change is not allowed from the alert's current status."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _active_alert(db: Session, pipeline_id: str) -> PipelineAlert | None:
    """The pipeline's active alert, locked for update where the database supports it."""
    stmt = (
        select(PipelineAlert)
        .where(
            PipelineAlert.pipeline_id == pipeline_id,
            PipelineAlert.status.in_(ACTIVE_STATUSES),
        )
        .with_for_update()
    )
    return db.execute(stmt).scalars().first()


# ---------------------------------------------------------------------------
# Ingestion
# ---------------------------------------------------------------------------


def process_prediction(
    db: Session,
    record: TelemetryRecord,
    prediction: TelemetryPrediction,
    *,
    auto_resolve_after: int,
) -> PipelineAlert | None:
    """Apply one stored prediction to its pipeline's alerts.

    Returns the alert that was opened or changed, or None when there was
    nothing to change (a non-HIGH prediction with no active alert).
    """
    if prediction.risk_level == RiskLevel.HIGH.value:
        return _record_high(db, record, prediction.failure_probability)
    return _record_non_high(db, record.pipeline_id, max(1, auto_resolve_after))


def _as_utc(value: datetime) -> datetime:
    """`value` in UTC, for comparison. A naive value is taken to be UTC: the
    project stores UTC timestamps, and SQLite (the test database) drops their
    offset where PostgreSQL keeps it."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _later(current: datetime, incoming: datetime) -> datetime:
    """The later of two instants, as given (`current` when they are equal)."""
    return incoming if _as_utc(incoming) > _as_utc(current) else current


def _apply_high(alert: PipelineAlert, record: TelemetryRecord, probability: float) -> None:
    alert.last_telemetry_id = record.id
    # Telemetry can arrive out of order: last_seen_at never moves backwards.
    alert.last_seen_at = _later(alert.last_seen_at, record.timestamp)
    alert.high_observation_count += 1
    alert.latest_failure_probability = probability
    alert.peak_failure_probability = max(alert.peak_failure_probability, probability)
    alert.consecutive_non_high = 0


def _record_high(db: Session, record: TelemetryRecord, probability: float) -> PipelineAlert:
    alert = _active_alert(db, record.pipeline_id)
    if alert is not None:
        _apply_high(alert, record, probability)
        db.commit()
        return alert

    alert = PipelineAlert(
        pipeline_id=record.pipeline_id,
        status=AlertStatus.OPEN.value,
        first_telemetry_id=record.id,
        last_telemetry_id=record.id,
        opened_at=record.timestamp,
        last_seen_at=record.timestamp,
        high_observation_count=1,
        peak_failure_probability=probability,
        latest_failure_probability=probability,
        consecutive_non_high=0,
    )
    db.add(alert)
    try:
        db.commit()
    except IntegrityError:
        # Another request opened this pipeline's alert after our lookup; the
        # one-active-alert index rejected ours. Update theirs instead.
        db.rollback()
        alert = _active_alert(db, record.pipeline_id)
        if alert is None:
            raise
        _apply_high(alert, record, probability)
        db.commit()
        return alert

    logger.info(
        "Opened alert id=%s for pipeline_id=%s (telemetry id=%s, failure_probability=%.4f).",
        alert.id,
        alert.pipeline_id,
        record.id,
        probability,
    )
    return alert


def _record_non_high(
    db: Session, pipeline_id: str, auto_resolve_after: int
) -> PipelineAlert | None:
    alert = _active_alert(db, pipeline_id)
    if alert is None:
        return None

    alert.consecutive_non_high += 1
    resolving = alert.consecutive_non_high >= auto_resolve_after
    if resolving:
        alert.status = AlertStatus.RESOLVED.value
        alert.resolution = AlertResolution.AUTO.value
        alert.resolved_at = _now()
    db.commit()

    if resolving:
        logger.info(
            "Auto-resolved alert id=%s for pipeline_id=%s after %s consecutive non-HIGH "
            "predictions.",
            alert.id,
            alert.pipeline_id,
            auto_resolve_after,
        )
    return alert


# ---------------------------------------------------------------------------
# Reads and manual actions
# ---------------------------------------------------------------------------


def list_alerts(
    db: Session,
    status: AlertStatusFilter,
    pipeline_id: str | None,
    limit: int,
) -> Sequence[PipelineAlert]:
    """Alerts newest first: by opening time, or by resolution time for `resolved`."""
    stmt = select(PipelineAlert)
    if status is AlertStatusFilter.ACTIVE:
        stmt = stmt.where(PipelineAlert.status.in_(ACTIVE_STATUSES))
    elif status is not AlertStatusFilter.ALL:
        stmt = stmt.where(PipelineAlert.status == status.value)
    if pipeline_id is not None:
        stmt = stmt.where(PipelineAlert.pipeline_id == pipeline_id)

    if status is AlertStatusFilter.RESOLVED:
        stmt = stmt.order_by(PipelineAlert.resolved_at.desc(), PipelineAlert.id.desc())
    else:
        stmt = stmt.order_by(PipelineAlert.opened_at.desc(), PipelineAlert.id.desc())
    return db.execute(stmt.limit(limit)).scalars().all()


def get_alert(db: Session, alert_id: int, *, for_update: bool = False) -> PipelineAlert:
    stmt = select(PipelineAlert).where(PipelineAlert.id == alert_id)
    if for_update:
        stmt = stmt.with_for_update()
    alert = db.execute(stmt).scalars().first()
    if alert is None:
        raise AlertNotFoundError(f"Alert {alert_id} not found.")
    return alert


def acknowledge_alert(db: Session, alert_id: int) -> PipelineAlert:
    """OPEN → ACKNOWLEDGED. Already acknowledged: unchanged. Resolved: error."""
    alert = get_alert(db, alert_id, for_update=True)
    if alert.status == AlertStatus.RESOLVED.value:
        db.rollback()
        raise AlertStateError(f"Alert {alert_id} is resolved and cannot be acknowledged.")
    if alert.status == AlertStatus.OPEN.value:
        alert.status = AlertStatus.ACKNOWLEDGED.value
        alert.acknowledged_at = _now()
        db.commit()
        logger.info("Acknowledged alert id=%s for pipeline_id=%s.", alert.id, alert.pipeline_id)
    return alert


def resolve_alert(db: Session, alert_id: int) -> PipelineAlert:
    """OPEN or ACKNOWLEDGED → RESOLVED (manual). Already resolved: unchanged."""
    alert = get_alert(db, alert_id, for_update=True)
    if alert.status != AlertStatus.RESOLVED.value:
        alert.status = AlertStatus.RESOLVED.value
        alert.resolution = AlertResolution.MANUAL.value
        alert.resolved_at = _now()
        db.commit()
        logger.info(
            "Resolved alert id=%s for pipeline_id=%s manually.", alert.id, alert.pipeline_id
        )
    return alert
