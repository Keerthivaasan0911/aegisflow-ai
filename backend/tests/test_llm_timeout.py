"""Phase 6.6: ingestion when the language model answers too slowly.

Runs the real OpenAICompatibleProvider against a local stub server that
receives the request but withholds its answer, so the provider's own
timeout fires. The timeout is short (0.5 s), so the test stays fast; the
server would hold the request for up to 10 s. No real model is needed.

Expected, by the established best-effort policy: ingestion succeeds, the
telemetry, prediction and alert are stored, no analysis row is written,
and no database connection is held while the model is being waited on.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

import app.models.alert  # noqa: F401  (registers pipeline_alerts)
import app.models.telemetry  # noqa: F401  (registers telemetry, predictions, analyses)
from app.db.session import Base, SessionLocal, get_db
from app.llm.openai_compatible_provider import OpenAICompatibleProvider
from app.main import app
from app.ml.predictor import get_predictor
from app.models.alert import PipelineAlert
from app.models.prediction import TelemetryPrediction
from app.models.root_cause import TelemetryRootCauseAnalysis
from app.models.telemetry import TelemetryRecord
from app.schemas.telemetry import TelemetryCreate
from app.services import telemetry_service
from app.services.root_cause_service import RootCauseProviders, get_root_cause_providers
from rag.retrieval.retriever import Retriever

PROVIDER_TIMEOUT = 0.5  # seconds, for this test only; production uses the configured LLM timeout
SERVER_HOLD = 10.0  # the stub would answer after this long, far beyond the timeout
SERVICE_LOGGER = "app.services.telemetry_service"


class SlowLLMServer:
    """An OpenAI-compatible endpoint that receives requests but answers late."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.on_request: Callable[[], None] = lambda: None
        self._release = threading.Event()
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - http.server naming
                length = int(self.headers.get("Content-Length", "0"))
                server.requests.append(json.loads(self.rfile.read(length) or b"{}"))
                server.on_request()
                server._release.wait(SERVER_HOLD)
                try:
                    self.send_response(503)
                    self.end_headers()
                except OSError:
                    pass  # the client gave up long ago

            def log_message(self, *args: Any) -> None:
                pass

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}/v1"

    def start(self) -> SlowLLMServer:
        self._thread.start()
        return self

    def close(self) -> None:
        self._release.set()
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


@pytest.fixture
def slow_llm() -> Iterator[SlowLLMServer]:
    server = SlowLLMServer().start()
    yield server
    server.close()


def _providers(server: SlowLLMServer) -> RootCauseProviders:
    provider = OpenAICompatibleProvider(
        base_url=server.base_url, model="phi-4-test", timeout=PROVIDER_TIMEOUT
    )
    return RootCauseProviders(retriever=Retriever, llm_service=lambda: provider)


class HighRiskPredictor:
    def predict(self, features: dict[str, Any]) -> dict[str, Any]:
        return {"failure_prediction": True, "failure_probability": 0.9, "risk_level": "HIGH"}


def _telemetry() -> TelemetryCreate:
    return TelemetryCreate(
        pipeline_id="orders_pipeline",
        timestamp=datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc),
        cpu_utilization=92,
        memory_utilization=88,
        kafka_lag=7500,
        retry_count=8,
        processing_time_seconds=420,
        task_failures=3,
        pipeline_status="failed",
    )


def _counts(sessions: sessionmaker[Session]) -> tuple[int, int, int, int]:
    with sessions() as db:
        return tuple(  # type: ignore[return-value]
            db.scalar(select(func.count()).select_from(model))
            for model in (
                TelemetryRecord,
                TelemetryPrediction,
                PipelineAlert,
                TelemetryRootCauseAnalysis,
            )
        )


def _causes(error: BaseException | None) -> list[type[BaseException]]:
    chain = []
    while error is not None:
        chain.append(type(error))
        error = error.__cause__
    return chain


# ---------------------------------------------------------------------------
# Service level
# ---------------------------------------------------------------------------


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'llm_timeout.sqlite3'}", poolclass=QueuePool)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_llm_timeout_keeps_ingestion_successful(
    engine: Engine, slow_llm: SlowLLMServer, caplog: pytest.LogCaptureFixture
) -> None:
    sessions = sessionmaker(**{**SessionLocal.kw, "bind": engine})
    checked_out_while_waiting: list[int] = []
    slow_llm.on_request = lambda: checked_out_while_waiting.append(engine.pool.checkedout())
    caplog.set_level(logging.WARNING, logger=SERVICE_LOGGER)

    started = time.monotonic()
    with sessions() as db:
        record = telemetry_service.create_telemetry_record(
            db, _telemetry(), HighRiskPredictor(), _providers(slow_llm)
        )
        assert record.prediction.risk_level == "HIGH"  # the response read-back works
    elapsed = time.monotonic() - started

    assert len(slow_llm.requests) == 1  # the model was really asked
    assert slow_llm.requests[0]["model"] == "phi-4-test"
    assert checked_out_while_waiting == [0]  # no connection held during the wait
    assert elapsed < SERVER_HOLD / 2  # the timeout ended the wait, not the server

    # Telemetry, prediction and alert stored; no partial analysis row.
    assert _counts(sessions) == (1, 1, 1, 0)

    failures = [r for r in caplog.records if "root-cause analysis unavailable" in r.getMessage()]
    assert len(failures) == 1
    assert httpx.ReadTimeout in _causes(failures[0].exc_info[1])  # a real timeout


# ---------------------------------------------------------------------------
# API level
# ---------------------------------------------------------------------------


def test_api_ingestion_returns_201_when_the_llm_times_out(
    client: TestClient, slow_llm: SlowLLMServer
) -> None:
    app.dependency_overrides[get_predictor] = lambda: HighRiskPredictor()
    app.dependency_overrides[get_root_cause_providers] = lambda: _providers(slow_llm)
    try:
        response = client.post("/api/v1/telemetry", json=_telemetry().model_dump(mode="json"))
    finally:
        app.dependency_overrides.pop(get_predictor, None)
        app.dependency_overrides.pop(get_root_cause_providers, None)

    assert response.status_code == 201
    assert response.json()["prediction"]["risk_level"] == "HIGH"
    assert len(slow_llm.requests) == 1

    sessions_gen = app.dependency_overrides[get_db]()
    db = next(sessions_gen)
    try:
        assert db.scalar(select(func.count()).select_from(TelemetryRecord)) == 1
        assert db.scalar(select(func.count()).select_from(PipelineAlert)) == 1
        assert db.scalar(select(func.count()).select_from(TelemetryRootCauseAnalysis)) == 0
    finally:
        sessions_gen.close()
