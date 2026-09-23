# AegisFlow AI — Phase 4 (RAG + Phi-4) Integration Notes

## Phase 3 baseline commit

`c8e5c46` — "feat: implement ML failure prediction"

This ZIP is a **delta only** against that commit. It does not contain
any reconstructed copy of Phase 1–3. It was verified by applying these
exact files to a clean reconstruction of `c8e5c46` and re-running
everything from scratch (see "Verification" below).

## Complete file list (43 files)

### Newly created (35)

```
backend/app/api/root_cause.py
backend/app/llm/__init__.py
backend/app/llm/base.py
backend/app/llm/factory.py
backend/app/llm/mock_provider.py
backend/app/llm/prompt_builder.py
backend/app/llm/openai_compatible_provider.py
backend/app/rag/retriever.py
backend/app/schemas/root_cause.py
backend/app/services/root_cause_service.py
backend/tests/test_llm.py
backend/tests/test_rag_pipeline.py
backend/tests/test_root_cause.py
docs/architecture/PHASE4_RAG_PHI4_ARCHITECTURE.md
rag/__init__.py
rag/documents/airflow_task_failures.md
rag/documents/cpu_resource_pressure.md
rag/documents/database_connection_failures.md
rag/documents/kafka_consumer_lag.md
rag/documents/memory_resource_pressure.md
rag/documents/processing_time_delays.md
rag/documents/spark_job_failures.md
rag/documents/task_retries_and_failures.md
rag/embeddings/__init__.py
rag/embeddings/base.py
rag/embeddings/sentence_transformer_embedder.py
rag/embeddings/tfidf_embedder.py
rag/ingestion/__init__.py
rag/ingestion/build_index.py
rag/ingestion/chunker.py
rag/ingestion/loader.py
rag/retrieval/__init__.py
rag/retrieval/retriever.py
rag/retrieval/vector_index.py
rag/index/.gitkeep
```

### Modified — Phase 4's own files (2)

```
backend/pyproject.toml     — moved httpx to main dependencies
backend/app/core/config.py — added 7 Phase 4 settings
```

### Modified — pre-existing Phase 1–3 files, touched only because Phase 4 needed them (6)

```
backend/app/api/router.py   — registered root_cause_router only; health/telemetry/predictions wiring untouched
backend/app/rag/__init__.py — Phase 1 placeholder docstring replaced with real Phase 4 description
.gitignore                   — bug fix: rag/documents/*.md was being silently git-ignored; now tracked
README.md (repo root)         — added "Root-cause analysis (Phase 4)" section + roadmap entry
backend/README.md              — structure diagram updated (was last touched in Phase 2, Phase 3 never updated it)
rag/README.md                   — Phase 1 placeholder rewritten to document the implemented workspace
```

**Note on the file count:** an earlier summary in this conversation
mislabeled the new-files count as "34" — the itemized list was always
correct at 35 entries (including `rag/index/.gitkeep`); 35 + 2 + 6 = 43
total files in this ZIP, not 42. The itemized lists you reviewed and
confirmed are exactly what's included.

## Explicitly NOT modified (verified empirically, not included)

`backend/tests/conftest.py` — the sys.path fix needed for the top-level
`rag/` package (a sibling of `backend/`) lives entirely inside
`backend/app/rag/retriever.py` and
`backend/app/services/root_cause_service.py`. The full 87-test suite,
including all Phase 4 tests, passes with the **original, unmodified**
Phase 3 `conftest.py`. This was verified directly (see Verification
below), not assumed.

## Dependencies added/changed

Only `httpx` — moved from `[tool.poetry.group.dev.dependencies]` to
`[tool.poetry.dependencies]` (main), same version (`^0.27.2`). Required
because `OpenAICompatibleProvider` needs an HTTP client at runtime (not just in
tests, where it was already present transitively via `TestClient`). No
other new dependencies — the default embedder reuses scikit-learn
(already present from Phase 3).

**`poetry.lock`:** not included. No Poetry installation was available in
this sandbox (verification used `pip` directly), so no lock file was
ever generated here. Run `poetry lock` (or `poetry install`, which
updates it) in your own environment after merging `pyproject.toml`.

## Environment variables

Add to your `.env` (all optional — sensible local defaults apply):

```
RAG_DOCUMENTS_PATH=
RAG_INDEX_PATH=
EMBEDDING_MODEL=tfidf
LLM_PROVIDER=mock
openai_compatible_base_url=http://localhost:8001/v1
openai_compatible_model=inferenceport-ai/Phi-4-mini-instruct-Q4_K_M-GGUF:Q4_K_M
LLM_TIMEOUT=30.0
```

## Setup commands

```powershell
cd E:\aegisflow-ai\backend
poetry install
poetry run python -m pytest
poetry run uvicorn app.main:app --reload
```

No RAG build step, no model retraining, and no database migration are
required — your existing Phase 3 model artifact and Phase 2 telemetry
setup are reused as-is.

## RAG build/runtime commands

**Build:** none required. `backend/app/rag/retriever.py` builds the
index in-memory automatically on first use, from the 8 documents in
`rag/documents/`. This is a deliberate design choice — the knowledge
base is small enough (well under a second to embed/index) that this is
simpler than requiring a separate build step.

**Optional pre-build/persist** (only useful for a much larger knowledge
base than the one included):

```bash
poetry run python -m rag.ingestion.build_index
```

## Mock LLM setup

Already the default (`LLM_PROVIDER=mock`) — no setup needed.
`backend/app/llm/mock_provider.py` is deterministic and rule-based, and
requires no network access. This is a development/testing fallback
only; Phi-4 is the intended local reasoning engine for the current implementation.

