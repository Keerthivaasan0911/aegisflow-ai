# AegisFlow AI

**AegisFlow AI: An Intelligent Data Pipeline Failure Prediction and Prevention System**

AegisFlow AI predicts potential failures in modern data pipelines, identifies
abnormal behavior, estimates failure risk, explains the likely root cause,
and recommends preventive actions.

> **Project status: Phase 1 — Foundation.**
> This repository currently contains only the project skeleton and a working
> backend health-check endpoint. ML, RAG, LLM, alerting, and frontend
> functionality are intentionally **not yet implemented** and will be added
> in later phases.

## Target architecture

```
Data Pipeline Telemetry
        │
        ▼
Data Collection / Ingestion
        │
        ▼
Preprocessing + Feature Engineering
        │
        ▼
ML Failure Prediction
        │
        ▼
Failure Probability / Risk Score
        │
        ▼
RAG Knowledge Retrieval
        │
        ▼
Phi-4 LLM
        │
        ▼
Root-Cause Analysis
        │
        ▼
Recommended Preventive Action
        │
        ▼
Dashboard / REST API
```

See [`docs/architecture/PHASE1_ARCHITECTURE.md`](docs/architecture/PHASE1_ARCHITECTURE.md)
for details on how this foundation maps to the full architecture.

## Technology stack (planned, full project)

| Layer          | Technology                                                        |
|----------------|--------------------------------------------------------------------|
| Backend        | Python, FastAPI, Poetry, Pydantic, SQLAlchemy, Alembic             |
| Database       | PostgreSQL                                                          |
| Auth           | JWT access/refresh tokens, Role-Based Access Control                |
| Frontend       | React, TypeScript, Vite                                             |
| ML             | pandas, NumPy, scikit-learn, XGBoost/LightGBM, PyTorch (sequences)  |
| RAG            | Embedding model, vector database, document ingestion pipeline       |
| LLM            |Phi-4 (self-hosted via llama.cpp)                         |
| Infrastructure | Docker, Docker Compose                                              |

Only the **Backend** and **Database/Infrastructure** rows are active in this
phase. Everything else is represented only as empty, documented directories.

## Repository structure

```
aegisflow-ai/
│
├── backend/            # FastAPI service (active in Phase 1)
│   ├── app/
│   │   ├── api/        # Route handlers (HTTP layer only)
│   │   ├── core/       # Settings, config, cross-cutting concerns
│   │   ├── db/         # SQLAlchemy engine/session setup
│   │   ├── models/     # SQLAlchemy ORM models
│   │   ├── schemas/    # Pydantic request/response schemas
│   │   ├── services/   # Business logic
│   │   ├── ml/         # Reserved for future ML integration
│   │   ├── rag/        # Reserved for future RAG integration
│   │   └── main.py     # FastAPI application entry point
│   ├── tests/
│   ├── pyproject.toml
│   └── README.md
│
├── frontend/           # React + TypeScript + Vite app (not yet scaffolded)
│   └── README.md
│
├── ml/                  # Model training/inference workspace (empty, Phase 2+)
│   ├── datasets/
│   ├── notebooks/
│   ├── training/
│   ├── inference/
│   └── README.md
│
├── rag/                 # RAG pipeline workspace (empty, Phase 2+)
│   ├── documents/
│   ├── ingestion/
│   ├── retrieval/
│   └── README.md
│
├── infrastructure/
│   ├── docker/
│   └── docker-compose.yml
│
├── docs/
│   ├── architecture/
│   └── PHASE1_ARCHITECTURE.md
│
├── scripts/
│
├── .env.example
├── .gitignore
├── README.md
└── LICENSE
```

## Getting started (Phase 1)

### Prerequisites

