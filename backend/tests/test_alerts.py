"""Tests for Phase 6.5: pipeline alerts.

Uses the existing `client` fixture (a fresh temporary SQLite database per
test, the mock LLM provider). Most tests drive risk levels through a
scripted predictor so every case is exact; the simulator test uses the real
trained model.
"""

from __future__ import annotations

import itertools
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db import init_db as init_db_module
from app.db.session import Base, get_db
from app.llm.base import LLMService, LLMUnavailableError
from app.llm.factory import get_llm_service
from app.main import app
from app.ml.predictor import get_predictor
from app.models.alert import PipelineAlert
from app.models.prediction import TelemetryPrediction
from app.models.root_cause import TelemetryRootCauseAnalysis
from app.models.telemetry import TelemetryRecord
from app.rag.retriever import get_retriever
from app.services import alert_service, telemetry_service
from app.services.root_cause_service import RootCauseProviders, get_root_cause_providers
from app.simulation.__main__ import SimulatorConfig, run_simulator

ALERTS_URL = "/api/v1/alerts"
TELEMETRY_URL = "/api/v1/telemetry"
SERVICE_LOGGER = "app.services.telemetry_service"

ALERT_FIELDS = {
    "id",
    "pipeline_id",
    "status",
    "first_telemetry_id",
    "last_telemetry_id",
    "opened_at",
    "last_seen_at",
    "high_observation_count",
    "peak_failure_probability",
    "latest_failure_probability",
    "acknowledged_at",
    "resolved_at",
    "resolution",
    "created_at",
    "updated_at",
}

T0 = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)
_ticks = itertools.count(1)


class ScriptedPredictor:
    """Returns predictions in order: "LOW"/"MEDIUM"/"HIGH", a probability,
    or None to simulate the model being unavailable for that observation."""

    LEVELS = {"LOW": 0.10, "MEDIUM": 0.40, "HIGH": 0.80}

    def __init__(self, script: list[str | float | None]) -> None:
        self.script = list(script)

    def predict(self, features: dict[str, Any]) -> dict[str, Any]:
        step = self.script.pop(0)
        if step is None:
            raise RuntimeError("model unavailable")
        probability = step if isinstance(step, float) else self.LEVELS[step]
        risk = "HIGH" if probability >= 0.7 else "MEDIUM" if probability >= 0.3 else "LOW"
        return {
            "failure_prediction": probability >= 0.5,
            "failure_probability": probability,
            "risk_level": risk,
        }


def _payload(pipeline_id: str) -> dict[str, object]:
    return {
        "pipeline_id": pipeline_id,
        "timestamp": (T0 + timedelta(seconds=5 * next(_ticks))).isoformat(),
        "cpu_utilization": 50,
        "memory_utilization": 50,
        "kafka_lag": 100,
        "retry_count": 1,
        "processing_time_seconds": 100,
        "task_failures": 0,
        "pipeline_status": "running",
    }


def _ingest(
    client: TestClient, script: list[str | float | None], pipeline_id: str = "orders_pipeline"
) -> list[dict[str, Any]]:
    """POST one observation per scripted prediction; return the response bodies."""
    predictor = ScriptedPredictor(script)
    app.dependency_overrides[get_predictor] = lambda: predictor
    try:
        bodies = []
        for _ in range(len(script)):
            response = client.post(TELEMETRY_URL, json=_payload(pipeline_id))
            assert response.status_code == 201
            bodies.append(response.json())
        return bodies
    finally:
        app.dependency_overrides.pop(get_predictor, None)


@contextmanager
def _test_db() -> Iterator[Session]:
    sessions = app.dependency_overrides[get_db]()
    db = next(sessions)
    try:
        yield db
    finally:
        sessions.close()


def _alerts(pipeline_id: str | None = None) -> list[PipelineAlert]:
    with _test_db() as db:
        stmt = select(PipelineAlert).order_by(PipelineAlert.id)
        if pipeline_id is not None:
            stmt = stmt.where(PipelineAlert.pipeline_id == pipeline_id)
        alerts = list(db.execute(stmt).scalars())
        db.expunge_all()
        return alerts


