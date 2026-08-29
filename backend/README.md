# AegisFlow AI — Backend

FastAPI service for AegisFlow AI. Phase 1 contains only the application
skeleton, configuration, and a health-check endpoint.

## Structure

```
app/
├── api/        # Route handlers — HTTP layer only, no business logic
├── core/       # Settings/configuration
├── db/         # SQLAlchemy engine/session setup (not yet used by any route)
├── models/     # SQLAlchemy ORM models (empty — Phase 2)
├── schemas/    # Pydantic request/response schemas
├── services/   # Business logic, called from route handlers
├── ml/         # Reserved for ML integration (Phase 4)
├── rag/        # Reserved for RAG integration (Phase 5)
└── main.py     # FastAPI app instance and router registration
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

## Test

```bash
poetry run pytest -v
```

## Lint

```bash
poetry run ruff check .
```