- Python 3.11+
- [Poetry](https://python-poetry.org/docs/#installation)
- Docker + Docker Compose (for PostgreSQL)

### 1. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env` if you need to change the default database credentials.

### 2. Start PostgreSQL

```bash
cd infrastructure
docker compose up -d db
```

### 3. Install backend dependencies

```bash
cd backend
poetry install
```

### 4. Run the backend

```bash
cd backend
poetry run uvicorn app.main:app --reload
```

The API will be available at `http://localhost:8000`.
Interactive docs: `http://localhost:8000/docs`.

### 5. Verify the health endpoint

```bash
curl http://localhost:8000/health
```

Expected response:

```json
{
  "status": "healthy",
  "service": "aegisflow-backend"
}
```

### 6. Run tests

```bash
cd backend
poetry run pytest
```

## Telemetry (Phase 2)

A **telemetry record** is a single point-in-time observation of a data
pipeline's health, submitted by whatever is monitoring the pipeline
(agent, scheduler hook, or manual test client for now — an actual Kafka
consumer/collector is a later phase). These records are the raw signal
that future phases (feature engineering, ML failure prediction, RAG-based
root-cause analysis) will build on.

### Telemetry fields

| Field                      | Type     | Constraints                              |
|-----------------------------|----------|-------------------------------------------|
| `pipeline_id`                | string   | non-empty                                  |
| `timestamp`                  | datetime | ISO 8601                                   |
| `cpu_utilization`             | float    | 0–100                                      |
| `memory_utilization`          | float    | 0–100                                      |
| `kafka_lag`                   | integer  | ≥ 0                                        |
| `retry_count`                 | integer  | ≥ 0                                        |
| `processing_time_seconds`     | float    | ≥ 0                                        |
| `task_failures`               | integer  | ≥ 0                                        |
| `pipeline_status`             | string   | one of `running`, `warning`, `failed`, `completed` |

### Telemetry API

All telemetry endpoints are versioned under `/api/v1` (the existing
`GET /health` endpoint remains unversioned at the root).

| Method | Path                                  | Purpose                                              |
|--------|----------------------------------------|-------------------------------------------------------|
| POST   | `/api/v1/telemetry`                    | Ingest and store one telemetry observation             |
| GET    | `/api/v1/telemetry/{pipeline_id}`      | Telemetry history for a pipeline (`limit`, `offset`)    |
| GET    | `/api/v1/telemetry/{pipeline_id}/recent` | Most recent observations for a pipeline (`limit`)     |

`GET` endpoints return an empty list (HTTP 200) rather than 404 when a
pipeline has no telemetry — this phase has no separate pipeline registry,
so "unknown pipeline" and "no telemetry yet" aren't distinguished.

#### Example payload

```json
{
  "pipeline_id": "orders_pipeline",
  "timestamp": "2026-08-30T10:00:00Z",
  "cpu_utilization": 85.5,
  "memory_utilization": 78.2,
  "kafka_lag": 1200,
  "retry_count": 2,
  "processing_time_seconds": 320.5,
  "task_failures": 0,
  "pipeline_status": "warning"
}
```

```bash
curl -X POST http://localhost:8000/api/v1/telemetry \
  -H "Content-Type: application/json" \
  -d '{
    "pipeline_id": "orders_pipeline",
    "timestamp": "2026-08-30T10:00:00Z",
    "cpu_utilization": 85.5,
    "memory_utilization": 78.2,
    "kafka_lag": 1200,
    "retry_count": 2,
    "processing_time_seconds": 320.5,
    "task_failures": 0,
    "pipeline_status": "warning"
  }'

curl http://localhost:8000/api/v1/telemetry/orders_pipeline
curl http://localhost:8000/api/v1/telemetry/orders_pipeline/recent?limit=5
```

## Failure prediction (Phase 3)

`POST /api/v1/predictions` runs the trained ML model
(`RandomForestClassifier`, see [`ml/README.md`](ml/README.md)) against
one telemetry observation and returns a failure prediction, probability,
and risk level. **The model must be trained first** — see "Train the ML
model" below — or this endpoint returns HTTP 503 (the app does not
crash, and does not auto-train).

⚠️ The model is trained on a **synthetic development dataset**
(`ml/datasets/pipeline_telemetry.csv`, ~2000 rows, fixed seed = 42), not
real production telemetry, and normal/failure cases deliberately overlap
rather than being artificially perfectly separable. See
[`ml/README.md`](ml/README.md) for details and limitations.

### Request fields

| Field              | Validation |
|-----------------------|--------------|
| `cpu_usage`             | 0–100        |
| `memory_usage`          | 0–100        |
| `kafka_lag`              | >= 0         |
| `retry_count`            | >= 0         |
| `processing_time`        | >= 0         |