def _only_alert() -> PipelineAlert:
    alerts = _alerts()
    assert len(alerts) == 1
    return alerts[0]


# ---------------------------------------------------------------------------
# A. Creation
# ---------------------------------------------------------------------------


def test_high_prediction_opens_an_alert(client: TestClient) -> None:
    (body,) = _ingest(client, [0.83])
    alert = _only_alert()
    assert alert.status == "open"
    assert alert.pipeline_id == "orders_pipeline"
    assert alert.first_telemetry_id == alert.last_telemetry_id == body["id"]
    assert alert.high_observation_count == 1
    assert alert.peak_failure_probability == alert.latest_failure_probability == 0.83
    assert alert.consecutive_non_high == 0
    assert alert.acknowledged_at is None and alert.resolved_at is None
    assert alert.resolution is None


def test_alert_times_are_observation_timestamps(client: TestClient) -> None:
    first, _, last = _ingest(client, ["HIGH", "HIGH", "HIGH"])
    alert = _only_alert()
    assert alert.opened_at.isoformat().startswith(first["timestamp"][:19])
    assert alert.last_seen_at.isoformat().startswith(last["timestamp"][:19])


# ---------------------------------------------------------------------------
# B. No alert
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "step",
    ["LOW", "MEDIUM", 0.65, None],
    ids=["low", "medium", "medium-with-failure-prediction", "no-prediction"],
)
def test_non_high_never_opens_an_alert(client: TestClient, step: str | float | None) -> None:
    (body,) = _ingest(client, [step])
    if step == 0.65:
        assert body["prediction"]["failure_prediction"] is True
        assert body["prediction"]["risk_level"] == "MEDIUM"
    assert _alerts() == []


# ---------------------------------------------------------------------------
# C. Deduplication
# ---------------------------------------------------------------------------


def test_consecutive_highs_update_one_alert(client: TestClient) -> None:
    bodies = _ingest(client, [0.72, 0.81, 0.76])
    alert = _only_alert()
    assert alert.high_observation_count == 3
    assert alert.peak_failure_probability == 0.81
    assert alert.latest_failure_probability == 0.76
    assert alert.first_telemetry_id == bodies[0]["id"]
    assert alert.last_telemetry_id == bodies[2]["id"]


def test_database_allows_one_active_alert_per_pipeline(client: TestClient) -> None:
    _ingest(client, ["HIGH"])
    with _test_db() as db:
        for status, accepted in (("acknowledged", False), ("open", False), ("resolved", True)):
            db.add(
                PipelineAlert(
                    pipeline_id="orders_pipeline",
                    status=status,
                    opened_at=T0,
                    last_seen_at=T0,
                    high_observation_count=1,
                    peak_failure_probability=0.8,
                    latest_failure_probability=0.8,
                )
            )
            if accepted:
                db.commit()
            else:
                with pytest.raises(IntegrityError):
                    db.commit()
                db.rollback()


