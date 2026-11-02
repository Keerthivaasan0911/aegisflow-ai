"""Database initialization helpers.

For local development, tables are created directly from SQLAlchemy
metadata. This is intentionally simple for Phase 2 — versioned migrations
via Alembic (already listed as a project dependency) will replace this
once schema changes need to be tracked across environments, which the
Phase 1 architecture doc flags as upcoming.
"""

# Import models so they are registered on Base.metadata before
# create_all() runs below. New models should be imported here as they
# are added in later phases.
from app.models import alert, prediction, root_cause, telemetry  # noqa: F401

from app.db.session import Base, engine


def init_db() -> None:
    """Create any database tables that do not yet exist.

    Safe to call on every application startup: SQLAlchemy's `create_all`
    only creates missing tables — it never modifies or drops existing
    ones. If the database is unreachable (e.g. Postgres isn't running
    locally yet), this logs a warning instead of crashing app startup,
    so `GET /health` keeps working even before the database is set up.
    """
    try:
        Base.metadata.create_all(bind=engine)
    except Exception as exc:  # noqa: BLE001 - deliberately broad for a dev-time convenience hook
        print(f"[aegisflow] warning: could not initialize database tables: {exc}")
