"""Phase 6.6: no database connection is held during automatic root-cause analysis.

Automatic RCA can wait on the language model for up to the LLM timeout.
Ingestion must not keep a pooled connection checked out meanwhile, or a
few slow analyses would exhaust the pool for every other request.

These tests call the ingestion service directly, on a file-backed SQLite
database with an explicit QueuePool, so `engine.pool.checkedout()` is an
exact count. Sessions use the production session settings (`SessionLocal`)
bound to this engine, so ORM expiry after commit behaves as in production.
No timing or sleeps are involved: the count is read at the moment the
analysis is called.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

import app.models.alert  # noqa: F401  (registers pipeline_alerts)
import app.models.telemetry  # noqa: F401  (registers telemetry, predictions, analyses)
from app.db.session import Base, SessionLocal
from app.llm.base import LLMService, LLMUnavailableError
from app.llm.mock_provider import MockLLMService
from app.models.alert import PipelineAlert
from app.models.prediction import TelemetryPrediction
from app.models.root_cause import TelemetryRootCauseAnalysis
from app.models.telemetry import TelemetryRecord
from app.rag.retriever import get_retriever
from app.schemas.telemetry import TelemetryCreate
from app.services import telemetry_service
from app.services.root_cause_service import RootCauseProviders
from rag.retrieval.retriever import Retriever

T0 = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)


# --- fixtures and helpers ----------------------------------------------------


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'rca_lifecycle.sqlite3'}", poolclass=QueuePool)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    """Production session settings (autoflush, expire_on_commit, ...) on the test engine."""
    return sessionmaker(**{**SessionLocal.kw, "bind": engine})


class HighRiskPredictor:
    def predict(self, features: dict[str, Any]) -> dict[str, Any]:
        return {"failure_prediction": True, "failure_probability": 0.9, "risk_level": "HIGH"}


class PoolObservingLLM(LLMService):
    """The mock provider, recording checked-out connections at generation time."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.checked_out: list[int] = []

    def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        self.checked_out.append(self.engine.pool.checkedout())
        return MockLLMService().generate_analysis(prompt, context)


class UnavailableLLM(LLMService):
    def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        raise LLMUnavailableError("Phi-4 unreachable")


class ExplodingRetriever(Retriever):
    @property
    def is_ready(self) -> bool:
        return True

    def retrieve(self, query: str, top_k: int = 3) -> list[Any]:
        raise RuntimeError("simulated retriever crash")


def _high_risk_telemetry(minute: int = 0) -> TelemetryCreate:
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


def _ingest(
    session_factory: sessionmaker[Session],
    llm_service: Callable[[], LLMService],
    retriever: Callable[[], Retriever] = get_retriever,
    minute: int = 0,
) -> dict[str, Any]:
    """One request's worth of ingestion; returns what the route would serialize."""
    with session_factory() as db:
        record = telemetry_service.create_telemetry_record(
            db,
            _high_risk_telemetry(minute),
            HighRiskPredictor(),
            RootCauseProviders(retriever=retriever, llm_service=llm_service),
        )
        # The route builds its response from this record after ingestion: it
        # must still be usable on the same session.
        return {
            "id": record.id,
            "pipeline_id": record.pipeline_id,
            "risk_level": record.prediction.risk_level if record.prediction else None,
        }


def _count(session_factory: sessionmaker[Session], model: type) -> int:
    with session_factory() as db:
        return db.scalar(select(func.count()).select_from(model))


# --- A: no connection held during the analysis -------------------------------


