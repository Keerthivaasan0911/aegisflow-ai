"""Tests for Phase 6.3: automatic root-cause analysis of HIGH-risk telemetry.

Uses the existing `client` fixture: a fresh temporary SQLite database per
test, the real trained model, the real TF-IDF knowledge base, and the mock
LLM provider (forced by conftest.py), so no PostgreSQL or Phi-4 server is
needed. Failure cases inject fakes through FastAPI dependency overrides.
"""

from __future__ import annotations

import inspect as pyinspect
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.telemetry import ingest_telemetry
from app.db import init_db as init_db_module
from app.db.session import get_db
from app.llm.base import LLMResponseError, LLMService, LLMUnavailableError
from app.llm.factory import get_llm_service
from app.llm.mock_provider import MockLLMService
from app.llm.prompt_builder import PROMPT_VERSION
from app.main import app
from app.ml.predictor import PipelineFailurePredictor, get_predictor
from app.models.prediction import TelemetryPrediction
from app.models.root_cause import TelemetryRootCauseAnalysis
from app.models.telemetry import TelemetryRecord
from app.rag.retriever import get_retriever
from app.services import telemetry_service
from app.services.root_cause_service import RootCauseProviders, get_root_cause_providers
from app.simulation.__main__ import SimulatorConfig, run_simulator
from rag.retrieval.retriever import Retriever

SERVICE_LOGGER = "app.services.telemetry_service"
TELEMETRY_URL = "/api/v1/telemetry"

TELEMETRY_FIELDS = {
    "id",
    "pipeline_id",
    "timestamp",
    "cpu_utilization",
    "memory_utilization",
    "kafka_lag",
    "retry_count",
    "processing_time_seconds",
    "task_failures",
    "pipeline_status",
    "created_at",
}
MANUAL_RCA_FIELDS = {
    "prediction",
    "root_cause",
    "explanation",
    "evidence",
    "recommended_actions",
    "retrieved_sources",
    "prompt_version",
    "llm_provider",
}

# Written out literally in both vocabularies, never derived through the
# mapping under test.
HIGH_RISK_READINGS = {
    "cpu_utilization": 92,
    "memory_utilization": 88,
    "kafka_lag": 7500,
    "retry_count": 8,
    "processing_time_seconds": 420,
}
HIGH_RISK_FEATURES = {
    "cpu_usage": 92,
    "memory_usage": 88,
    "kafka_lag": 7500,
    "retry_count": 8,
    "processing_time": 420,
}
NORMAL_READINGS = {
    "cpu_utilization": 20,
    "memory_utilization": 25,
    "kafka_lag": 30,
    "retry_count": 0,
    "processing_time_seconds": 40,
}


def _payload(
    readings: dict[str, float],
    *,
    pipeline_id: str = "orders_pipeline",
    timestamp: str = "2026-10-07T09:00:00Z",
) -> dict[str, object]:
    return {
        "pipeline_id": pipeline_id,
        "timestamp": timestamp,
        **readings,
        "task_failures": 9,
        "pipeline_status": "failed",
    }


def _latest_url(pipeline_id: str = "orders_pipeline") -> str:
    return f"/api/v1/telemetry/{pipeline_id}/root-cause-analysis/latest"


@contextmanager
def _override(dependency: Callable[..., Any], provider: Callable[..., Any]) -> Iterator[None]:
    app.dependency_overrides[dependency] = provider
    try:
        yield
    finally:
        app.dependency_overrides.pop(dependency, None)


def _providers(
    *,
    retriever: Callable[[], Retriever] = get_retriever,
    llm_service: Callable[[], LLMService] = get_llm_service,
) -> Callable[[], RootCauseProviders]:
    return lambda: RootCauseProviders(retriever=retriever, llm_service=llm_service)


@contextmanager
def _test_db() -> Iterator[Session]:
    """A session on the temporary SQLite database the `client` fixture set up."""
    sessions = app.dependency_overrides[get_db]()
    db = next(sessions)
    try:
        yield db
    finally:
        sessions.close()


def _count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model))


