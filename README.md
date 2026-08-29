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
Qwen 3 LLM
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
| LLM            | Qwen 3 (self-hosted, e.g. vLLM)                                      |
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

## Development rules for this project

- Clean architecture: business logic lives in `services/`, not in route handlers.
- All configuration comes from environment variables — never hard-code secrets.
- Type hints are required throughout the Python codebase.
- Pydantic models validate all request/response data.
- Async FastAPI patterns are used where appropriate.
- Each phase only implements what has been explicitly agreed. No speculative
  or placeholder business logic is added ahead of schedule.

## Roadmap

- **Phase 1 (this repo state):** Project foundation, FastAPI skeleton, health
  check, Docker Compose for PostgreSQL, base documentation.
- **Phase 2:** Database models, Alembic migrations, authentication (JWT +
  RBAC), core CRUD APIs for pipelines/telemetry.
- **Phase 3:** Data ingestion + preprocessing + feature engineering.
- **Phase 4:** ML failure-prediction models.
- **Phase 5:** RAG knowledge retrieval pipeline.
- **Phase 6:** Qwen 3 LLM integration for root-cause analysis and
  recommendations.
- **Phase 7:** Frontend dashboard.

## License

See [`LICENSE`](LICENSE).
