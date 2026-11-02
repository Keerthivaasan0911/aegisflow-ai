"""Tests for Phase 6.2: automatic failure prediction during telemetry ingestion.

Uses the existing `client` fixture: a fresh temporary SQLite database per
test (via the `get_db` override) and the real trained model through the
existing `get_predictor` dependency. No running backend, PostgreSQL, or
Phi-4 server is needed.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import init_db as init_db_module
from app.db.session import get_db
from app.main import app
from app.ml.predictor import FEATURE_ORDER, PipelineFailurePredictor, get_predictor
from app.models.prediction import TelemetryPrediction
from app.models.telemetry import TelemetryRecord
from app.schemas.telemetry import TelemetryCreate
from app.services.prediction_service import prediction_request_from_telemetry
from app.simulation.__main__ import SimulatorConfig, run_simulator

SERVICE_LOGGER = "app.services.telemetry_service"
RECENT_URL = "/api/v1/telemetry/orders_pipeline/recent"

# The columns of telemetry_records before Phase 6.2 — also the telemetry
# fields of every telemetry response.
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
PREDICTION_FIELDS = {"failure_prediction", "failure_probability", "risk_level"}

# The same readings in both vocabularies. The ML-side dicts are written out
# literally, not derived through the mapping, so a broken mapping cannot
# hide itself by corrupting both sides of a comparison.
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
NORMAL_FEATURES = {
    "cpu_usage": 20,
    "memory_usage": 25,
    "kafka_lag": 30,
    "retry_count": 0,
    "processing_time": 40,
}
MIXED_READINGS = {
    "cpu_utilization": 62,
    "memory_utilization": 60,
    "kafka_lag": 1400,
    "retry_count": 3,
    "processing_time_seconds": 300,
}
MIXED_FEATURES = {
    "cpu_usage": 62,
    "memory_usage": 60,
    "kafka_lag": 1400,
    "retry_count": 3,
    "processing_time": 300,
}


def _payload(
    readings: dict[str, float],
    *,
    timestamp: str = "2026-10-07T09:00:00Z",
    task_failures: int = 0,
    pipeline_status: str = "running",
) -> dict[str, object]:
    return {
        "pipeline_id": "orders_pipeline",
        "timestamp": timestamp,
        **readings,
        "task_failures": task_failures,
        "pipeline_status": pipeline_status,
    }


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


# ---------------------------------------------------------------------------
# 1. Telemetry -> prediction mapping
# ---------------------------------------------------------------------------


def test_mapping_renames_telemetry_fields_to_model_features() -> None:
    telemetry = TelemetryCreate(**_payload(HIGH_RISK_READINGS))
    request = prediction_request_from_telemetry(telemetry)
    assert request.model_dump() == HIGH_RISK_FEATURES


def test_mapping_excludes_non_feature_fields() -> None:
    calm = TelemetryCreate(**_payload(HIGH_RISK_READINGS, task_failures=0))
    failing = TelemetryCreate(
        **_payload(HIGH_RISK_READINGS, task_failures=50, pipeline_status="failed")
    )
    dumped = prediction_request_from_telemetry(failing).model_dump()

    assert "task_failures" not in dumped
    assert "pipeline_status" not in dumped
    # Exactly the predictor's features, in the predictor's order.
    assert list(dumped) == FEATURE_ORDER
    # Non-feature fields have no influence on the request.
    assert prediction_request_from_telemetry(calm) == prediction_request_from_telemetry(failing)


# ---------------------------------------------------------------------------
# 2-6. Automatic prediction on ingestion
# ---------------------------------------------------------------------------


def test_ingestion_returns_an_automatic_prediction(client: TestClient) -> None:
    response = client.post("/api/v1/telemetry", json=_payload(HIGH_RISK_READINGS))
    assert response.status_code == 201
    body = response.json()

    # Every existing field is still there; the only addition is `prediction`.
    assert set(body) == TELEMETRY_FIELDS | {"prediction"}
    prediction = body["prediction"]
    assert set(prediction) == PREDICTION_FIELDS
    assert isinstance(prediction["failure_prediction"], bool)
    assert 0.0 <= prediction["failure_probability"] <= 1.0
    assert prediction["risk_level"] in {"LOW", "MEDIUM", "HIGH"}


@pytest.mark.parametrize(
    ("readings", "features"),
    [
        (HIGH_RISK_READINGS, HIGH_RISK_FEATURES),
        (NORMAL_READINGS, NORMAL_FEATURES),
        (MIXED_READINGS, MIXED_FEATURES),
    ],
)
def test_automatic_prediction_matches_the_what_if_endpoint(
    client: TestClient, readings: dict[str, float], features: dict[str, float]
) -> None:
    """One source of truth: ingestion and POST /predictions agree exactly."""
    automatic = client.post("/api/v1/telemetry", json=_payload(readings))
    what_if = client.post("/api/v1/predictions", json=features)

    assert automatic.status_code == 201
    assert what_if.status_code == 200
    assert automatic.json()["prediction"] == what_if.json()


def test_high_risk_telemetry_is_predicted_high(client: TestClient) -> None:
    prediction = client.post("/api/v1/telemetry", json=_payload(HIGH_RISK_READINGS)).json()[
        "prediction"
    ]
    assert prediction["risk_level"] == "HIGH"
    assert prediction["failure_prediction"] is True


def test_normal_telemetry_is_predicted_low(client: TestClient) -> None:
    prediction = client.post("/api/v1/telemetry", json=_payload(NORMAL_READINGS)).json()[
        "prediction"
    ]
    assert prediction["risk_level"] == "LOW"
    assert prediction["failure_prediction"] is False


def test_recent_and_history_return_each_record_with_its_own_prediction(
    client: TestClient,
) -> None:
    batch = [
        (NORMAL_READINGS, "2026-10-07T09:00:00Z"),
        (HIGH_RISK_READINGS, "2026-10-07T09:00:05Z"),
        (MIXED_READINGS, "2026-10-07T09:00:10Z"),
    ]
    created = [
        client.post("/api/v1/telemetry", json=_payload(readings, timestamp=ts)).json()
        for readings, ts in batch
    ]

    recent = client.get(RECENT_URL, params={"limit": 10})
    assert recent.status_code == 200
    records = recent.json()

    # Newest first, exactly as before Phase 6.2.
    assert [r["id"] for r in records] == [c["id"] for c in reversed(created)]
    by_id = {c["id"]: c["prediction"] for c in created}
    for record in records:
        assert record["prediction"] is not None
        assert record["prediction"] == by_id[record["id"]]
    # The association is meaningful: different readings, different predictions.
    assert {r["prediction"]["risk_level"] for r in records} >= {"HIGH", "LOW"}

    history = client.get("/api/v1/telemetry/orders_pipeline").json()
    assert [(r["id"], r["prediction"]) for r in history] == [
        (r["id"], r["prediction"]) for r in records
    ]


# ---------------------------------------------------------------------------
# 7. Best-effort: prediction failures never lose telemetry
# ---------------------------------------------------------------------------


def test_model_unavailable_still_stores_telemetry(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger=SERVICE_LOGGER)
    unavailable = PipelineFailurePredictor(model_path="/nonexistent/model.joblib")
    app.dependency_overrides[get_predictor] = lambda: unavailable
    try:
        response = client.post("/api/v1/telemetry", json=_payload(HIGH_RISK_READINGS))
    finally:
        app.dependency_overrides.pop(get_predictor, None)

    assert response.status_code == 201
    body = response.json()
    assert body["prediction"] is None
    # No error details leak into the response.
    assert set(body) == TELEMETRY_FIELDS | {"prediction"}

    stored = client.get(RECENT_URL).json()
    assert [r["id"] for r in stored] == [body["id"]]
    assert stored[0]["prediction"] is None

    # Logged with context and traceback, not silently swallowed.
    logged = [r for r in caplog.records if r.name == SERVICE_LOGGER]
    assert any(
        f"id={body['id']}" in r.getMessage()
        and "pipeline_id=orders_pipeline" in r.getMessage()
        and r.exc_info is not None
        for r in logged
    )


def test_unexpected_prediction_error_still_stores_telemetry(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    class BrokenPredictor:
        def predict(self, features: dict[str, object]) -> dict[str, object]:
            raise RuntimeError("simulated predictor bug")

    caplog.set_level(logging.ERROR, logger=SERVICE_LOGGER)
    app.dependency_overrides[get_predictor] = lambda: BrokenPredictor()
    try:
        response = client.post("/api/v1/telemetry", json=_payload(NORMAL_READINGS))
    finally:
        app.dependency_overrides.pop(get_predictor, None)

    assert response.status_code == 201
    assert response.json()["prediction"] is None
    assert len(client.get(RECENT_URL).json()) == 1

    errors = [r for r in caplog.records if r.name == SERVICE_LOGGER and r.levelno == logging.ERROR]
    assert any(r.exc_info is not None and r.exc_info[0] is RuntimeError for r in errors)


# ---------------------------------------------------------------------------
# 8-10. Integrity and schema
# ---------------------------------------------------------------------------


def test_every_prediction_belongs_to_a_stored_telemetry_record(client: TestClient) -> None:
    client.post("/api/v1/telemetry", json=_payload(HIGH_RISK_READINGS))
    client.post("/api/v1/telemetry", json=_payload(NORMAL_READINGS))
    app.dependency_overrides[get_predictor] = lambda: PipelineFailurePredictor(
        model_path="/nonexistent/model.joblib"
    )
    try:
        client.post("/api/v1/telemetry", json=_payload(MIXED_READINGS))
    finally:
        app.dependency_overrides.pop(get_predictor, None)

    with _test_db() as db:
        assert _count(db, TelemetryRecord) == 3
        assert _count(db, TelemetryPrediction) == 2  # only the successful predictions
        orphans = db.scalar(
            select(func.count())
            .select_from(TelemetryPrediction)
            .outerjoin(TelemetryRecord, TelemetryPrediction.telemetry_id == TelemetryRecord.id)
            .where(TelemetryRecord.id.is_(None))
        )
        assert orphans == 0

    # The link is a required foreign key to telemetry_records.id.
    column = TelemetryPrediction.__table__.c.telemetry_id
    assert column.nullable is False
    assert {fk.target_fullname for fk in column.foreign_keys} == {"telemetry_records.id"}


def test_a_telemetry_record_cannot_have_two_predictions(client: TestClient) -> None:
    body = client.post("/api/v1/telemetry", json=_payload(HIGH_RISK_READINGS)).json()
    assert body["prediction"] is not None

    with _test_db() as db:
        db.add(
            TelemetryPrediction(
                telemetry_id=body["id"],
                failure_prediction=False,
                failure_probability=0.1,
                risk_level="LOW",
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
        remaining = db.scalar(
            select(func.count())
            .select_from(TelemetryPrediction)
            .where(TelemetryPrediction.telemetry_id == body["id"])
        )
        assert remaining == 1

    assert TelemetryPrediction.__table__.c.telemetry_id.unique is True


def test_telemetry_records_table_gains_no_prediction_columns(client: TestClient) -> None:
    """Schema guard: predictions live in their own table.

    Base.metadata.create_all() never alters existing tables, so a column added
    to telemetry_records would never reach an existing PostgreSQL database.
    Fresh test databases cannot reveal that, hence this explicit check.
    """
    assert set(TelemetryRecord.__table__.columns.keys()) == TELEMETRY_FIELDS
    with _test_db() as db:
        created = {c["name"] for c in inspect(db.get_bind()).get_columns("telemetry_records")}
    assert created == TELEMETRY_FIELDS


def test_startup_adds_the_prediction_table_to_an_existing_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The upgrade path: a pre-6.2 database gains the new table, data intact."""
    engine = create_engine(f"sqlite:///{tmp_path / 'pre_phase_6_2.sqlite3'}")
    TelemetryRecord.__table__.create(engine)
    with engine.begin() as connection:
        connection.execute(
            TelemetryRecord.__table__.insert().values(
                pipeline_id="orders_pipeline",
                timestamp=datetime(2026, 10, 1, tzinfo=timezone.utc),
                cpu_utilization=20.0,
                memory_utilization=25.0,
                kafka_lag=30,
                retry_count=0,
                processing_time_seconds=40.0,
                task_failures=0,
                pipeline_status="running",
            )
        )
    assert "telemetry_predictions" not in inspect(engine).get_table_names()

    monkeypatch.setattr(init_db_module, "engine", engine)
    init_db_module.init_db()
    init_db_module.init_db()  # safe to run on every startup

    inspector = inspect(engine)
    assert {"telemetry_records", "telemetry_predictions"} <= set(inspector.get_table_names())
    assert {c["name"] for c in inspector.get_columns("telemetry_records")} == TELEMETRY_FIELDS
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(TelemetryRecord)) == 1
    engine.dispose()


