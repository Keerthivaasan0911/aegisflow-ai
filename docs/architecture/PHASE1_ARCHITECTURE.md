# Phase 1 Architecture — Foundation

## Purpose

Phase 1 establishes the repository structure, engineering conventions, and
a minimal, runnable backend service. It intentionally implements **no**
domain logic — no ML, no RAG, no LLM integration, no authentication, no
frontend. Its sole job is to give every future phase a stable place to
plug into.

## What exists today

```
Client
  │
  ▼
FastAPI app (app/main.py)
  │
  ▼
API router (app/api/router.py)
  │
  ▼
GET /health  →  app/api/health.py  →  app/services/health_service.py
```

- **`app/main.py`** creates the FastAPI app, configures CORS from settings,
  and mounts the API router. This is the only file that assembles the
  application.
- **`app/api/`** contains route handlers only. Handlers call into
  `services/` for any logic; they never contain business rules themselves.
- **`app/core/config.py`** centralizes configuration via
  `pydantic-settings`, reading from environment variables / `.env`. No
  secrets are hard-coded anywhere in the codebase.
- **`app/db/session.py`** wires up a SQLAlchemy engine/session against
  PostgreSQL and exposes a `get_db()` FastAPI dependency. It is not yet
  consumed by any endpoint — no models exist yet — but the plumbing is in
  place so Phase 2 doesn't need to touch app wiring.
- **`app/models/`, `app/schemas/`, `app/services/`** are the
  clean-architecture layers: ORM models, request/response contracts, and
  business logic, respectively. Only `schemas/health.py` and
  `services/health_service.py` are populated so far.
- **`app/ml/`, `app/rag/`** are empty packages with docstrings explaining
  their future purpose. They exist purely so that later phases add code
  to a stable import path (`app.ml`, `app.rag`) rather than restructuring
  the app.

## How this maps to the target architecture

| Target architecture stage                  | Phase 1 status                                                        | Future home |
|----------------------------------------------|------------------------------------------------------------------------|-------------|
| Data Pipeline Telemetry                       | Not implemented                                                        | New ingestion endpoints under `app/api/`, backed by `app/services/` |
| Data Collection / Ingestion                   | Not implemented                                                        | `app/services/`, possibly a dedicated worker |
| Preprocessing + Feature Engineering           | Not implemented                                                        | `ml/training/`, `ml/inference/` |
| ML Failure Prediction                         | Not implemented                                                        | `ml/` (training), `app/ml/` (serving) |
| Failure Probability / Risk Score              | Not implemented                                                        | `app/schemas/`, `app/services/` |
| RAG Knowledge Retrieval                       | Not implemented                                                        | `rag/` (pipeline), `app/rag/` (serving) |
| LLM Integration                                    | Not implemented                                                        | `app/services/` (LLM client), likely a vLLM deployment under `infrastructure/` |
| Root-Cause Analysis / Recommended Action      | Not implemented                                                        | `app/services/`, `app/schemas/` |
| Dashboard / REST API                          | REST API skeleton exists (`GET /health`); dashboard not started | `app/api/` (API), `frontend/` (dashboard) |

## Database

PostgreSQL is provisioned via Docker Compose (`infrastructure/docker-compose.yml`)
but currently has no schema. Alembic will be introduced in Phase 2 alongside
the first ORM models (users, roles — for auth — and pipeline/telemetry
entities).

## Non-goals for Phase 1

Per the project's engineering rules, this phase explicitly avoids:

- Any ML, RAG, or LLM code, even as stubs that "look" functional.
- Authentication/authorization implementation (though its future home,
  `app/api/`, `app/models/`, `app/services/`, is already structured to
  receive it).
- Frontend code.
- Alembic migrations (no models exist yet to migrate).

## Assumptions made in Phase 1

- Python 3.11 is the target interpreter version.
- PostgreSQL 16 is used in Docker Compose as a reasonable current default.
- The backend is developed and run from the `backend/` directory using
  Poetry, consistent with the requested stack.
- CORS is pre-configured for a local Vite dev server (`http://localhost:5173`)
  in anticipation of Phase 7, even though no frontend exists yet.
