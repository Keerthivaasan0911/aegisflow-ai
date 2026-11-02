"""Phase 7: the Copilot's read-only evidence snapshot.

Data is created through real ingestion (scripted predictions, mock LLM for
the automatic RCA), on a file-backed SQLite database with production
session settings.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

import app.models.alert  # noqa: F401
import app.models.telemetry  # noqa: F401
from app.db.session import Base, SessionLocal
from app.llm.mock_provider import MockLLMService
from app.models.alert import PipelineAlert
from app.models.prediction import TelemetryPrediction
from app.models.root_cause import TelemetryRootCauseAnalysis
from app.models.telemetry import TelemetryRecord
from app.schemas.telemetry import TelemetryCreate
from app.services import telemetry_service
from app.services.copilot_evidence_service import build_evidence_snapshot
from app.services.root_cause_service import RootCauseProviders
from rag.retrieval.retriever import Retriever

T0 = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)
PIPELINE = "orders_pipeline"
PROVIDERS = RootCauseProviders(retriever=Retriever, llm_service=MockLLMService)


class Scripted:
    """Predicts the given probability, or fails (None) to store no prediction."""

    def __init__(self, probability: float | None) -> None:
        self.probability = probability

    def predict(self, features: dict[str, Any]) -> dict[str, Any]:
        if self.probability is None:
            raise RuntimeError("model unavailable")
        p = self.probability
        risk = "HIGH" if p >= 0.7 else "MEDIUM" if p >= 0.3 else "LOW"
        return {"failure_prediction": p >= 0.5, "failure_probability": p, "risk_level": risk}


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'evidence.sqlite3'}", poolclass=QueuePool)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def sessions(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(**{**SessionLocal.kw, "bind": engine})


def ingest(
    sessions: sessionmaker[Session], probabilities: list[float | None], pipeline: str = PIPELINE
) -> list[int]:
    ids = []
    for index, probability in enumerate(probabilities):
        with sessions() as db:
            record = telemetry_service.create_telemetry_record(
                db,
                TelemetryCreate(
                    pipeline_id=pipeline,
                    timestamp=T0 + timedelta(minutes=index),
                    cpu_utilization=50 + index,
                    memory_utilization=60,
                    kafka_lag=100 * (index + 1),
                    retry_count=1,
                    processing_time_seconds=120,
                    task_failures=0,
                    pipeline_status="running",
                ),
                Scripted(probability),
                PROVIDERS,
            )
            ids.append(record.id)
    return ids


def snapshot(sessions: sessionmaker[Session], window: int = 20, pipeline: str = PIPELINE) -> Any:
    with sessions() as db:
        return build_evidence_snapshot(db, pipeline, window)


def test_unknown_pipeline_has_no_evidence_and_says_so(sessions: sessionmaker[Session]) -> None:
    snap = snapshot(sessions, pipeline="no_such_pipeline")
    assert not snap.has_telemetry and snap.risk_snapshot() is None
    assert snap.trend().direction == "insufficient_data"
    assert snap.evidence_items() == []
    assert "No telemetry is stored" in snap.limitations()[0]


def test_observations_are_newest_first_with_their_stored_predictions(
    sessions: sessionmaker[Session],
) -> None:
    ids = ingest(sessions, [0.1, 0.5, 0.9])
    snap = snapshot(sessions)
    assert [o.telemetry_id for o in snap.observations] == list(reversed(ids))
    with sessions() as db:
        stored = db.scalars(
            select(TelemetryPrediction).where(TelemetryPrediction.telemetry_id == ids[-1])
        ).one()
    risk = snap.risk_snapshot()
    assert risk is not None
    assert risk.telemetry_id == f"telemetry:{ids[-1]}"
    assert risk.prediction_id == f"prediction:{stored.id}"
    assert (risk.failure_probability, risk.risk_level, risk.failure_prediction) == (
        stored.failure_probability,
        stored.risk_level,
        stored.failure_prediction,
    )
    assert risk.source == "stored_ml_prediction"


def test_evidence_ids_are_grounded_and_unique(sessions: sessionmaker[Session]) -> None:
    ingest(sessions, [0.9, 0.9])
    items = snapshot(sessions).evidence_items()
    ids = [item.id for item in items]
    assert len(ids) == len(set(ids))
    assert {i.split(":")[0] for i in ids} == {"telemetry", "prediction", "alert", "rca"}
    with sessions() as db:
        alert_id = db.scalars(select(PipelineAlert.id)).one()
    assert f"alert:{alert_id}" in ids
    categories = {item.kind: item.category for item in items}
    assert categories == {
        "telemetry": "observed",
        "prediction": "ml_prediction",
        "alert": "observed",
        "rca": "rca_conclusion",
    }


def test_missing_predictions_are_explicit(sessions: sessionmaker[Session]) -> None:
    ingest(sessions, [0.2, None])
    snap = snapshot(sessions)
    assert snap.risk_snapshot() is None
    notes = " ".join(snap.limitations())
    assert "has no stored ML prediction" in notes
    assert "1 of the 2 observations" in notes
    assert snap.observations[0].prediction_id is None


@pytest.mark.parametrize(
    ("probabilities", "direction"),
    [
        ([0.1, 0.2, 0.8], "insufficient_data"),
        ([0.1, 0.2, 0.8, 0.9], "worsening"),
        ([0.9, 0.8, 0.2, 0.1], "improving"),
        ([0.5, 0.52, 0.51, 0.53], "stable"),
    ],
)
def test_trend_from_stored_predictions(
    sessions: sessionmaker[Session], probabilities: list[float], direction: str
) -> None:
    ingest(sessions, probabilities)
    trend = snapshot(sessions).trend()
    assert trend.direction == direction
    assert trend.prediction_count == len(probabilities)
    assert sum(trend.risk_counts.values()) == len(probabilities)
    assert trend.basis


def test_active_and_resolved_alerts_are_included(sessions: sessionmaker[Session]) -> None:
    ingest(sessions, [0.9, 0.1, 0.1, 0.1, 0.1, 0.9])  # resolves after 4 non-HIGH, then reopens
    snap = snapshot(sessions)
    assert [a.status for a in snap.active_alerts] == ["open"]
    assert [(a.status, a.resolution) for a in snap.resolved_alerts] == [("resolved", "auto")]


def test_latest_rca_is_included_and_its_scope_is_stated(sessions: sessionmaker[Session]) -> None:
    ids = ingest(sessions, [0.9, 0.1])  # analysis exists for the first, HIGH observation only
    snap = snapshot(sessions)
    assert snap.latest_rca is not None and snap.latest_rca.telemetry_id == ids[0]
    assert any("explains an earlier observation" in note for note in snap.limitations())


def test_no_rca_is_a_stated_limitation(sessions: sessionmaker[Session]) -> None:
    ingest(sessions, [0.1, 0.2])
    assert any("No root-cause analysis is stored" in n for n in snapshot(sessions).limitations())


def test_the_window_bounds_the_observations(sessions: sessionmaker[Session]) -> None:
    ingest(sessions, [0.1] * 6)
    assert len(snapshot(sessions, window=3).observations) == 3


def test_collection_is_read_only_and_releases_its_connection(
    engine: Engine, sessions: sessionmaker[Session]
) -> None:
    ingest(sessions, [0.9, 0.95])
    with sessions() as db:
        tables = (TelemetryRecord, TelemetryPrediction, PipelineAlert, TelemetryRootCauseAnalysis)
        counts_before = {m: db.scalar(select(func.count()).select_from(m)) for m in tables}

    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        with sessions() as db:
            build_evidence_snapshot(db, PIPELINE, 20)
            assert engine.pool.checkedout() == 0  # returned before the caller does anything slow
            assert not (db.new or db.dirty or db.deleted)
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert statements and all(s.lstrip().upper().startswith("SELECT") for s in statements)
    with sessions() as db:
        counts_after = {m: db.scalar(select(func.count()).select_from(m)) for m in counts_before}
    assert counts_after == counts_before
