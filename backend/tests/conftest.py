"""Shared pytest fixtures.

Telemetry tests need a real (but disposable) database to exercise the
service layer end to end. Rather than requiring a live PostgreSQL
instance for `pytest` to pass, we override the `get_db` dependency with
a temporary SQLite database for the duration of each test — the
production `DATABASE_URL` / engine in `app.db.session` is untouched.
"""

import os
import sys
import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import Base, get_db
from app.main import app

# Import models so their tables are registered on Base.metadata.
from app.models import telemetry  # noqa: F401

# The top-level `ml/` package (dataset generation, training, inference)
# lives at the repo root, one level above `backend/`, and isn't on
# sys.path when tests run with `backend/` as the rootdir. Add it so
# `tests/test_ml_pipeline.py` can `import ml....` directly.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    """A TestClient wired to a fresh, temporary SQLite database."""
    db_fd, db_path = tempfile.mkstemp(suffix=".sqlite3")
    test_engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
    )
    TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    Base.metadata.create_all(bind=test_engine)

    def override_get_db() -> Generator[Session, None, None]:
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.pop(get_db, None)
    test_engine.dispose()
    os.close(db_fd)
    os.remove(db_path)