def _logged_with_context(
    caplog: pytest.LogCaptureFixture, telemetry_id: int, level: int
) -> bool:
    return any(
        record.name == SERVICE_LOGGER
        and record.levelno == level
        and f"id={telemetry_id}" in record.getMessage()
        and "pipeline_id=orders_pipeline" in record.getMessage()
        and "risk_level=HIGH" in record.getMessage()
        and record.exc_info is not None
        for record in caplog.records
    )


# --- test doubles ----------------------------------------------------------


class RecordingLLM(LLMService):
    """Delegates to the mock provider and records what it was given."""

    def __init__(self) -> None:
        self.contexts: list[dict[str, Any]] = []

    def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        self.contexts.append(context)
        return MockLLMService().generate_analysis(prompt, context)


class UnavailableLLM(LLMService):
    def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        raise LLMUnavailableError("Could not reach OpenAI-compatible LLM server: timed out")


class InvalidJsonLLM(LLMService):
    def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        raise LLMResponseError("LLM returned invalid JSON")


class WrongShapeLLM(LLMService):
    """Valid JSON with the right keys but wrong types: root_cause must be text."""

    def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        return {
            "root_cause": ["not", "a", "string"],
            "explanation": "x",
            "evidence": [],
            "recommended_actions": [],
        }


class ExplodingRetriever(Retriever):
    @property
    def is_ready(self) -> bool:
        return True

    def retrieve(self, query: str, top_k: int = 3) -> list[Any]:
        raise RuntimeError("simulated retriever crash")


class FixedPredictor:
    """Stands in for the predictor to force one risk level."""

    def __init__(self, probability: float, risk_level: str) -> None:
        self.result = {
            "failure_prediction": probability >= 0.5,
            "failure_probability": probability,
            "risk_level": risk_level,
        }

    def predict(self, features: dict[str, Any]) -> dict[str, Any]:
        return dict(self.result)


def _misconfigured_llm() -> LLMService:
    raise ValueError("Unknown LLM_PROVIDER 'phi4'")


@contextmanager
def _tripwire() -> Iterator[list[str]]:
    """Providers that record any use. A raising tripwire would itself be
    swallowed by the best-effort guard, so use is recorded instead."""
    touched: list[str] = []

    def retriever() -> Retriever:
        touched.append("retriever")
        return Retriever()

    def llm_service() -> LLMService:
        touched.append("llm_service")
        return MockLLMService()

    providers = _providers(retriever=retriever, llm_service=llm_service)
    with _override(get_root_cause_providers, providers):
        yield touched


# ---------------------------------------------------------------------------
# The HIGH-risk gate
# ---------------------------------------------------------------------------


def test_high_risk_telemetry_triggers_and_stores_an_automatic_rca(client: TestClient) -> None:
    response = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))
    assert response.status_code == 201
    body = response.json()
    assert body["prediction"]["risk_level"] == "HIGH"

    with _test_db() as db:
        analysis = db.scalars(select(TelemetryRootCauseAnalysis)).one()
        prediction = db.scalars(select(TelemetryPrediction)).one()
        assert analysis.telemetry_id == body["id"]
        assert analysis.prediction_id == prediction.id
        assert prediction.telemetry_id == body["id"]


def test_low_risk_telemetry_never_touches_rag_or_the_llm(client: TestClient) -> None:
    with _tripwire() as touched:
        response = client.post(TELEMETRY_URL, json=_payload(NORMAL_READINGS))

    assert response.status_code == 201
    assert response.json()["prediction"]["risk_level"] == "LOW"
    assert touched == []
    with _test_db() as db:
        assert _count(db, TelemetryRootCauseAnalysis) == 0


@pytest.mark.parametrize(("risk_level", "probability"), [("LOW", 0.12), ("MEDIUM", 0.55)])
def test_non_high_risk_never_triggers_rca(
    client: TestClient, risk_level: str, probability: float
) -> None:
    with (
        _override(get_predictor, lambda: FixedPredictor(probability, risk_level)),
        _tripwire() as touched,
    ):
        response = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))

    assert response.status_code == 201
    assert response.json()["prediction"]["risk_level"] == risk_level
    assert touched == []
    with _test_db() as db:
        assert _count(db, TelemetryRootCauseAnalysis) == 0


