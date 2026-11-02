"""Phase 6.6: an alert's last_seen_at never moves backwards.

Telemetry can arrive out of order. When an active alert receives another
HIGH observation, last_seen_at becomes the later of its current value and
the observation's timestamp. Everything else about the alert behaves as
before. Service-level tests on a file-backed SQLite database, driving the
alert service the way ingestion does: commit, refresh, then process.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session, sessionmaker

import app.models.alert  # noqa: F401  (registers pipeline_alerts)
import app.models.telemetry  # noqa: F401  (registers telemetry and predictions)
from app.db.session import Base, SessionLocal
from app.models.alert import PipelineAlert
from app.models.prediction import TelemetryPrediction
from app.models.telemetry import TelemetryRecord
from app.services import alert_service
from app.services.alert_service import _later

T0 = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)
IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'last_seen.sqlite3'}")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with sessionmaker(**{**SessionLocal.kw, "bind": engine})() as session:
        yield session


def _observe(db: Session, minute: int, risk_level: str = "HIGH", probability: float = 0.9) -> int:
    """Store one observation with its prediction and pass it to the alert service."""
    record = TelemetryRecord(
        pipeline_id="orders_pipeline",
        timestamp=T0 + timedelta(minutes=minute),
        cpu_utilization=90,
        memory_utilization=90,
        kafka_lag=7000,
        retry_count=8,
        processing_time_seconds=400,
        task_failures=2,
        pipeline_status="failed",
    )
    record.prediction = TelemetryPrediction(
        failure_prediction=probability >= 0.5,
        failure_probability=probability,
        risk_level=risk_level,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    alert_service.process_prediction(db, record, record.prediction, auto_resolve_after=4)
    return record.id


def _alert(db: Session) -> PipelineAlert:
    db.expire_all()
    return db.scalars(select(PipelineAlert)).one()


def _utc(value: datetime) -> datetime:
    # SQLite drops the UTC offset; PostgreSQL keeps it.
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def test_new_alert_initialisation_is_unchanged(db: Session) -> None:
    _observe(db, minute=10)
    alert = _alert(db)
    assert _utc(alert.opened_at) == _utc(alert.last_seen_at) == T0 + timedelta(minutes=10)


def test_newer_high_advances_last_seen_at(db: Session) -> None:
    _observe(db, minute=0)
    _observe(db, minute=10)
    assert _utc(_alert(db).last_seen_at) == T0 + timedelta(minutes=10)


def test_older_out_of_order_high_keeps_the_later_last_seen_at(db: Session) -> None:
    _observe(db, minute=10, probability=0.8)
    older_id = _observe(db, minute=5, probability=0.95)

    alert = _alert(db)
    assert _utc(alert.last_seen_at) == T0 + timedelta(minutes=10)
    # Unchanged in this step: everything else still updates as before.
    assert alert.high_observation_count == 2
    assert alert.peak_failure_probability == 0.95
    assert alert.latest_failure_probability == 0.95
    assert alert.last_telemetry_id == older_id
    assert alert.consecutive_non_high == 0
    assert _utc(alert.opened_at) == T0 + timedelta(minutes=10)


def test_equal_timestamp_keeps_last_seen_at(db: Session) -> None:
    _observe(db, minute=10)
    _observe(db, minute=10)
    alert = _alert(db)
    assert _utc(alert.last_seen_at) == T0 + timedelta(minutes=10)
    assert alert.high_observation_count == 2


def test_out_of_order_high_leaves_automatic_resolution_unchanged(db: Session) -> None:
    _observe(db, minute=10)
    _observe(db, minute=5)  # out of order, still HIGH: resets the recovery count
    for minute in (11, 12, 13):
        _observe(db, minute=minute, risk_level="LOW", probability=0.1)
    assert (_alert(db).status, _alert(db).consecutive_non_high) == ("open", 3)

    _observe(db, minute=14, risk_level="LOW", probability=0.1)
    alert = _alert(db)
    assert (alert.status, alert.resolution) == ("resolved", "auto")
    assert _utc(alert.last_seen_at) == T0 + timedelta(minutes=10)


NAIVE_0900 = datetime(2026, 10, 7, 9, 0)  # naive: taken as UTC
AWARE_0905 = datetime(2026, 10, 7, 9, 5, tzinfo=timezone.utc)
IST_1400 = datetime(2026, 10, 7, 14, 0, tzinfo=IST)  # 08:30 UTC
IST_1500 = datetime(2026, 10, 7, 15, 0, tzinfo=IST)  # 09:30 UTC
UTC_0900 = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)
IST_1430 = datetime(2026, 10, 7, 14, 30, tzinfo=IST)  # 09:00 UTC, same instant


@pytest.mark.parametrize(
    ("current", "incoming", "expected"),
    [
        (NAIVE_0900, AWARE_0905, AWARE_0905),
        (AWARE_0905, NAIVE_0900, AWARE_0905),
        (UTC_0900, IST_1400, UTC_0900),  # later wall-clock time, earlier instant
        (UTC_0900, IST_1500, IST_1500),
        (UTC_0900, IST_1430, UTC_0900),  # same instant: keep the current value
    ],
    ids=["naive-then-aware", "aware-then-naive", "offset-earlier", "offset-later", "same-instant"],
)
def test_later_compares_instants_across_naive_and_aware_values(
    current: datetime, incoming: datetime, expected: datetime
) -> None:
    assert _later(current, incoming) is expected
