"""Opt-in PostgreSQL integration tests (Phase 6.6).

SQLite, which the default suite uses, cannot show these behaviours
reliably: SELECT ... FOR UPDATE locking, the partial unique index under real
concurrency, enforced ON DELETE SET NULL / CASCADE, and timezone-aware
timestamps. These tests run only when AEGISFLOW_TEST_POSTGRES_URL names a
disposable test database (see backend/README.md); otherwise they are skipped.

Safety:
- The URL is validated before any connection: it must be PostgreSQL, the
  database name must contain "test", and it must not be the database the
  application itself uses (DATABASE_URL). An unsafe URL fails the run.
- Nothing is dropped. Missing tables are created, as the app's own startup
  does; existing ones are left alone.
- Each test works under its own pipeline ID and deletes only its own rows.
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, delete, event, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

import app.models.alert  # noqa: F401  (registers pipeline_alerts)
import app.models.telemetry  # noqa: F401  (registers telemetry, predictions, analyses)
from app.core.config import get_settings
from app.db.session import Base, SessionLocal
from app.llm.mock_provider import MockLLMService
from app.models.alert import PipelineAlert
from app.models.prediction import TelemetryPrediction
from app.models.root_cause import TelemetryRootCauseAnalysis
from app.models.telemetry import TelemetryRecord
from app.schemas.telemetry import TelemetryCreate
from app.services import telemetry_service
from app.services.health_service import check_database
from app.services.copilot_evidence_service import build_evidence_snapshot
from app.services.root_cause_service import RootCauseProviders
from rag.retrieval.retriever import Retriever

ENV_VAR = "AEGISFLOW_TEST_POSTGRES_URL"
TEST_URL = os.environ.get(ENV_VAR, "").strip()
T0 = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)
IST = timezone(timedelta(hours=5, minutes=30))
PROVIDERS = RootCauseProviders(retriever=Retriever, llm_service=MockLLMService)

requires_postgres = pytest.mark.skipif(
    not TEST_URL,
    reason=f"{ENV_VAR} is not set; PostgreSQL integration tests skipped (see backend/README.md)",
)


def unsafe_reason(url: str, application_url: str) -> str | None:
    """Why `url` must not be used for these tests, or None if it may be."""
    try:
        candidate = make_url(url)
    except ArgumentError:
        return "is not a valid database URL"
    if candidate.get_backend_name() != "postgresql":
        return "is not a PostgreSQL URL"
    database = candidate.database or ""
    if "test" not in database.lower():
        return f"names database {database!r}; the name must contain 'test'"
    try:
        application = make_url(application_url)
    except ArgumentError:
        return None
    same_server = (candidate.host or "localhost", candidate.port or 5432) == (
        application.host or "localhost",
        application.port or 5432,
    )
    if application.get_backend_name() == "postgresql" and same_server:
        if (application.database or "") == database:
            return "is the application's own database (DATABASE_URL)"
    return None


# ---------------------------------------------------------------------------
# URL safety: always runs, no PostgreSQL needed
# ---------------------------------------------------------------------------

APP_URL = "postgresql+psycopg2://aegisflow:aegisflow@localhost:5432/aegisflow"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("postgresql+psycopg2://aegisflow:aegisflow@localhost:5432/aegisflow_test", None),
        ("postgresql://u:p@db.example:5433/ci_test_db", None),
        (APP_URL, "must contain 'test'"),
        ("sqlite:///tests.sqlite3", "is not a PostgreSQL URL"),
        ("not a url", "is not a valid database URL"),
    ],
)
def test_unsafe_url_detection(url: str, expected: str | None) -> None:
    reason = unsafe_reason(url, APP_URL)
    assert reason is None if expected is None else (reason is not None and expected in reason)


def test_the_application_database_is_refused_even_if_named_test() -> None:
    application = "postgresql+psycopg2://aegisflow:pw@localhost:5432/aegisflow_test"
    same_db_other_user = "postgresql+psycopg2://someone:else@localhost:5432/aegisflow_test"
    assert unsafe_reason(same_db_other_user, application) == (
        "is the application's own database (DATABASE_URL)"
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def pg_engine() -> Iterator[Engine]:
    reason = unsafe_reason(TEST_URL, get_settings().database_url)
    if reason is not None:
        pytest.fail(f"Refusing to run: {ENV_VAR} {reason}.", pytrace=False)
    engine = create_engine(TEST_URL, pool_pre_ping=True)
    Base.metadata.create_all(engine)  # creates missing tables only; never drops
    yield engine
    engine.dispose()


@pytest.fixture
def pg_sessions(pg_engine: Engine) -> sessionmaker[Session]:
    """Production session settings on the test database."""
    return sessionmaker(**{**SessionLocal.kw, "bind": pg_engine})


@pytest.fixture
def pipeline_id(pg_sessions: sessionmaker[Session]) -> Iterator[str]:
    """A pipeline ID unique to this test; its rows are deleted afterwards."""
    pid = f"pgtest-{uuid.uuid4().hex[:12]}"
    yield pid
    with pg_sessions() as db:
        db.execute(delete(PipelineAlert).where(PipelineAlert.pipeline_id == pid))
        # Predictions and analyses go with their telemetry (ON DELETE CASCADE).
        db.execute(delete(TelemetryRecord).where(TelemetryRecord.pipeline_id == pid))
        db.commit()


class FixedPredictor:
    def __init__(self, probability: float = 0.9) -> None:
        self.probability = probability

    def predict(self, features: dict[str, Any]) -> dict[str, Any]:
        p = self.probability
        risk = "HIGH" if p >= 0.7 else "MEDIUM" if p >= 0.3 else "LOW"
        return {"failure_prediction": p >= 0.5, "failure_probability": p, "risk_level": risk}


def _telemetry(pipeline_id: str, timestamp: datetime) -> TelemetryCreate:
    return TelemetryCreate(
        pipeline_id=pipeline_id,
        timestamp=timestamp,
        cpu_utilization=92,
        memory_utilization=88,
        kafka_lag=7500,
        retry_count=8,
        processing_time_seconds=420,
        task_failures=3,
        pipeline_status="failed",
    )


def _ingest(
    sessions: sessionmaker[Session], pipeline_id: str, timestamp: datetime, probability: float = 0.9
) -> int:
    with sessions() as db:
        record = telemetry_service.create_telemetry_record(
            db, _telemetry(pipeline_id, timestamp), FixedPredictor(probability), PROVIDERS
        )
        return record.id


def _alert(db: Session, pipeline_id: str) -> PipelineAlert:
    return db.scalars(select(PipelineAlert).where(PipelineAlert.pipeline_id == pipeline_id)).one()


# ---------------------------------------------------------------------------
# PostgreSQL behaviour
# ---------------------------------------------------------------------------


@requires_postgres
def test_partial_unique_index_allows_one_active_alert_per_pipeline(
    pg_sessions: sessionmaker[Session], pipeline_id: str
) -> None:
    with pg_sessions() as db:
        definition = db.scalar(
            text(
                "SELECT indexdef FROM pg_indexes"
                " WHERE indexname = 'uq_pipeline_alerts_one_active'"
            )
        )
        assert definition is not None
        assert "UNIQUE" in definition and "WHERE" in definition

        def add(status: str, pid: str = pipeline_id) -> None:
            db.add(
                PipelineAlert(
                    pipeline_id=pid,
                    status=status,
                    opened_at=T0,
                    last_seen_at=T0,
                    high_observation_count=1,
                    peak_failure_probability=0.9,
                    latest_failure_probability=0.9,
                )
            )
            db.commit()

        add("open")
        with pytest.raises(IntegrityError):
            add("acknowledged")
        db.rollback()
        add("resolved")  # resolved alerts are not constrained


@requires_postgres
def test_concurrent_high_ingestion_opens_exactly_one_alert(
    pg_sessions: sessionmaker[Session], pipeline_id: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Ten HIGH observations for one pipeline, ingested at the same moment."""
    workers = 10
    start_together = threading.Barrier(workers, timeout=30)
    probabilities = [0.71 + i * 0.01 for i in range(workers)]
    caplog.set_level(logging.ERROR, logger="app.services.telemetry_service")

    def ingest(index: int) -> int:
        start_together.wait()
        timestamp = T0 + timedelta(seconds=index)
        return _ingest(pg_sessions, pipeline_id, timestamp, probabilities[index])

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(ingest, i) for i in range(workers)]
        ids = [future.result(timeout=60) for future in futures]  # re-raises any failure

    assert len(set(ids)) == workers
    assert not [r for r in caplog.records if "Alert processing failed" in r.getMessage()]
    with pg_sessions() as db:
        alerts = db.scalars(
            select(PipelineAlert).where(PipelineAlert.pipeline_id == pipeline_id)
        ).all()
        assert len(alerts) == 1
        alert = alerts[0]
        assert alert.status == "open"
        assert alert.high_observation_count == workers
        assert alert.peak_failure_probability == pytest.approx(max(probabilities))
        telemetry = db.scalar(
            select(func.count())
            .select_from(TelemetryRecord)
            .where(TelemetryRecord.pipeline_id == pipeline_id)
        )
        assert telemetry == workers