def test_no_prediction_means_no_rca(client: TestClient) -> None:
    unavailable = PipelineFailurePredictor(model_path="/nonexistent/model.joblib")
    with _override(get_predictor, lambda: unavailable), _tripwire() as touched:
        response = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))

    assert response.status_code == 201
    assert response.json()["prediction"] is None
    assert touched == []


# ---------------------------------------------------------------------------
# Reuse: the stored prediction and the existing RCA service
# ---------------------------------------------------------------------------


def test_automatic_rca_explains_the_stored_prediction(client: TestClient) -> None:
    """A stored HIGH prediction no real model run would reproduce exactly."""
    llm = RecordingLLM()
    with (
        _override(get_predictor, lambda: FixedPredictor(0.9137, "HIGH")),
        _override(get_root_cause_providers, _providers(llm_service=lambda: llm)),
    ):
        body = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS)).json()

    expected = {"failure_prediction": True, "failure_probability": 0.9137, "risk_level": "HIGH"}
    assert body["prediction"] == expected
    assert len(llm.contexts) == 1
    assert llm.contexts[0]["prediction"] == expected
    assert client.get(_latest_url()).json()["prediction"] == expected


def test_automatic_rca_never_recomputes_the_prediction(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []
    original = PipelineFailurePredictor.predict

    def counting(self: PipelineFailurePredictor, features: dict[str, Any]) -> dict[str, Any]:
        calls.append(features)
        return original(self, features)

    monkeypatch.setattr(PipelineFailurePredictor, "predict", counting)
    client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))

    assert len(calls) == 1  # the ingestion prediction only
    with _test_db() as db:
        assert _count(db, TelemetryRootCauseAnalysis) == 1


def test_automatic_rca_uses_the_existing_rca_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Any, ...]] = []
    original = telemetry_service.explain_prediction

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(telemetry_service, "explain_prediction", spy)
    client.post(TELEMETRY_URL, json=_payload(NORMAL_READINGS, timestamp="2026-10-07T08:00:00Z"))
    assert calls == []
    client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))
    assert len(calls) == 1


def test_automatic_rca_matches_the_manual_endpoint(client: TestClient) -> None:
    """Same readings, same pipeline: the automatic and manual analyses agree."""
    client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))
    automatic = client.get(_latest_url()).json()
    manual = client.post("/api/v1/root-cause-analysis", json=HIGH_RISK_FEATURES).json()

    for field in MANUAL_RCA_FIELDS:
        assert automatic[field] == manual[field], field


def test_automatic_rca_receives_correctly_mapped_fields(client: TestClient) -> None:
    llm = RecordingLLM()
    with _override(get_root_cause_providers, _providers(llm_service=lambda: llm)):
        client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))

    assert len(llm.contexts) == 1
    # ML names, the telemetry's values, and nothing else (task_failures and
    # pipeline_status were 9 and "failed" in the payload).
    assert llm.contexts[0]["telemetry"] == HIGH_RISK_FEATURES


# ---------------------------------------------------------------------------
# Persistence and retrieval
# ---------------------------------------------------------------------------


def test_successful_rca_is_persisted(client: TestClient) -> None:
    client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))

    with _test_db() as db:
        analysis = db.scalars(select(TelemetryRootCauseAnalysis)).one()
        assert analysis.root_cause
        assert analysis.explanation
        assert analysis.evidence and all(isinstance(item, str) for item in analysis.evidence)
        assert analysis.recommended_actions
        assert all(isinstance(item, str) for item in analysis.recommended_actions)
        assert analysis.retrieved_sources
        assert all(set(source) == {"source", "score"} for source in analysis.retrieved_sources)
        assert analysis.prompt_version == PROMPT_VERSION
        assert analysis.llm_provider == "mock"
        assert analysis.created_at is not None