## Phi-4 setup

1. Run a local OpenAI-compatible inference server (e.g. vLLM) serving a
   Phi-4 model.
2. In `.env`:
   ```
   LLM_PROVIDER=openai_compatible
   openai_compatible_base_url=http://<host>:<port>/v1
   openai_compatible_model=<model name your server expects>
   ```
3. Restart the backend. No code changes needed.

If the server is unreachable, `POST /api/v1/root-cause-analysis` returns
HTTP 503 with a clear message — the app never silently falls back to the
mock and never crashes.

## API verification commands

```bash
curl http://localhost:8000/health
curl http://localhost:8000/docs

curl -X POST http://localhost:8000/api/v1/root-cause-analysis \
  -H "Content-Type: application/json" \
  -d '{"cpu_usage":92,"memory_usage":88,"kafka_lag":7500,"retry_count":8,"processing_time":420}'

curl -X POST http://localhost:8000/api/v1/predictions \
  -H "Content-Type: application/json" \
  -d '{"cpu_usage":92,"memory_usage":88,"kafka_lag":7500,"retry_count":8,"processing_time":420}'
```

## Complete test command and expected result

```bash
cd backend
poetry run python -m pytest
```

**Expected: 87 passed** (41 Phase 1–3, unmodified + 46 Phase 4). This
was reproduced from a from-scratch reconstruction of `c8e5c46` with
*only* these 43 files applied.

## Sample response structure

```json
{
  "prediction": {"failure_prediction": true, "failure_probability": 0.8434, "risk_level": "HIGH"},
  "root_cause": "Likely driven by Kafka consumer lag, with contributing elevated task retries/failures, processing time degradation.",
  "explanation": "...",
  "evidence": ["Observed cpu usage = 92.0", "...", "ML model: failure_prediction=True, failure_probability=0.8434, risk_level=HIGH"],
  "recommended_actions": ["Compare message production rate vs. consumption rate for the affected topic.", "..."],
  "retrieved_sources": [{"source": "kafka_consumer_lag.md", "score": 0.24}],
  "prompt_version": "root_cause_v1",
  "llm_provider": "mock"
}
```

## What was verified locally vs. requires an external LLM server

**Verified locally, with evidence (see PHASE4_RAG_PHI4_ARCHITECTURE.md
for detail):** RAG loading/chunking/embedding/retrieval against the real
knowledge base; the mock LLM end-to-end via live HTTP; the full
prediction→RAG→prompt→LLM pipeline; `OpenAICompatibleProvider` construction and
error handling (unreachable server, malformed JSON, missing keys) — all
without a real LLM server.

**Verified with the local Phi-4 server:** the OpenAI-compatible
`llama.cpp` server was started locally and the real
`POST /api/v1/root-cause-analysis` endpoint returned HTTP 200 with
`llm_provider="openai_compatible"`. Phi-4 generated the root-cause
analysis, explanation, evidence, and recommended actions successfully.

## Known limitations

- Default TF-IDF embeddings are weaker than real semantic embeddings
  (sentence-transformers backend exists but is opt-in, requiring model
  downloads).
- 8 hand-written example documents, not a comprehensive knowledge corpus.
- Mock LLM is rule-based/templated — validates the contract, not
  reasoning quality.
- No caching, rate-limiting, or persistence of past analyses.
- `poetry.lock` not included (see Dependencies above).

## Optional components

- `SentenceTransformerEmbeddingProvider` (real embeddings, needs model
  download) — opt-in via `EMBEDDING_MODEL`.
- `rag/ingestion/build_index.py` (persisted index) — opt-in via
  `RAG_INDEX_PATH`; not needed for the included knowledge base.
- Real Phi-4 (`LLM_PROVIDER=openai_compatible`) — opt-in; mock is the default.

## What is NOT included in this ZIP, and why

- Any unchanged Phase 1–3 file (telemetry, health, the Phase 3 ML
  model/predictor/schemas/service/API, Phase 1–3 tests, `main.py`,
  `docs/architecture/PHASE3_ML_ARCHITECTURE.md`, `ml/` training/dataset
  files, `LICENSE`, `frontend/`, `infrastructure/`, `scripts/`) — your
  existing repository already has these from `c8e5c46`; re-including
  them would risk silently overwriting anything you've changed since.
- `backend/tests/conftest.py` — genuinely unmodified; see above.
- `poetry.lock` — never generated in this sandbox (no Poetry installed);
  regenerate via `poetry install`.
- Phi-4 model weights — not included in the project repository; the local
llama.cpp server provides the model at runtime.
- `.git/`, `.venv/`, `__pycache__/`, `.pytest_cache/`, IDE files, `.env`
  — build/editor/environment artifacts, not source.

## Verification method (for transparency)

1. Reconstructed a clean copy of `c8e5c46` (Phase 1+2 base + the
   previously-delivered Phase 3 patch applied on top).
2. Copied *only* the 43 files in this ZIP onto that clean copy.
3. Diffed the result against the full Phase-4-complete sandbox state —
   identical except for 3 harmless stale `.gitkeep` placeholders
   superseded by real files.
4. Ran `pytest` from that clean, patched copy: **87 passed**.
5. Started the app via `TestClient` with only `backend/` on the Python
   path (matching real `poetry run uvicorn` usage) and confirmed
   `GET /health` → 200, `GET /docs` → 200,
   `POST /api/v1/root-cause-analysis` → 200,
   `POST /api/v1/predictions` → 200 (Phase 3 endpoint unaffected).
