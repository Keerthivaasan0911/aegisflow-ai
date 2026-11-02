"""Phase 6.6: telemetry ingestion when the database fails part-way through.

Ingestion commits in stages: telemetry with its prediction (one
transaction), then the alert update, then the root-cause analysis. These
tests make chosen SQL statements fail, as a dropped connection would, and
check what each stage boundary actually guarantees:

- a failure before the first commit stores nothing (no partial rows);
- data committed before a failure stays committed; the request may still
  fail, but nothing is rolled back that was already committed;
- a failure in the alert or root-cause stage never corrupts committed
  telemetry, predictions or alerts, and never fails the ingestion.

Service-level tests use their own file-backed SQLite database; the API
tests use the `client` fixture's temporary database. No test touches the
development database.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

import app.models.alert  # noqa: F401  (registers pipeline_alerts)
import app.models.telemetry  # noqa: F401  (registers telemetry, predictions, analyses)
from app.db.session import Base, SessionLocal, get_db
from app.llm.mock_provider import MockLLMService
from app.main import app
from app.ml.predictor import get_predictor
from app.models.alert import PipelineAlert
from app.models.prediction import TelemetryPrediction
from app.models.root_cause import TelemetryRootCauseAnalysis
from app.models.telemetry import TelemetryRecord
from app.schemas.telemetry import TelemetryCreate
from app.services import alert_service, telemetry_service
from app.services.root_cause_service import RootCauseProviders
from rag.retrieval.retriever import Retriever

T0 = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)
SERVICE_LOGGER = "app.services.telemetry_service"
# An unbuilt retriever (no RAG context) and the mock LLM keep the analysis fast.
PROVIDERS = RootCauseProviders(retriever=Retriever, llm_service=MockLLMService)
TABLES = {
    "telemetry": TelemetryRecord,
    "predictions": TelemetryPrediction,
    "alerts": PipelineAlert,
    "analyses": TelemetryRootCauseAnalysis,
}


class FaultInjector:
    """Makes chosen SQL statements fail with OperationalError."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._matches: Callable[[str], bool] | None = None
        self._remaining: int | None = None
        self._fail_after_commit = False
        event.listen(engine, "before_cursor_execute", self._before_execute)
        event.listen(engine, "commit", self._on_commit)

    def fail(
        self, matches: Callable[[str], bool] = lambda _: True, times: int | None = None
    ) -> None:
        """Fail matching statements: `times` of them, or all until `stop()`."""
        self._matches, self._remaining = matches, times

    def fail_after_next_commit(self) -> None:
        """Simulate an outage that begins right after the next commit."""
        self._fail_after_commit = True

    def stop(self) -> None:
        self._matches = None
        self._fail_after_commit = False

    def remove(self) -> None:
        self.stop()
        event.remove(self.engine, "before_cursor_execute", self._before_execute)
        event.remove(self.engine, "commit", self._on_commit)

    def _on_commit(self, connection: Any) -> None:
        # Listeners must not be removed while an event is running: use a flag.
        if self._fail_after_commit:
            self._fail_after_commit = False
            self.fail()

    def _before_execute(
        self, conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        if self._matches is None or not self._matches(statement):
            return
        if self._remaining is not None:
            self._remaining -= 1
            if self._remaining == 0:
                self._matches = None
        raise OperationalError(statement, parameters, Exception("server closed the connection"))


def _inserts_into(table: str) -> Callable[[str], bool]:
    return lambda statement: statement.lstrip().upper().startswith(f"INSERT INTO {table.upper()}")


class HighRiskPredictor:
    def predict(self, features: dict[str, Any]) -> dict[str, Any]:
        return {"failure_prediction": True, "failure_probability": 0.9, "risk_level": "HIGH"}


def _telemetry(minute: int = 0) -> TelemetryCreate:
    return TelemetryCreate(
        pipeline_id="orders_pipeline",
        timestamp=T0 + timedelta(minutes=minute),
        cpu_utilization=92,
        memory_utilization=88,
        kafka_lag=7500,
        retry_count=8,
        processing_time_seconds=420,
        task_failures=3,
        pipeline_status="failed",
    )


# ---------------------------------------------------------------------------
# Service level
# ---------------------------------------------------------------------------


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'faults.sqlite3'}", poolclass=QueuePool)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def sessions(engine: Engine) -> sessionmaker[Session]:
    """Production session settings on the test engine."""
    return sessionmaker(**{**SessionLocal.kw, "bind": engine})


@pytest.fixture
def faults(engine: Engine) -> Iterator[FaultInjector]:
    injector = FaultInjector(engine)
    yield injector
    injector.remove()


def _ingest(sessions: sessionmaker[Session], minute: int = 0) -> None:
    """One ingestion, including what the route reads back to build its response."""
    with sessions() as db:
        record = telemetry_service.create_telemetry_record(
            db, _telemetry(minute), HighRiskPredictor(), PROVIDERS
        )
        assert record.id is not None and record.prediction is not None


def _counts(sessions: sessionmaker[Session]) -> dict[str, int]:
    with sessions() as db:
        return {
            name: db.scalar(select(func.count()).select_from(model))
            for name, model in TABLES.items()
        }