Invalid values return HTTP 422.

### Example request / response

```json
{
  "cpu_usage": 95,
  "memory_usage": 91,
  "kafka_lag": 4200,
  "retry_count": 4,
  "processing_time": 800
}
```

```json
{
  "failure_prediction": true,
  "failure_probability": 0.74,
  "risk_level": "HIGH"
}
```

The probability is whatever the trained model actually produces for that
input — it will vary slightly by training run/library version, not a
fixed/hard-coded number. Risk levels (`LOW` / `MEDIUM` / `HIGH`) come
from fixed, documented probability thresholds — see `ml/README.md` for
the exact bands.

```bash
curl -X POST http://localhost:8000/api/v1/predictions \
  -H "Content-Type: application/json" \
  -d '{
    "cpu_usage": 95,
    "memory_usage": 91,
    "kafka_lag": 4200,
    "retry_count": 4,
    "processing_time": 800
  }'
```

### Train the ML model

```bash
cd backend
poetry run python -m ml.training.generate_dataset
poetry run python -m ml.training.train_model
```

This writes `ml/datasets/pipeline_telemetry.csv` and
`ml/models/pipeline_failure_model.joblib` + `ml/models/model_metadata.json`
(generated artifacts — regenerate locally if missing).

## Root-cause analysis (Phase 4)

`POST /api/v1/root-cause-analysis` takes the same telemetry as
`/api/v1/predictions`, reuses that same ML prediction internally
(never recomputed by an LLM), retrieves relevant troubleshooting
knowledge from a small local knowledge base (`rag/documents/`), and
returns a structured root cause, explanation, evidence, and recommended
actions.

By default this runs entirely locally with **no LLM server required** —
`LLM_PROVIDER=mock` (the default) uses a deterministic, rule-based
fallback. To use real fallback. To use real Phi-4, run the local OpenAI-compatible llama.cpp server and set `LLM_PROVIDER=openai_compatible` plus `openai_compatible_base_url`/`openai_compatible_model` in
your `.env`.

```bash
curl -X POST http://localhost:8000/api/v1/root-cause-analysis \
  -H "Content-Type: application/json" \
  -d '{
    "cpu_usage": 92,
    "memory_usage": 88,
    "kafka_lag": 7500,
    "retry_count": 8,
    "processing_time": 420
  }'
```

See [`docs/architecture/PHASE4_RAG_PHI4_ARCHITECTURE.md`](docs/architecture/PHASE4_RAG_PHI4_ARCHITECTURE.md)
and [`rag/README.md`](rag/README.md) for the full design, configuration
options, and limitations.

## Development rules for this project

- Clean architecture: business logic lives in `services/`, not in route handlers.
- All configuration comes from environment variables — never hard-code secrets.
- Type hints are required throughout the Python codebase.
- Pydantic models validate all request/response data.
- Async FastAPI patterns are used where appropriate.
- Each phase only implements what has been explicitly agreed. No speculative
  or placeholder business logic is added ahead of schedule.

## Roadmap

- **Phase 1:** Project foundation, FastAPI skeleton, health check, Docker
  Compose for PostgreSQL, base documentation.
- **Phase 2:** Telemetry data model, telemetry ingestion
  and retrieval API (`/api/v1/telemetry`), dev-time table creation. Alembic
  migrations and authentication (JWT + RBAC) are not yet implemented.
- **Phase 3:** ML failure-prediction baseline
  (`RandomForestClassifier`) trained on a documented synthetic dataset,
  served via `POST /api/v1/predictions`. See
  [`ml/README.md`](ml/README.md) and
  [`docs/architecture/PHASE3_ML_ARCHITECTURE.md`](docs/architecture/PHASE3_ML_ARCHITECTURE.md).
- **Phase 4 (this repo state):** RAG knowledge retrieval + Phi-4 (or a
  local mock, by default) root-cause analysis, served via
  `POST /api/v1/root-cause-analysis`. See
  [`rag/README.md`](rag/README.md) and
  [`docs/architecture/PHASE4_RAG_PHI4_ARCHITECTURE.md`](docs/architecture/PHASE4_RAG_PHI4_ARCHITECTURE.md).
- **Phase 5:** Frontend dashboard.

## License

See [`LICENSE`](LICENSE).