# ---------------------------------------------------------------------------
# Unchanged behaviour
# ---------------------------------------------------------------------------


def test_what_if_endpoint_stays_stateless(client: TestClient) -> None:
    response = client.post("/api/v1/predictions", json=HIGH_RISK_FEATURES)
    assert response.status_code == 200

    with _test_db() as db:
        assert _count(db, TelemetryRecord) == 0
        assert _count(db, TelemetryPrediction) == 0


def test_telemetry_stored_before_phase_6_2_reads_a_null_prediction(client: TestClient) -> None:
    with _test_db() as db:
        db.add(
            TelemetryRecord(
                pipeline_id="orders_pipeline",
                timestamp=datetime(2026, 10, 1, tzinfo=timezone.utc),
                cpu_utilization=20.0,
                memory_utilization=25.0,
                kafka_lag=30,
                retry_count=0,
                processing_time_seconds=40.0,
                task_failures=0,
                pipeline_status="running",
            )
        )
        db.commit()

    records = client.get(RECENT_URL).json()
    assert len(records) == 1
    assert records[0]["prediction"] is None


def test_simulated_telemetry_is_predicted_without_the_simulator_knowing(
    client: TestClient,
) -> None:
    """Phase 6.1's ML-unaware simulator feeds Phase 6.2 through ingestion alone."""
    start = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)
    times = iter([start + index * timedelta(seconds=5) for index in range(6)])
    summary = run_simulator(
        SimulatorConfig(pipelines=("orders_pipeline",), count=6, interval=0, seed=21),
        client=client,
        sleep=lambda _: None,
        clock=lambda: next(times),
    )
    assert summary.accepted == 6

    records = client.get(RECENT_URL, params={"limit": 10}).json()
    assert len(records) == 6
    assert all(set(r["prediction"]) == PREDICTION_FIELDS for r in records)