def test_latest_endpoint_returns_the_newest_analysis_for_the_pipeline(client: TestClient) -> None:
    first = client.post(
        TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS, timestamp="2026-10-07T09:00:00Z")
    ).json()
    newest = client.post(
        TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS, timestamp="2026-10-07T09:05:00Z")
    ).json()
    # Ingested last but observed earliest: "latest" follows observation time.
    client.post(
        TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS, timestamp="2026-10-07T08:00:00Z")
    )
    other = client.post(
        TELEMETRY_URL,
        json=_payload(HIGH_RISK_READINGS, pipeline_id="payments_pipeline"),
    ).json()

    response = client.get(_latest_url())
    assert response.status_code == 200
    latest = response.json()
    assert set(latest) == MANUAL_RCA_FIELDS | {
        "telemetry_id",
        "pipeline_id",
        "observed_at",
        "created_at",
    }
    assert latest["telemetry_id"] == newest["id"] != first["id"]
    assert latest["pipeline_id"] == "orders_pipeline"
    assert latest["observed_at"].startswith("2026-10-07T09:05:00")
    assert latest["prediction"] == newest["prediction"]

    payments = client.get(_latest_url("payments_pipeline")).json()
    assert payments["telemetry_id"] == other["id"]


def test_latest_endpoint_returns_null_when_there_is_no_analysis(client: TestClient) -> None:
    unknown = client.get(_latest_url("no_such_pipeline"))
    assert unknown.status_code == 200
    assert unknown.json() is None

    client.post(TELEMETRY_URL, json=_payload(NORMAL_READINGS))
    low_only = client.get(_latest_url())
    assert low_only.status_code == 200
    assert low_only.json() is None


# ---------------------------------------------------------------------------
# Best-effort: failures never affect ingestion
# ---------------------------------------------------------------------------


def test_rag_unavailable_follows_existing_behaviour(client: TestClient) -> None:
    """As with the manual endpoint, analysis proceeds without retrieved context."""
    with _override(get_root_cause_providers, _providers(retriever=lambda: Retriever())):
        response = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))

    assert response.status_code == 201
    latest = client.get(_latest_url()).json()
    assert latest["retrieved_sources"] == []
    assert latest["root_cause"]


def test_llm_unavailable_does_not_break_ingestion(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger=SERVICE_LOGGER)
    with _override(get_root_cause_providers, _providers(llm_service=lambda: UnavailableLLM())):
        response = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))

    assert response.status_code == 201
    body = response.json()
    assert body["prediction"]["risk_level"] == "HIGH"
    assert set(body) == TELEMETRY_FIELDS | {"prediction"}  # nothing leaks
    assert client.get(_latest_url()).json() is None
    with _test_db() as db:
        assert _count(db, TelemetryRecord) == 1
        assert _count(db, TelemetryPrediction) == 1
        assert _count(db, TelemetryRootCauseAnalysis) == 0
    assert _logged_with_context(caplog, body["id"], logging.WARNING)


@pytest.mark.parametrize("llm_class", [InvalidJsonLLM, WrongShapeLLM])
def test_invalid_llm_output_does_not_break_ingestion(
    client: TestClient, llm_class: type[LLMService]
) -> None:
    with _override(get_root_cause_providers, _providers(llm_service=lambda: llm_class())):
        response = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))

    assert response.status_code == 201
    assert response.json()["prediction"]["risk_level"] == "HIGH"
    with _test_db() as db:
        assert _count(db, TelemetryPrediction) == 1
        assert _count(db, TelemetryRootCauseAnalysis) == 0


@pytest.mark.parametrize(
    "providers",
    [
        _providers(retriever=lambda: ExplodingRetriever()),
        _providers(llm_service=_misconfigured_llm),
    ],
    ids=["retriever-crash", "misconfigured-llm-provider"],
)
def test_unexpected_rca_errors_do_not_break_ingestion(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    providers: Callable[[], RootCauseProviders],
) -> None:
    caplog.set_level(logging.ERROR, logger=SERVICE_LOGGER)
    with _override(get_root_cause_providers, providers):
        response = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))

    assert response.status_code == 201
    with _test_db() as db:
        assert _count(db, TelemetryPrediction) == 1
        assert _count(db, TelemetryRootCauseAnalysis) == 0
    assert _logged_with_context(caplog, response.json()["id"], logging.ERROR)