def test_no_connection_is_checked_out_when_rca_starts(
    engine: Engine, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Measured at the service boundary, for a new alert and an updated one."""
    checked_out: list[int] = []
    original = telemetry_service.explain_prediction

    def spy(*args: Any, **kwargs: Any) -> Any:
        checked_out.append(engine.pool.checkedout())
        return original(*args, **kwargs)

    monkeypatch.setattr(telemetry_service, "explain_prediction", spy)
    _ingest(session_factory, MockLLMService, minute=0)  # opens the alert
    _ingest(session_factory, MockLLMService, minute=1)  # updates the alert

    assert checked_out == [0, 0]


def test_no_connection_is_checked_out_while_the_llm_generates(
    engine: Engine, session_factory: sessionmaker[Session]
) -> None:
    llm = PoolObservingLLM(engine)
    _ingest(session_factory, lambda: llm)
    assert llm.checked_out == [0]


def test_failed_llm_call_also_holds_no_connection(
    engine: Engine, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    checked_out: list[int] = []
    original = telemetry_service.explain_prediction

    def spy(*args: Any, **kwargs: Any) -> Any:
        checked_out.append(engine.pool.checkedout())
        return original(*args, **kwargs)

    monkeypatch.setattr(telemetry_service, "explain_prediction", spy)
    _ingest(session_factory, UnavailableLLM)
    assert checked_out == [0]


# --- B: end-to-end behaviour unchanged ----------------------------------------


def test_high_risk_ingestion_still_persists_everything(
    engine: Engine, session_factory: sessionmaker[Session]
) -> None:
    llm = PoolObservingLLM(engine)
    response = _ingest(session_factory, lambda: llm)

    assert response["pipeline_id"] == "orders_pipeline"
    assert response["risk_level"] == "HIGH"
    assert len(llm.checked_out) == 1  # RCA was attempted

    with session_factory() as db:
        record = db.get(TelemetryRecord, response["id"])
        assert record is not None
        assert record.prediction is not None
        assert record.prediction.risk_level == "HIGH"

        alert = db.scalars(select(PipelineAlert)).one()
        assert (alert.status, alert.high_observation_count) == ("open", 1)
        assert alert.first_telemetry_id == alert.last_telemetry_id == record.id

        analysis = db.scalars(select(TelemetryRootCauseAnalysis)).one()
        assert analysis.telemetry_id == record.id
        assert analysis.prediction_id == record.prediction.id
        assert analysis.root_cause and analysis.llm_provider == "mock"


def test_a_second_high_observation_updates_the_alert_and_adds_an_analysis(
    session_factory: sessionmaker[Session],
) -> None:
    _ingest(session_factory, MockLLMService, minute=0)
    _ingest(session_factory, MockLLMService, minute=1)
    with session_factory() as db:
        alert = db.scalars(select(PipelineAlert)).one()
        assert alert.high_observation_count == 2
    assert _count(session_factory, TelemetryRootCauseAnalysis) == 2


# --- C: an RCA failure keeps committed data -----------------------------------


@pytest.mark.parametrize(
    ("llm_service", "retriever"),
    [(UnavailableLLM, get_retriever), (MockLLMService, ExplodingRetriever)],
    ids=["llm-unavailable", "unexpected-error"],
)
def test_rca_failure_keeps_telemetry_prediction_and_alert(
    session_factory: sessionmaker[Session],
    llm_service: Callable[[], LLMService],
    retriever: Callable[[], Retriever],
) -> None:
    response = _ingest(session_factory, llm_service, retriever)

    assert response["risk_level"] == "HIGH"  # ingestion completed normally
    assert _count(session_factory, TelemetryRecord) == 1
    assert _count(session_factory, TelemetryPrediction) == 1
    assert _count(session_factory, PipelineAlert) == 1
    assert _count(session_factory, TelemetryRootCauseAnalysis) == 0


# --- D: session and transaction safety ----------------------------------------


def test_session_is_clean_and_usable_after_ingestion(
    engine: Engine, session_factory: sessionmaker[Session]
) -> None:
    with session_factory() as db:
        record = telemetry_service.create_telemetry_record(
            db,
            _high_risk_telemetry(),
            HighRiskPredictor(),
            RootCauseProviders(retriever=get_retriever, llm_service=MockLLMService),
        )
        assert not (db.new or db.dirty or db.deleted)
        assert record.id is not None and record.prediction.risk_level == "HIGH"
        assert engine.pool.checkedout() == 1  # the reload above uses one connection
    assert engine.pool.checkedout() == 0  # ...returned when the request's session closes

    # Exactly one row per table: nothing duplicated, nothing partial.
    for model in (TelemetryRecord, TelemetryPrediction, PipelineAlert, TelemetryRootCauseAnalysis):
        assert _count(session_factory, model) == 1, model.__name__


def test_failed_analysis_write_rolls_back_only_that_write(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Storing the analysis fails after the release; the session must recover."""
    original = telemetry_service.explain_prediction

    def unstorable(*args: Any, **kwargs: Any) -> Any:
        return original(*args, **kwargs).model_copy(update={"evidence": [object()]})

    monkeypatch.setattr(telemetry_service, "explain_prediction", unstorable)
    response = _ingest(session_factory, MockLLMService)

    assert response["risk_level"] == "HIGH"  # the record was still usable afterwards
    assert _count(session_factory, TelemetryRecord) == 1
    assert _count(session_factory, TelemetryPrediction) == 1
    assert _count(session_factory, PipelineAlert) == 1
    assert _count(session_factory, TelemetryRootCauseAnalysis) == 0


def test_release_returns_the_connection_and_keeps_objects_usable(
    engine: Engine, session_factory: sessionmaker[Session]
) -> None:
    with session_factory() as db:
        db.add(
            TelemetryRecord(
                pipeline_id="orders_pipeline",
                timestamp=T0,
                cpu_utilization=1,
                memory_utilization=1,
                kafka_lag=1,
                retry_count=0,
                processing_time_seconds=1,
                task_failures=0,
                pipeline_status="running",
            )
        )
        db.commit()
        record = db.scalars(select(TelemetryRecord)).one()  # read transaction now open
        assert engine.pool.checkedout() == 1

        telemetry_service._release_connection(db)
        assert engine.pool.checkedout() == 0

        assert record.pipeline_id == "orders_pipeline"  # reloads on demand
    assert _count(session_factory, TelemetryRecord) == 1


def test_release_refuses_to_write_unsaved_changes(session_factory: sessionmaker[Session]) -> None:
    """The release must never commit someone else's pending work early."""
    with session_factory() as db:
        db.add(
            TelemetryRecord(
                pipeline_id="unrelated",
                timestamp=T0,
                cpu_utilization=1,
                memory_utilization=1,
                kafka_lag=1,
                retry_count=0,
                processing_time_seconds=1,
                task_failures=0,
                pipeline_status="running",
            )
        )
        with pytest.raises(RuntimeError, match="unsaved changes"):
            telemetry_service._release_connection(db)
    assert _count(session_factory, TelemetryRecord) == 0
