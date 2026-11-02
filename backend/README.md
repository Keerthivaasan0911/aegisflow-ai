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

Database tables (`telemetry_records`, `telemetry_predictions` since Phase
6.2, `telemetry_root_cause_analyses` since Phase 6.3, and `pipeline_alerts`
since Phase 6.5) are created
automatically on startup via `app/db/init_db.py`, called from the app's
`lifespan` hook in `main.py`. If the database is unreachable, a warning is
printed and the app still starts. `/health` keeps answering with HTTP 200 and
reports the database separately, as `"database": "ok"` or `"unreachable"`.

## Automatic prediction

Since Phase 6.2, `POST /api/v1/telemetry` runs the existing failure-prediction
model on each new observation, stores the result in `telemetry_predictions`,
and returns it as `prediction`. The telemetry GET endpoints include it too.
Prediction is best-effort: if the model is unavailable, the observation is
still stored and returned with `"prediction": null`, and the failure is
logged. See "Automatic prediction (Phase 6.2)" in the root README.

## Automatic root-cause analysis

Since Phase 6.3, when an observation's stored prediction is HIGH risk, the
existing root-cause pipeline (RAG, then the configured LLM) runs on it after
the telemetry and prediction are committed, and the result is stored in
`telemetry_root_cause_analyses`. Retrieve the newest one with
`GET /api/v1/telemetry/{pipeline_id}/root-cause-analysis/latest` (`null` when
there is none). It is best-effort: failures are logged and never affect
ingestion. The simulator's default HTTP timeout (60 s) already covers the
analysis time, and it never resends a record after a read timeout. See
"Automatic root-cause analysis (Phase 6.3)" in the root README.

## Alerts

Since Phase 6.5, ingestion also maintains `pipeline_alerts`: a stored HIGH
prediction opens the pipeline's alert or updates its active one, and
`ALERT_AUTO_RESOLVE_AFTER` (default 4) consecutive non-HIGH predictions
resolve it. This runs after the telemetry and prediction commit and before
root-cause analysis, and never affects ingestion if it fails. Endpoints live
under `/api/v1/alerts`; see "Alerts (Phase 6.5)" in the root README.

## Telemetry simulator

A development and demo telemetry producer that runs as its own process and
sends simulated pipeline telemetry to `POST /api/v1/telemetry`. It never
touches the database directly and never scores telemetry. With the backend
running, from this directory:

```bash
poetry run python -m app.simulation --count 20
```

Omit `--count` to run until Ctrl+C; `--help` lists every option. The simulator
is never started by the API or by the test suite. See "Telemetry simulator
(Phase 6.1)" in the root README for how it behaves.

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

`tests/test_telemetry_simulator.py` needs neither a running backend nor
PostgreSQL: it uses mocked HTTP and the same SQLite-backed `client` fixture.
`tests/test_automatic_prediction.py` uses the same fixture and the real
trained model; it needs neither PostgreSQL nor a running backend.
`tests/test_automatic_root_cause.py` adds the real knowledge base and the mock
LLM provider; it needs no Phi-4 server either.
`tests/test_alerts.py` covers the alert lifecycle, the API, and a seeded
simulator run; it needs nothing beyond the same fixture.

### Database failures during ingestion

`tests/test_database_faults.py` makes chosen SQL statements fail, as a dropped
connection would, and checks what each commit boundary guarantees:

- a failure before telemetry and prediction commit stores nothing (they are
  one transaction: both or neither);
- if the database fails after that commit, the committed rows stay; the request
  may still return HTTP 500 (the response is read back from the database), and
  a client that retries it stores the observation again — a known limitation
  without idempotency keys;
- a failure in the alert or root-cause stage never fails the ingestion and never
  corrupts committed telemetry, predictions or alerts.

`tests/test_llm_timeout.py` runs the real Phi-4 provider against a local stub
server that answers too late, so the provider's timeout fires: ingestion still
succeeds, nothing partial is stored, and no database connection is held while
the model is waited on.

### Opt-in PostgreSQL integration tests

The default suite uses SQLite. `tests/test_postgres_integration.py` also checks
what only PostgreSQL shows: row locking and the one-active-alert index under ten
concurrent ingestions, enforced `ON DELETE CASCADE` / `SET NULL`, and
timezone-aware timestamps. Those tests are **skipped** unless
`AEGISFLOW_TEST_POSTGRES_URL` is set; run pytest with `-rs` to see them listed
as skipped. A skipped test has not passed.

Point them at a separate, disposable database, never your development one:

```powershell
# Once: create an empty test database in the Compose PostgreSQL (from the project root)
docker compose -f infrastructure/docker-compose.yml exec db psql -U aegisflow -c "CREATE DATABASE aegisflow_test;"

# Run the tests against it
cd backend
$env:AEGISFLOW_TEST_POSTGRES_URL = "postgresql+psycopg2://aegisflow:aegisflow@localhost:5432/aegisflow_test"
poetry run python -m pytest tests/test_postgres_integration.py -v -rs
Remove-Item Env:AEGISFLOW_TEST_POSTGRES_URL
```

Safety rules, checked before any connection is made:

- the URL must be PostgreSQL, and its database name must contain `test`;
- it must not be the database the application uses (`DATABASE_URL`), whatever
  credentials it gives;
- otherwise every PostgreSQL test fails with "Refusing to run" (it is neither
  skipped nor run).

The tests create the project's tables if they are missing (as the app's startup
does) and never drop anything. Each test works under its own pipeline ID
(`pgtest-…`) and deletes only its own rows afterwards.

## Lint

```bash
poetry run ruff check .
```