@requires_postgres
def test_foreign_keys_cascade_and_set_null(
    pg_sessions: sessionmaker[Session], pipeline_id: str
) -> None:
    telemetry_id = _ingest(pg_sessions, pipeline_id, T0)
    with pg_sessions() as db:
        assert db.scalar(
            select(func.count()).select_from(TelemetryRootCauseAnalysis)
            .where(TelemetryRootCauseAnalysis.telemetry_id == telemetry_id)
        ) == 1
        db.execute(delete(TelemetryRecord).where(TelemetryRecord.id == telemetry_id))
        db.commit()

        for model, column in (
            (TelemetryPrediction, TelemetryPrediction.telemetry_id),
            (TelemetryRootCauseAnalysis, TelemetryRootCauseAnalysis.telemetry_id),
        ):
            remaining = select(func.count()).select_from(model).where(column == telemetry_id)
            assert db.scalar(remaining) == 0
        alert = _alert(db, pipeline_id)  # kept: alert history outlives telemetry
        assert (alert.first_telemetry_id, alert.last_telemetry_id) == (None, None)


@requires_postgres
def test_timezone_aware_timestamps_round_trip(
    pg_sessions: sessionmaker[Session], pipeline_id: str
) -> None:
    local = datetime(2026, 10, 7, 15, 0, tzinfo=IST)  # 09:30 UTC
    telemetry_id = _ingest(pg_sessions, pipeline_id, local)
    with pg_sessions() as db:
        stored = db.get(TelemetryRecord, telemetry_id)
        assert stored is not None
        assert stored.timestamp.tzinfo is not None
        assert stored.timestamp == local  # the same instant, whatever the offset
        alert = _alert(db, pipeline_id)
        assert alert.opened_at.tzinfo is not None and alert.opened_at == local


