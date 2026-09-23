# AegisFlow AI — Backend

FastAPI service for AegisFlow AI. Phase 4 adds RAG retrieval + LLM
root-cause analysis on top of Phase 3's ML prediction, Phase 2's
telemetry, and the Phase 1 skeleton.

## Structure

```
app/
├── api/
│   ├── health.py             # GET /health
│   ├── router.py              # Mounts all routers below
│   ├── telemetry.py            # POST/GET telemetry endpoints
│   ├── predictions.py           # POST /api/v1/predictions (Phase 3)
│   └── root_cause.py             # POST /api/v1/root-cause-analysis (Phase 4)
├── core/
│   └── config.py               # Settings/configuration (env-based)
├── db/
│   ├── session.py               # SQLAlchemy engine/session, Base, get_db dependency
│   └── init_db.py                # Dev-time table creation
├── models/
│   └── telemetry.py               # SQLAlchemy ORM model: TelemetryRecord
├── schemas/
│   ├── health.py
│   ├── telemetry.py
│   ├── prediction.py               # Phase 3
│   └── root_cause.py                # Phase 4
├── services/
│   ├── health_service.py
│   ├── telemetry_service.py
│   ├── prediction_service.py         # Phase 3
│   └── root_cause_service.py          # Phase 4 — orchestrates ML + RAG + LLM
├── ml/
│   └── predictor.py                    # Loads the trained model (Phase 3)
├── rag/
│   └── retriever.py                     # Loads/builds the RAG index (Phase 4)
├── llm/                                   # Phase 4
│   ├── base.py                             # LLMService interface
│   ├── mock_provider.py                     # Deterministic fallback (default)
│   ├── openai_compatible_provider.py                     # Local OpenAI-compatible HTTP client
│   ├── prompt_builder.py                      # Versioned prompt template
│   └── factory.py                              # Provider selection + caching
└── main.py     # FastAPI app instance, lifespan (calls init_db), router registration
```

## Install

```bash
poetry install
```

## Configure

```bash
cp ../.env.example ../.env
```

The app reads configuration via `app/core/config.py`, which loads a `.env`
file from the project root (or wherever `poetry run` is invoked from — see
root README for the recommended working directory).

## Run

```bash
poetry run uvicorn app.main:app --reload
```

- API: http://localhost:8000
- Docs: http://localhost:8000/docs
- Health check: http://localhost:8000/health

Database tables (currently just `telemetry_records`) are created
automatically on startup via `app/db/init_db.py`, called from the app's
`lifespan` hook in `main.py`. If the database is unreachable, a warning is
printed and the app still starts — `/health` doesn't depend on the
database.

## Test

```bash
poetry run pytest -v
```

Telemetry tests run against a temporary, per-test SQLite database (see
`tests/conftest.py`) via a `get_db` dependency override — they don't
require PostgreSQL to be running. `tests/test_health.py` is unaffected and
still uses a plain `TestClient(app)` with the production engine wiring
(the app's lifespan doesn't run for a non-context-manager `TestClient`, so
no database connection is attempted). ML (Phase 3), RAG, and
root-cause-analysis (Phase 4) tests use the real trained model and real
sample knowledge base, with the default mock LLM provider — no external
services required to run the full suite. `tests/conftest.py` itself did
not need any Phase 4 changes.

## Lint

```bash
poetry run ruff check .
```
