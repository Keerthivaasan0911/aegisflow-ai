"""Tests for the GET /health endpoint.

The endpoint tests use the `client` fixture (conftest.py), so the database
probe runs against its temporary SQLite database, never the real
DATABASE_URL: results do not depend on whether PostgreSQL is running.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from app.db.session import SessionLocal, get_db
from app.main import app
from app.services.health_service import check_database

# The kind of detail a real connection error carries; none may reach a client.
LEAKY_URL = "postgresql://aegisflow:s3cret-pass@db.internal:5432/aegisflow"
SENSITIVE = ("s3cret-pass", "postgresql://", "db.internal", "could not connect")


class UnreachableSession:
    """Stands in for a session whose database is down."""

    def __init__(self) -> None:
        self.closed = False

    def execute(self, *args: Any, **kwargs: Any) -> None:
        raise OperationalError("SELECT 1", {}, Exception(f"could not connect to {LEAKY_URL}"))

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


# ---------------------------------------------------------------------------
# GET /health
# ---------------------------------------------------------------------------


def test_health_check_returns_200(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200


def test_health_check_response_body(client: TestClient) -> None:
    response = client.get("/health")
    body = response.json()
    assert body == {"status": "healthy", "service": "aegisflow-backend", "database": "ok"}


def test_unreachable_database_is_reported_with_status_200(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    session = UnreachableSession()
    fixture_override = app.dependency_overrides[get_db]

    def unreachable_db() -> Iterator[Any]:
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = unreachable_db
    caplog.set_level(logging.WARNING, logger="app.services.health_service")
    try:
        response = client.get("/health")
    finally:
        app.dependency_overrides[get_db] = fixture_override

    assert response.status_code == 200
    # Existing fields keep their meaning: the backend itself is up.
    assert response.json() == {
        "status": "healthy",
        "service": "aegisflow-backend",
        "database": "unreachable",
    }
    for text in (*SENSITIVE, "OperationalError", "Traceback"):
        assert text not in response.text
    for text in SENSITIVE:
        assert text not in caplog.text  # only the error type is logged
    assert session.closed  # released on failure too


# ---------------------------------------------------------------------------
# The probe itself, against real SQLite databases
# ---------------------------------------------------------------------------


@pytest.fixture
def sqlite_engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'health.sqlite3'}", poolclass=QueuePool)
    yield engine
    engine.dispose()


def test_probe_succeeds_and_returns_its_connection_at_once(sqlite_engine: Engine) -> None:
    sessions = sessionmaker(**{**SessionLocal.kw, "bind": sqlite_engine})
    with sessions() as db:
        assert check_database(db) == "ok"
        assert sqlite_engine.pool.checkedout() == 0  # not held until the session closes


def test_probe_reports_a_real_connection_failure(tmp_path: Path) -> None:
    # A database file in a directory that does not exist cannot be opened.
    unopenable = tmp_path / "missing-dir" / "db.sqlite3"
    engine = create_engine(f"sqlite:///{unopenable}", poolclass=QueuePool)
    try:
        with sessionmaker(bind=engine)() as db:
            assert check_database(db) == "unreachable"
        assert engine.pool.checkedout() == 0
    finally:
        engine.dispose()