@requires_postgres
def test_last_seen_at_stays_monotonic_with_aware_postgres_timestamps(
    pg_sessions: sessionmaker[Session], pipeline_id: str
) -> None:
    _ingest(pg_sessions, pipeline_id, datetime(2026, 10, 7, 10, 0, tzinfo=timezone.utc))
    _ingest(pg_sessions, pipeline_id, datetime(2026, 10, 7, 15, 0, tzinfo=IST))  # 09:30 UTC, older
    with pg_sessions() as db:
        alert = _alert(db, pipeline_id)
        assert alert.high_observation_count == 2
        assert alert.last_seen_at == datetime(2026, 10, 7, 10, 0, tzinfo=timezone.utc)


@requires_postgres
def test_health_probe_reports_ok_on_postgres(pg_sessions: sessionmaker[Session]) -> None:
    with pg_sessions() as db:
        assert check_database(db) == "ok"


@requires_postgres
def test_copilot_evidence_snapshot_on_postgres(
    pg_engine: Engine, pg_sessions: sessionmaker[Session], pipeline_id: str
) -> None:
    """Phase 7: the Copilot's read-only evidence, on PostgreSQL."""
    start = datetime(2026, 10, 7, 14, 30, tzinfo=IST)  # timezone-aware, non-UTC offset
    for minute, probability in enumerate([0.2, 0.4, 0.8, 0.9]):
        _ingest(pg_sessions, pipeline_id, start + timedelta(minutes=minute), probability)

    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    event.listen(pg_engine, "before_cursor_execute", record)
    try:
        with pg_sessions() as db:
            snapshot = build_evidence_snapshot(db, pipeline_id, 20)
            assert pg_engine.pool.checkedout() == 0
    finally:
        event.remove(pg_engine, "before_cursor_execute", record)

    assert statements and all(s.lstrip().upper().startswith("SELECT") for s in statements)
    assert all(o.observed_at.tzinfo is not None for o in snapshot.observations)
    assert snapshot.observations[0].observed_at == start + timedelta(minutes=3)
    risk = snapshot.risk_snapshot()
    assert risk is not None and (risk.risk_level, risk.failure_probability) == ("HIGH", 0.9)
    assert [a.status for a in snapshot.active_alerts] == ["open"]
    assert snapshot.latest_rca is not None
    assert snapshot.trend().direction == "worsening"