def test_failed_rca_write_rolls_back_only_the_rca(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The analysis succeeds but cannot be stored: telemetry and prediction stay."""
    original = telemetry_service.explain_prediction

    def unstorable(*args: Any, **kwargs: Any) -> Any:
        return original(*args, **kwargs).model_copy(update={"evidence": [object()]})

    monkeypatch.setattr(telemetry_service, "explain_prediction", unstorable)
    caplog.set_level(logging.ERROR, logger=SERVICE_LOGGER)
    response = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))

    assert response.status_code == 201
    assert response.json()["prediction"]["risk_level"] == "HIGH"
    with _test_db() as db:
        assert _count(db, TelemetryRecord) == 1
        assert _count(db, TelemetryPrediction) == 1
        assert _count(db, TelemetryRootCauseAnalysis) == 0
    assert _logged_with_context(caplog, response.json()["id"], logging.ERROR)


def test_failures_leave_no_orphan_or_partial_rca_rows(client: TestClient) -> None:
    for llm in (UnavailableLLM, InvalidJsonLLM, WrongShapeLLM):
        with _override(get_root_cause_providers, _providers(llm_service=llm)):
            client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))
    client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS))  # one success

    with _test_db() as db:
        assert _count(db, TelemetryRecord) == 4
        assert _count(db, TelemetryPrediction) == 4
        analyses = db.scalars(select(TelemetryRootCauseAnalysis)).all()
        assert len(analyses) == 1
        for analysis in analyses:
            assert analysis.telemetry is not None
            assert analysis.prediction is not None
            assert analysis.prediction.telemetry_id == analysis.telemetry_id


# ---------------------------------------------------------------------------
# Integrity and schema
# ---------------------------------------------------------------------------


def test_at_most_one_analysis_per_telemetry_record_and_prediction(client: TestClient) -> None:
    high = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS)).json()
    low = client.post(TELEMETRY_URL, json=_payload(NORMAL_READINGS)).json()

    with _test_db() as db:
        high_prediction = db.scalars(
            select(TelemetryPrediction).where(TelemetryPrediction.telemetry_id == high["id"])
        ).one()
        low_prediction = db.scalars(
            select(TelemetryPrediction).where(TelemetryPrediction.telemetry_id == low["id"])
        ).one()

        for telemetry_id, prediction_id in (
            (high["id"], low_prediction.id),  # same telemetry record
            (low["id"], high_prediction.id),  # same prediction
        ):
            db.add(
                TelemetryRootCauseAnalysis(
                    telemetry_id=telemetry_id,
                    prediction_id=prediction_id,
                    root_cause="duplicate",
                    explanation="duplicate",
                    evidence=[],
                    recommended_actions=[],
                    retrieved_sources=[],
                    prompt_version=PROMPT_VERSION,
                    llm_provider="mock",
                )
            )
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()
        assert _count(db, TelemetryRootCauseAnalysis) == 1

    columns = TelemetryRootCauseAnalysis.__table__.c
    assert columns.telemetry_id.unique is True and columns.telemetry_id.nullable is False
    assert columns.prediction_id.unique is True and columns.prediction_id.nullable is False
    assert {fk.target_fullname for fk in columns.telemetry_id.foreign_keys} == {
        "telemetry_records.id"
    }
    assert {fk.target_fullname for fk in columns.prediction_id.foreign_keys} == {
        "telemetry_predictions.id"
    }


def test_existing_tables_gain_no_rca_columns() -> None:
    assert set(TelemetryRecord.__table__.columns.keys()) == TELEMETRY_FIELDS
    assert set(TelemetryPrediction.__table__.columns.keys()) == {
        "id",
        "telemetry_id",
        "failure_prediction",
        "failure_probability",
        "risk_level",
        "created_at",
    }


def test_startup_adds_the_rca_table_to_an_existing_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The upgrade path: a Phase 6.2 database gains the new table, data intact."""
    engine = create_engine(f"sqlite:///{tmp_path / 'phase_6_2.sqlite3'}")
    TelemetryRecord.__table__.create(engine)
    TelemetryPrediction.__table__.create(engine)
    with engine.begin() as connection:
        connection.execute(
            TelemetryRecord.__table__.insert().values(
                id=1,
                pipeline_id="orders_pipeline",
                timestamp=datetime(2026, 10, 1, tzinfo=timezone.utc),
                cpu_utilization=92.0,
                memory_utilization=88.0,
                kafka_lag=7500,
                retry_count=8,
                processing_time_seconds=420.0,
                task_failures=3,
                pipeline_status="failed",
            )
        )
        connection.execute(
            TelemetryPrediction.__table__.insert().values(
                telemetry_id=1, failure_prediction=True, failure_probability=0.9, risk_level="HIGH"
            )
        )
    assert "telemetry_root_cause_analyses" not in inspect(engine).get_table_names()

    monkeypatch.setattr(init_db_module, "engine", engine)
    init_db_module.init_db()
    init_db_module.init_db()  # safe to run on every startup

    assert "telemetry_root_cause_analyses" in inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(TelemetryRecord)) == 1
        assert connection.scalar(select(func.count()).select_from(TelemetryPrediction)) == 1
    engine.dispose()