def test_concurrent_open_falls_back_to_the_existing_alert(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another request opens the alert between our lookup and our insert."""
    _ingest(client, ["HIGH"])
    original = alert_service._active_alert
    calls = {"count": 0}

    def lookup_misses_once(db: Session, pipeline_id: str) -> PipelineAlert | None:
        calls["count"] += 1
        return None if calls["count"] == 1 else original(db, pipeline_id)

    monkeypatch.setattr(alert_service, "_active_alert", lookup_misses_once)
    _ingest(client, ["HIGH"])

    alert = _only_alert()
    assert alert.status == "open"
    assert alert.high_observation_count == 2


# ---------------------------------------------------------------------------
# D. Pipeline isolation
# ---------------------------------------------------------------------------


def test_each_pipeline_has_its_own_alert(client: TestClient) -> None:
    _ingest(client, ["HIGH"], "orders_pipeline")
    _ingest(client, ["HIGH", "HIGH"], "payments_pipeline")
    _ingest(client, ["LOW"] * 4, "orders_pipeline")  # recovery on orders only

    assert [a.status for a in _alerts("orders_pipeline")] == ["resolved"]
    payments = _alerts("payments_pipeline")
    assert [a.status for a in payments] == ["open"]
    assert payments[0].high_observation_count == 2


# ---------------------------------------------------------------------------
# E. Automatic resolution
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("recoveries", "resolved"), [(1, False), (3, False), (4, True)])
def test_auto_resolves_after_four_non_high(
    client: TestClient, recoveries: int, resolved: bool
) -> None:
    _ingest(client, ["HIGH"] + ["LOW", "MEDIUM", "LOW", "MEDIUM"][:recoveries])
    alert = _only_alert()
    assert (alert.status == "resolved") is resolved
    if resolved:
        assert alert.resolution == "auto"
        assert alert.resolved_at is not None
    else:
        assert alert.consecutive_non_high == recoveries


def test_high_resets_the_recovery_count(client: TestClient) -> None:
    _ingest(client, ["HIGH", "LOW", "LOW", "LOW", "HIGH", "LOW", "LOW", "LOW"])
    alert = _only_alert()
    assert alert.status == "open"
    assert alert.consecutive_non_high == 3
    assert alert.high_observation_count == 2


def test_missing_prediction_neither_counts_nor_resets(client: TestClient) -> None:
    _ingest(client, ["HIGH", "LOW", "LOW", "LOW", None, None])
    alert = _only_alert()
    assert (alert.status, alert.consecutive_non_high) == ("open", 3)
    _ingest(client, ["LOW"])
    assert _only_alert().status == "resolved"


def test_acknowledged_alert_also_auto_resolves(client: TestClient) -> None:
    _ingest(client, ["HIGH"])
    client.post(f"{ALERTS_URL}/{_only_alert().id}/acknowledge")
    _ingest(client, ["LOW"] * 4)
    alert = _only_alert()
    assert (alert.status, alert.resolution) == ("resolved", "auto")
    assert alert.acknowledged_at is not None


def test_out_of_order_high_does_not_move_last_seen_back(client: TestClient) -> None:
    """Through ingestion: an older HIGH arriving late leaves last_seen_at alone."""
    predictor = ScriptedPredictor(["HIGH", "HIGH"])
    app.dependency_overrides[get_predictor] = lambda: predictor
    try:
        for minute in (10, 5):
            payload = {
                **_payload("orders_pipeline"),
                "timestamp": (T0 + timedelta(minutes=minute)).isoformat(),
            }
            assert client.post(TELEMETRY_URL, json=payload).status_code == 201
    finally:
        app.dependency_overrides.pop(get_predictor, None)

    alert = _only_alert()
    assert alert.high_observation_count == 2
    assert alert.last_seen_at.isoformat()[:19] == (T0 + timedelta(minutes=10)).isoformat()[:19]


def test_high_after_resolution_opens_a_new_alert(client: TestClient) -> None:
    _ingest(client, ["HIGH", "LOW", "LOW", "LOW", "LOW", "HIGH"])
    assert [a.status for a in _alerts()] == ["resolved", "open"]


def test_configured_resolution_count_is_respected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "alert_auto_resolve_after", 2)
    _ingest(client, ["HIGH", "LOW", "LOW"])
    assert _only_alert().status == "resolved"


def test_default_resolution_count_is_four() -> None:
    assert get_settings().alert_auto_resolve_after == 4


# ---------------------------------------------------------------------------
# F. Manual lifecycle
# ---------------------------------------------------------------------------


def test_acknowledge_is_idempotent(client: TestClient) -> None:
    _ingest(client, ["HIGH"])
    url = f"{ALERTS_URL}/{_only_alert().id}/acknowledge"
    first = client.post(url)
    assert first.status_code == 200
    assert first.json()["status"] == "acknowledged"
    assert first.json()["acknowledged_at"] is not None

    second = client.post(url)
    assert second.status_code == 200
    assert second.json()["acknowledged_at"] == first.json()["acknowledged_at"]


@pytest.mark.parametrize("acknowledge_first", [False, True], ids=["from-open", "from-acknowledged"])
def test_manual_resolve(client: TestClient, acknowledge_first: bool) -> None:
    _ingest(client, ["HIGH"])
    alert_id = _only_alert().id
    if acknowledge_first:
        client.post(f"{ALERTS_URL}/{alert_id}/acknowledge")

    first = client.post(f"{ALERTS_URL}/{alert_id}/resolve")
    assert first.status_code == 200
    assert (first.json()["status"], first.json()["resolution"]) == ("resolved", "manual")

    second = client.post(f"{ALERTS_URL}/{alert_id}/resolve")
    assert second.status_code == 200
    assert second.json()["resolved_at"] == first.json()["resolved_at"]


def test_acknowledging_a_resolved_alert_conflicts(client: TestClient) -> None:
    _ingest(client, ["HIGH"])
    alert_id = _only_alert().id
    client.post(f"{ALERTS_URL}/{alert_id}/resolve")
    response = client.post(f"{ALERTS_URL}/{alert_id}/acknowledge")
    assert response.status_code == 409
    assert _only_alert().status == "resolved"


@pytest.mark.parametrize("method_path", ["GET ", "POST /acknowledge", "POST /resolve"])
def test_unknown_alert_is_404(client: TestClient, method_path: str) -> None:
    method, suffix = method_path.split(" ")
    response = client.request(method, f"{ALERTS_URL}/999999{suffix}")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# G. API
# ---------------------------------------------------------------------------


def _three_alerts(client: TestClient) -> dict[str, int]:
    """Open on 'a', acknowledged on 'b', resolved on 'c' (opened in that order)."""
    for pipeline_id in ("a", "b", "c"):
        _ingest(client, ["HIGH"], pipeline_id)
    ids = {alert.pipeline_id: alert.id for alert in _alerts()}
    client.post(f"{ALERTS_URL}/{ids['b']}/acknowledge")
    client.post(f"{ALERTS_URL}/{ids['c']}/resolve")
    return ids


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("", ["b", "a"]),
        ("?status=active", ["b", "a"]),
        ("?status=open", ["a"]),
        ("?status=acknowledged", ["b"]),
        ("?status=resolved", ["c"]),
        ("?status=all", ["c", "b", "a"]),
        ("?status=all&pipeline_id=b", ["b"]),
        ("?status=all&limit=1", ["c"]),
    ],
)
def test_list_filters_and_newest_first(client: TestClient, query: str, expected: list[str]) -> None:
    _three_alerts(client)
    response = client.get(f"{ALERTS_URL}{query}")
    assert response.status_code == 200
    assert [alert["pipeline_id"] for alert in response.json()] == expected


def test_list_is_empty_without_alerts(client: TestClient) -> None:
    response = client.get(ALERTS_URL)
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize("query", ["?limit=0", "?limit=201", "?status=urgent", "?pipeline_id="])
def test_list_rejects_invalid_parameters(client: TestClient, query: str) -> None:
    assert client.get(f"{ALERTS_URL}{query}").status_code == 422


def test_alert_response_shape(client: TestClient) -> None:
    _ingest(client, ["HIGH"])
    alert_id = _only_alert().id
    body = client.get(f"{ALERTS_URL}/{alert_id}").json()
    assert set(body) == ALERT_FIELDS  # consecutive_non_high stays internal
    assert body["id"] == alert_id
    assert body["status"] == "open"


# ---------------------------------------------------------------------------
# H. Persistence
# ---------------------------------------------------------------------------


def test_alert_table_and_indexes_exist(client: TestClient) -> None:
    with _test_db() as db:
        inspector = inspect(db.get_bind())
        assert "pipeline_alerts" in inspector.get_table_names()
        indexes = {index["name"]: index for index in inspector.get_indexes("pipeline_alerts")}
        assert indexes["uq_pipeline_alerts_one_active"]["unique"]
        assert "ix_pipeline_alerts_pipeline_status" in indexes
        assert "ix_pipeline_alerts_opened_at" in indexes


def test_startup_adds_the_alert_table_to_an_existing_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'phase_6_4.sqlite3'}")
    for model in (TelemetryRecord, TelemetryPrediction, TelemetryRootCauseAnalysis):
        model.__table__.create(engine)
    assert "pipeline_alerts" not in inspect(engine).get_table_names()

    monkeypatch.setattr(init_db_module, "engine", engine)
    init_db_module.init_db()
    init_db_module.init_db()  # safe on every startup

    assert "pipeline_alerts" in inspect(engine).get_table_names()
    engine.dispose()


def test_deleting_telemetry_keeps_the_alert_and_clears_its_links(tmp_path: Path) -> None:
    """ON DELETE SET NULL, with foreign keys enforced as on PostgreSQL."""
    engine = create_engine(f"sqlite:///{tmp_path / 'fk.sqlite3'}")

    def enforce_foreign_keys(connection: Any, _: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    event.listen(engine, "connect", enforce_foreign_keys)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        record = TelemetryRecord(
            pipeline_id="orders_pipeline",
            timestamp=T0,
            cpu_utilization=90,
            memory_utilization=90,
            kafka_lag=7000,
            retry_count=8,
            processing_time_seconds=400,
            task_failures=2,
            pipeline_status="failed",
        )
        db.add(record)
        db.flush()
        alert = PipelineAlert(
            pipeline_id="orders_pipeline",
            status="open",
            first_telemetry_id=record.id,
            last_telemetry_id=record.id,
            opened_at=T0,
            last_seen_at=T0,
            high_observation_count=1,
            peak_failure_probability=0.9,
            latest_failure_probability=0.9,
        )
        db.add(alert)
        db.commit()

        db.delete(record)
        db.commit()
        db.expire_all()
        kept = db.get(PipelineAlert, alert.id)
        assert kept is not None
        assert (kept.first_telemetry_id, kept.last_telemetry_id) == (None, None)
    engine.dispose()


def test_existing_tables_gain_no_alert_columns() -> None:
    assert len(TelemetryRecord.__table__.columns) == 11
    assert set(TelemetryPrediction.__table__.columns.keys()) == {
        "id",
        "telemetry_id",
        "failure_prediction",
        "failure_probability",
        "risk_level",
        "created_at",
    }
    assert "alert" not in " ".join(TelemetryRootCauseAnalysis.__table__.columns.keys())


# ---------------------------------------------------------------------------
# I/J. Failure isolation and ordering
# ---------------------------------------------------------------------------


def test_broken_alert_step_does_not_affect_ingestion(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def database_error(db: Session, record: TelemetryRecord, prediction: Any, **_: Any) -> None:
        # A real database failure: the status check constraint rejects this row.
        db.add(
            PipelineAlert(
                pipeline_id=record.pipeline_id,
                status="bogus",
                opened_at=T0,
                last_seen_at=T0,
                high_observation_count=1,
                peak_failure_probability=0.8,
                latest_failure_probability=0.8,
            )
        )
        db.commit()

    monkeypatch.setattr(alert_service, "process_prediction", database_error)
    caplog.set_level(logging.ERROR, logger=SERVICE_LOGGER)
    (body,) = _ingest(client, ["HIGH"])

    assert body["prediction"]["risk_level"] == "HIGH"
    with _test_db() as db:
        assert db.scalar(select(func.count()).select_from(TelemetryRecord)) == 1
        assert db.scalar(select(func.count()).select_from(TelemetryPrediction)) == 1
        assert db.scalar(select(func.count()).select_from(TelemetryRootCauseAnalysis)) == 1
        assert db.scalar(select(func.count()).select_from(PipelineAlert)) == 0
    assert any(
        f"id={body['id']}" in record.getMessage()
        and "risk_level=HIGH" in record.getMessage()
        and record.exc_info is not None
        for record in caplog.records
        if record.name == SERVICE_LOGGER
    )


def test_rca_failure_does_not_affect_the_alert(client: TestClient) -> None:
    class UnavailableLLM(LLMService):
        def generate_analysis(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
            raise LLMUnavailableError("Phi-4 unreachable")

    app.dependency_overrides[get_root_cause_providers] = lambda: RootCauseProviders(
        retriever=get_retriever, llm_service=UnavailableLLM
    )
    try:
        _ingest(client, ["HIGH"])
    finally:
        app.dependency_overrides.pop(get_root_cause_providers, None)

    assert _only_alert().status == "open"
    with _test_db() as db:
        assert db.scalar(select(func.count()).select_from(TelemetryRootCauseAnalysis)) == 0


def test_alert_is_committed_before_rca_starts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, int] = {}
    original = telemetry_service.explain_prediction

    def spy(*args: Any, **kwargs: Any) -> Any:
        with _test_db() as other_session:  # sees committed rows only
            seen["alerts"] = other_session.scalar(select(func.count()).select_from(PipelineAlert))
        return original(*args, **kwargs)

    monkeypatch.setattr(telemetry_service, "explain_prediction", spy)
    _ingest(client, ["HIGH"])
    assert seen == {"alerts": 1}


# ---------------------------------------------------------------------------
# K. Compatibility
# ---------------------------------------------------------------------------


def test_telemetry_response_shape_is_unchanged(client: TestClient) -> None:
    (body,) = _ingest(client, ["HIGH"])
    assert "alert" not in body
    assert set(body) >= {"id", "pipeline_id", "prediction"}
    assert len(body) == 12  # the eleven telemetry fields + prediction


def test_stateless_endpoints_create_no_alerts(client: TestClient) -> None:
    features = {
        "cpu_usage": 92,
        "memory_usage": 88,
        "kafka_lag": 7500,
        "retry_count": 8,
        "processing_time": 420,
    }
    assert client.post("/api/v1/predictions", json=features).status_code == 200
    assert client.post("/api/v1/root-cause-analysis", json=features).status_code == 200
    assert _alerts() == []


# ---------------------------------------------------------------------------
# L. Simulator
# ---------------------------------------------------------------------------


def test_simulated_incidents_give_one_alert_each(client: TestClient) -> None:
    """Replays the stored predictions independently and expects the same alerts."""
    start = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)
    times = iter([start + index * timedelta(seconds=5) for index in range(120)])
    summary = run_simulator(
        SimulatorConfig(pipelines=("orders_pipeline",), count=120, interval=0, seed=3),
        client=client,
        sleep=lambda _: None,
        clock=lambda: next(times),
    )
    assert summary.accepted == 120

    records = client.get("/api/v1/telemetry/orders_pipeline", params={"limit": 500}).json()
    risks = [r["prediction"]["risk_level"] for r in reversed(records) if r["prediction"]]

    expected, active, clear = 0, False, 0
    for risk in risks:
        if risk == "HIGH":
            expected += 0 if active else 1
            active, clear = True, 0
        elif active:
            clear += 1
            if clear >= get_settings().alert_auto_resolve_after:
                active, clear = False, 0

    alerts = _alerts()
    assert expected >= 2, "the seeded run should contain more than one incident"
    assert len(alerts) == expected
    assert sum(alert.high_observation_count for alert in alerts) == risks.count("HIGH")
    assert sum(alert.status != "resolved" for alert in alerts) <= 1
    assert all(alert.resolution == "auto" for alert in alerts if alert.status == "resolved")


def test_llm_provider_is_mock_for_these_tests() -> None:
    assert type(get_llm_service()).__name__ == "MockLLMService"