def test_failed_telemetry_write_stores_nothing(
    sessions: sessionmaker[Session], faults: FaultInjector
) -> None:
    faults.fail(_inserts_into("telemetry_records"))
    with pytest.raises(OperationalError):
        _ingest(sessions)
    faults.stop()
    assert _counts(sessions) == {"telemetry": 0, "predictions": 0, "alerts": 0, "analyses": 0}


def test_failed_prediction_write_rolls_back_the_telemetry_with_it(
    sessions: sessionmaker[Session], faults: FaultInjector
) -> None:
    """Telemetry and prediction share one transaction: both or neither."""
    faults.fail(_inserts_into("telemetry_predictions"))
    with pytest.raises(OperationalError):
        _ingest(sessions)
    faults.stop()
    assert _counts(sessions) == {"telemetry": 0, "predictions": 0, "alerts": 0, "analyses": 0}


def test_outage_after_the_first_commit_keeps_what_was_committed(
    sessions: sessionmaker[Session], faults: FaultInjector
) -> None:
    """The database goes down right after telemetry and prediction commit.

    The ingestion cannot finish (reading the record back fails), but the
    committed rows are not rolled back. A client that retries this request
    stores the observation again: a known limitation without idempotency keys.
    """
    faults.fail_after_next_commit()
    with pytest.raises(OperationalError):
        _ingest(sessions)
    faults.stop()
    assert _counts(sessions) == {"telemetry": 1, "predictions": 1, "alerts": 0, "analyses": 0}


def test_transient_failure_before_the_analysis_only_skips_the_analysis(
    sessions: sessionmaker[Session],
    faults: FaultInjector,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Regression (Phase 6.6): one failed read while the root-cause stage
    prepares used to fail the whole ingestion, although that stage is
    best-effort and the database worked again immediately."""
    original = alert_service.process_prediction

    def then_one_failure(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        faults.fail(times=1)  # the next statement fails, later ones succeed
        return result

    monkeypatch.setattr(alert_service, "process_prediction", then_one_failure)
    caplog.set_level(logging.ERROR, logger=SERVICE_LOGGER)

    _ingest(sessions)  # completes, including the response read-back

    assert _counts(sessions) == {"telemetry": 1, "predictions": 1, "alerts": 1, "analyses": 0}
    assert any(
        "Automatic root-cause analysis skipped" in record.getMessage()
        and record.exc_info is not None
        for record in caplog.records
    )


def test_transient_failure_in_the_alert_stage_keeps_telemetry_and_runs_rca(
    sessions: sessionmaker[Session], faults: FaultInjector
) -> None:
    faults.fail(lambda statement: "pipeline_alerts" in statement, times=1)
    _ingest(sessions)
    assert _counts(sessions) == {"telemetry": 1, "predictions": 1, "alerts": 0, "analyses": 1}


def test_failed_analysis_write_keeps_the_committed_alert_update(
    sessions: sessionmaker[Session], faults: FaultInjector
) -> None:
    _ingest(sessions, minute=0)  # opens the alert, with its analysis
    faults.fail(_inserts_into("telemetry_root_cause_analyses"), times=1)
    _ingest(sessions, minute=1)  # updates the alert; storing its analysis fails

    assert _counts(sessions) == {"telemetry": 2, "predictions": 2, "alerts": 1, "analyses": 1}
    with sessions() as db:
        alert = db.scalars(select(PipelineAlert)).one()
        assert (alert.status, alert.high_observation_count) == ("open", 2)


# ---------------------------------------------------------------------------
# API level: what a client sees
# ---------------------------------------------------------------------------


def _payload(minute: int = 0) -> dict[str, object]:
    return _telemetry(minute).model_dump(mode="json")


@pytest.fixture
def api_faults(client: TestClient) -> Iterator[tuple[FaultInjector, sessionmaker[Session]]]:
    """A fault injector on the `client` fixture's temporary database."""
    sessions_gen = app.dependency_overrides[get_db]()
    db = next(sessions_gen)
    engine = db.get_bind()
    sessions_gen.close()
    injector = FaultInjector(engine)
    app.dependency_overrides[get_predictor] = lambda: HighRiskPredictor()
    try:
        yield injector, sessionmaker(**{**SessionLocal.kw, "bind": engine})
    finally:
        app.dependency_overrides.pop(get_predictor, None)
        injector.remove()


def test_api_failed_write_returns_500_and_stores_nothing(
    api_faults: tuple[FaultInjector, sessionmaker[Session]],
) -> None:
    faults, sessions = api_faults
    faults.fail(_inserts_into("telemetry_records"))
    response = TestClient(app, raise_server_exceptions=False).post(
        "/api/v1/telemetry", json=_payload()
    )
    faults.stop()

    assert response.status_code == 500
    assert _counts(sessions)["telemetry"] == 0


def test_api_outage_after_commit_returns_500_without_claiming_a_rollback(
    api_faults: tuple[FaultInjector, sessionmaker[Session]],
) -> None:
    faults, sessions = api_faults
    faults.fail_after_next_commit()
    response = TestClient(app, raise_server_exceptions=False).post(
        "/api/v1/telemetry", json=_payload()
    )
    faults.stop()

    assert response.status_code == 500
    assert response.text == "Internal Server Error"  # generic: no claim either way
    counts = _counts(sessions)
    assert (counts["telemetry"], counts["predictions"]) == (1, 1)  # still committed