def test_ingestion_route_runs_in_the_thread_pool() -> None:
    """A slow analysis must block only its own request, not the event loop.

    FastAPI runs plain `def` endpoints in its worker thread pool; an
    `async def` endpoint doing this synchronous work would stall every other
    request for the duration of the LLM call.
    """
    assert not pyinspect.iscoroutinefunction(ingest_telemetry)


# ---------------------------------------------------------------------------
# Unchanged behaviour
# ---------------------------------------------------------------------------


def test_telemetry_response_shape_is_unchanged_for_high_risk(client: TestClient) -> None:
    body = client.post(TELEMETRY_URL, json=_payload(HIGH_RISK_READINGS)).json()
    assert set(body) == TELEMETRY_FIELDS | {"prediction"}


def test_manual_rca_endpoint_is_unchanged_and_stateless(client: TestClient) -> None:
    response = client.post("/api/v1/root-cause-analysis", json=HIGH_RISK_FEATURES)
    assert response.status_code == 200
    assert set(response.json()) == MANUAL_RCA_FIELDS
    assert response.json()["prediction"]["risk_level"] == "HIGH"

    with _test_db() as db:
        assert _count(db, TelemetryRecord) == 0
        assert _count(db, TelemetryPrediction) == 0
        assert _count(db, TelemetryRootCauseAnalysis) == 0


def test_predictions_endpoint_stays_stateless(client: TestClient) -> None:
    assert client.post("/api/v1/predictions", json=HIGH_RISK_FEATURES).status_code == 200
    with _test_db() as db:
        assert _count(db, TelemetryRecord) == 0
        assert _count(db, TelemetryPrediction) == 0
        assert _count(db, TelemetryRootCauseAnalysis) == 0


# ---------------------------------------------------------------------------
# End to end with the Phase 6.1 simulator
# ---------------------------------------------------------------------------


def test_simulated_incidents_trigger_rca_without_the_simulator_knowing(
    client: TestClient,
) -> None:
    """The ML-unaware simulator only POSTs telemetry; the backend does the rest.

    Asserts the invariant rather than a count: an analysis exists for exactly
    the records whose stored prediction is HIGH, and there is at least one.
    """
    start = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)
    times = iter([start + index * timedelta(seconds=5) for index in range(40)])
    summary = run_simulator(
        SimulatorConfig(pipelines=("orders_pipeline",), count=40, interval=0, seed=3),
        client=client,
        sleep=lambda _: None,
        clock=lambda: next(times),
    )
    assert summary.accepted == 40

    records = client.get("/api/v1/telemetry/orders_pipeline", params={"limit": 100}).json()
    high_ids = {
        r["id"] for r in records if r["prediction"] and r["prediction"]["risk_level"] == "HIGH"
    }
    assert high_ids, "the simulated incidents should reach HIGH risk"

    with _test_db() as db:
        analysed = set(db.scalars(select(TelemetryRootCauseAnalysis.telemetry_id)))
    assert analysed == high_ids
