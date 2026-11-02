"""Shared pytest fixtures.

Telemetry tests need a real (but disposable) database to exercise the
service layer end to end. Rather than requiring a live PostgreSQL
instance for `pytest` to pass, we override the `get_db` dependency with
a temporary SQLite database for the duration of each test — the
production `DATABASE_URL` / engine in `app.db.session` is untouched.

The suite also always uses the deterministic mock LLM provider, whatever
the developer's `backend/.env` selects, so no test depends on a running
Phi-4 / OpenAI-compatible server. See the note above the `app` imports.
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

# Force the mock LLM provider for this test process. A developer's backend/.env
# may set LLM_PROVIDER=openai_compatible for the real Phi-4 server; without this,
# the root-cause tests would call that server and fail whenever it is not running.
# pydantic-settings gives environment variables precedence over .env, so this
# overrides the file's value without modifying the file, and only for this
# process. It must run before the `app` imports below: get_settings() is cached
# on first use, and the LLM provider singleton is built from it.
os.environ["LLM_PROVIDER"] = "mock"

from app.db.session import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402

# Import models so their tables are registered on Base.metadata.
from app.models import telemetry  # noqa: E402, F401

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
