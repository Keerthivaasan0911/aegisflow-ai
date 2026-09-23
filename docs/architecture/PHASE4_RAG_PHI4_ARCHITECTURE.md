# Phase 4 Architecture — RAG + Phi-4 Root-Cause Analysis

## Objective

Phase 4 adds a root-cause-analysis layer on top of Phase 3's ML failure
prediction. Given one telemetry observation, it:

1. Reuses the existing ML prediction service to get an authoritative
   failure probability and risk level (never recomputed by the LLM).
2. Retrieves relevant troubleshooting knowledge from a small local RAG
   knowledge base.
3. Asks an LLM (Phi-4 via an OpenAI-compatible server, or a deterministic mock for testing/fallback) to
   reason over telemetry + prediction + retrieved knowledge and produce
   a structured root cause, explanation, evidence, and recommended
   actions.

Frontend/dashboard, authentication, and Kubernetes/cloud infrastructure
remain explicitly out of scope.

## Full pipeline

```
Pipeline Telemetry
        │
        ▼
Telemetry Collection / Storage        (Phase 2 — unchanged)
        │
        ▼
Preprocessing + Feature Engineering
        │
        ▼
ML Failure Prediction                  (Phase 3 — unchanged, reused)
        │
        ▼
Failure Probability + Risk Level
        │
        ├──────────────────────────────┐
        │                               │
        ▼                               ▼
RAG Knowledge Retrieval          (telemetry + prediction become
  (rag/, app/rag/)                 structured LLM context)
        │                               │
        └───────────────┬───────────────┘
                         ▼
                  Prompt Builder (versioned)
                         │
                         ▼
                  LLMService (Phi-4 / Mock)
                         │
                         ▼
              Root-Cause Analysis (structured)
                         │
                         ▼
        POST /api/v1/root-cause-analysis
```

## RAG pipeline

```
rag/documents/*.md  →  loader  →  chunker  →  embedder  →  VectorIndex  →  Retriever.retrieve()
```

- **`rag/ingestion/loader.py`** — reads `.md`/`.txt` files from
  `rag/documents/` into `Document` objects. Returns an empty list
  (doesn't raise) if the directory is missing/empty.
- **`rag/ingestion/chunker.py`** — paragraph-aware chunking with a
  character cap and overlap, so a chunk doesn't split mid-thought where
  avoidable.
- **`rag/embeddings/`** — `EmbeddingProvider` interface with two
  implementations:
  - `TfidfEmbeddingProvider` (default) — scikit-learn TF-IDF + L2
    normalization. Fully local, no model download, deterministic.
    Chosen as the default specifically because it requires no network
    access, unlike a pretrained sentence-transformers model.
  - `SentenceTransformerEmbeddingProvider` (optional) — a real
    sentence-transformers embedder, lazily imported so it's not a hard
    dependency. Selected via `EMBEDDING_MODEL=sentence-transformers:<model-name>`.
- **`rag/retrieval/vector_index.py`** — `VectorIndex`: a plain NumPy
  matrix + cosine similarity (dot product, since both embedders
  L2-normalize). FAISS was considered per the brief but wasn't used: for
  a knowledge base of a few dozen chunks, NumPy is simpler with zero
  extra binary dependencies. `VectorIndex` exposes `add`/`search`/`save`/`load`
  so a FAISS-backed implementation could be swapped in later without
  touching `Retriever`.
- **`rag/retrieval/retriever.py`** — `Retriever`: composes the above into
  `build(documents_path)` / `retrieve(query, top_k)`.
- **`rag/ingestion/build_index.py`** — an *optional* CLI script to
  pre-build and persist an index to disk. Not required for normal
  operation: the backend builds the index in-memory at startup because
  the bundled knowledge base is small enough that this is cheap (unlike
  ML training, which is a genuinely separate, slower step).

### Sample knowledge base

`rag/documents/` ships 8 short Markdown files covering: Kafka consumer
lag, CPU resource pressure, memory resource pressure, task retries and
failures, processing time delays, Spark job failures, Airflow task
failures, and database connection failures. These are original,
hand-written reference material — not downloaded from anywhere — safe to
commit and demonstrate the system with.

## Qwen 3 / LLM integration

```
root_cause_service  →  LLMService interface  →  OpenAICompatibleProvider  →  local OpenAI-compatible server (e.g. vLLM)
                                              └→  MockLLMService  →  (no network)
```

- **`backend/app/llm/base.py`** — `LLMService` ABC with one method,
  `generate_analysis(prompt, context) -> dict`. `LLMUnavailableError` /
  `LLMResponseError` are the two failure modes callers handle.
- **`backend/app/llm/openai_compatible_provider.py`** — `OpenAICompatibleProvider`: a thin HTTP
  client (`httpx`) against `{openai_compatible_base_url}/chat/completions`, the
  standard OpenAI-compatible chat-completions shape that vLLM and
  similar local servers implement. Parses the model's JSON response
  (tolerating a markdown code fence around it), validates required
  keys, and raises `LLMResponseError` if the shape is wrong or
  `LLMUnavailableError` if the server can't be reached. It does **not**
  download or run any model — that's the operator's responsibility,
  configured via `openai_compatible_base_url` / `openai_compatible_model`. It can be constructed
  and imported freely with no server running — only calling
  `generate_analysis()` touches the network.
- **`backend/app/llm/mock_provider.py`** — `MockLLMService`: a
  deterministic, rule-based fallback. Scores telemetry fields against
  fixed thresholds, picks the largest relative excess as the primary
  signal, and returns a templated (but data-driven, not
  fabricated-telemetry) analysis. This is the **default**
  (`LLM_PROVIDER=mock`) specifically so the whole system — including
  every automated test — works with no running LLM server. Per the
  project's architecture rules, this is a development/testing fallback
  ONLY — Qwen 3 remains the intended production reasoning engine, and no
  other production LLM is introduced.
- **`backend/app/llm/factory.py`** — `get_llm_service()`: a
  process-wide singleton, built once, selecting the provider based on
  `Settings.llm_provider`.

### Prompt

**`backend/app/llm/prompt_builder.py`** holds a versioned system prompt
(`PROMPT_VERSION = "root_cause_v1"`) and `build_root_cause_prompt()`.
The system prompt explicitly instructs the model to:

- Treat the ML model's `failure_probability`/`risk_level` as
  authoritative — never recompute or contradict them.
- Reason only from the telemetry and retrieved knowledge given, never
  inventing telemetry values.
- Distinguish observed evidence from inferred causes.
- State when evidence is insufficient rather than guessing confidently.
- Give practical, specific recommended actions.
- Respond with a single JSON object matching the response schema — no
  free prose to parse.

Kept in its own module (not inline in the API route) so it can be
reviewed, tested, and versioned independently of the endpoint. The
user-turn prompt built by `build_root_cause_prompt()` always contains
three sections in order: the telemetry values, the ML prediction
(labeled authoritative), and the retrieved knowledge (or an explicit
note that none was retrieved) — see
`backend/tests/test_llm.py::test_build_prompt_includes_telemetry_and_prediction`
and `::test_build_prompt_includes_retrieved_context` for the checks that
verify this.

## Root-cause analysis service

**`backend/app/services/root_cause_service.py`** orchestrates the three
subsystems without duplicating any of them:

1. Builds a `PredictionRequest` from the incoming telemetry and calls
   `app.services.prediction_service.predict_failure()` — the exact same
   function `POST /api/v1/predictions` uses. The probability in the
   response is provably the same value that endpoint would return for
   identical input (see `test_root_cause_analysis_reuses_prediction_service`).
2. If the retriever `is_ready`, retrieves up to 3 relevant chunks using
   a query built from the telemetry + risk level; if not, proceeds with
   an empty context list — **this does not fail the request**.
3. Builds the prompt, calls the configured `LLMService`, and maps its
   output onto `RootCauseAnalysisResponse`, including which provider
   (`mock` or `openai_compatible`) actually produced the analysis.

## API

`POST /api/v1/root-cause-analysis` (`backend/app/api/root_cause.py`),
registered in the existing router alongside `health`, `telemetry`, and
`predictions` (all three unmodified in behavior).

```json
// Request — same fields/validation as PredictionRequest
{
  "cpu_usage": 92,
  "memory_usage": 88,
  "kafka_lag": 7500,
  "retry_count": 8,
  "processing_time": 420
}
```

```json
// Response
{
  "prediction": {
    "failure_prediction": true,
    "failure_probability": 0.8434,
    "risk_level": "HIGH"
  },
  "root_cause": "Likely driven by Kafka consumer lag, with contributing elevated task retries/failures.",
  "explanation": "...",
  "evidence": ["Observed kafka lag = 7500", "..."],
  "recommended_actions": ["...", "..."],
  "retrieved_sources": [{"source": "kafka_consumer_lag.md", "score": 0.41}],
  "prompt_version": "root_cause_v1",
  "llm_provider": "mock"
}
```

`llm_provider` mirrors the configured `LLM_PROVIDER` setting at request
time (`"mock"` or `"openai_compatible"`) — never fabricated — so a client can tell
whether an analysis came from the deterministic fallback or real Qwen 3.

### Failure handling

| Condition                              | Behavior                          |
|-------------------------------------------|--------------------------------------|
| Invalid telemetry (e.g. `cpu_usage > 100`)    | HTTP 422 (Pydantic validation)        |
| ML model artifact missing/unloadable            | HTTP 503 (same as `/predictions`)      |
| LLM backend unavailable/misbehaving              | HTTP 503                              |
| RAG knowledge base missing/empty                  | HTTP 200 — analysis proceeds with `retrieved_sources: []` |

The app never crashes for any of these; each is a handled, tested case.

## Configuration

Added to `backend/app/core/config.py` (`Settings`), all with local,
non-machine-specific defaults:

| Setting              | Default                              | Notes |
|------------------------|-----------------------------------------|-------|
| `rag_documents_path`      | auto-detect `<repo_root>/rag/documents`   | override for a custom knowledge base location |
| `rag_index_path`          | auto-detect `<repo_root>/rag/index/rag_index` | only used if you pre-build via `build_index.py` |
| `embedding_model`          | `"tfidf"`                               | or `"sentence-transformers:<model-name>"` |
| `llm_provider`              | `"mock"`                                | or `"openai_compatible"` |
| `openai_compatible_base_url`             | `"http://localhost:8001/v1"`            | your local vLLM/OpenAI-compatible server |
| `openai_compatible_model`                 | `"inferenceport-ai/Phi-4-mini-instruct-Q4_K_M-GGUF:Q4_K_M"`               | configurable, not auto-downloaded |
| `llm_timeout`                  | `30.0` (seconds)                         | HTTP timeout for the Qwen 3 client |

No secrets are involved; nothing here is machine-specific by default.

## Fallback / mock strategy

`LLM_PROVIDER=mock` is the default precisely so this project is testable
and demonstrable without ever requiring Qwen 3 to actually be running.
Switching to real Qwen 3 is a configuration change
(`LLM_PROVIDER=openai_compatible`, plus `openai_compatible_base_url`/`openai_compatible_model` pointing at a
real local server such as vLLM) — no code changes. The application never
pretends Qwen 3 is running when it isn't: with `LLM_PROVIDER=openai_compatible` and
no server reachable, the endpoint returns HTTP 503 with a clear message,
rather than silently using the mock. `OpenAICompatibleProvider` can always be
imported and constructed with zero network activity — it only touches
the network inside `generate_analysis()`, when an actual request is
made.

## Testing

- `backend/tests/test_rag_pipeline.py` — document loading, chunking,
  TF-IDF embedding, vector index search/persistence, and
  `Retriever.build()`/`retrieve()` against the real sample knowledge
  base (including relevance checks: a Kafka-lag query surfaces the Kafka
  doc, a memory/OOM query surfaces the memory doc).
- `backend/tests/test_llm.py` — prompt construction, the mock LLM
  (including a check that it never fabricates telemetry values not in
  its input), and the Qwen 3 provider's construction/JSON-parsing/
  error-handling logic (unreachable server, malformed JSON, missing
  keys) without needing a real server.
- `backend/tests/test_root_cause.py` — the full API: valid
  requests, schema shape (including `llm_provider`), reuse of the
  prediction service (byte-for-byte same prediction as `/predictions`),
  input validation (422), and all three failure modes (LLM unavailable →
  503, ML model unavailable → 503, RAG unavailable → 200 with empty
  context).
- All Phase 1–3 tests continue passing unmodified, with the **unmodified
  Phase 3 `conftest.py`** — no test infrastructure changes were needed
  for Phase 4 (see integration notes for why).

## What was verified locally vs. what requires a real Qwen 3 server

**Verified locally (sandbox), with evidence:**
- RAG document loading, chunking, embedding, indexing, and retrieval —
  against the real 8-document knowledge base.
- The mock LLM provider end-to-end, including via the live API.
- The full root-cause-analysis pipeline (ML prediction → RAG retrieval →
  prompt construction → mock LLM → structured response) via both direct
  unit tests and live HTTP requests against a running FastAPI instance.
- `OpenAICompatibleProvider` can be constructed/imported with no server running,
  and correctly raises `LLMUnavailableError` when a request is attempted
  against an unreachable address, and `LLMResponseError` for malformed
  JSON / missing keys in a (simulated) response body.
- Graceful degradation: missing RAG index (200, empty context), missing
  ML model (503), missing/unreachable LLM (503).

**NOT verified (requires an actual Qwen 3 server, unavailable in this
sandbox):**
- The quality or correctness of real Qwen 3 output.
- Whether a real vLLM (or other) server's response shape matches what
  `OpenAICompatibleProvider` expects byte-for-byte (the OpenAI chat-completions
  shape is standard, but only the mock path and simulated response
  bodies were exercised — not a live server).

This project does not claim "fully verified" for the Qwen 3 path — only
for the mock path and the provider's error-handling logic in isolation.

## Limitations

- The default TF-IDF embedder is a reasonable local baseline for a
  small, curated knowledge base, but is a weaker semantic-similarity
  method than a real sentence-transformers/embedding model — swap in
  `SentenceTransformerEmbeddingProvider` where model downloads are
  available for better retrieval quality.
- The knowledge base is a small, hand-written set of example documents,
  not a comprehensive troubleshooting corpus.
- The mock LLM's reasoning is rule-based and intentionally simple — it
  demonstrates the request/response contract and architecture, not the
  quality of real LLM reasoning.
- No caching/rate-limiting on LLM calls; each request calls the
  configured provider directly.
- No persistence of past root-cause analyses (no history/audit log yet).

## Future production improvements

- Real Qwen 3 output evaluation once a local server is available;
  possibly a small eval set of telemetry scenarios with expected root
  causes.
- Larger, curated knowledge base; consider a real embedding model
  (sentence-transformers or similar) once network-restricted
  environments aren't a constraint.
- Persist and reuse a built RAG index (`rag/ingestion/build_index.py` +
  `RAG_INDEX_PATH`) for a larger knowledge base where rebuilding at every
  startup becomes non-trivial.
- Streaming LLM responses for the API (currently a single blocking call).
- Confidence scoring surfaced explicitly in the response schema, derived
  from retrieval score + prediction probability, rather than only
  embedded in `explanation` prose.
- Structured logging/tracing of prompt + retrieved context per request,
  for debugging and prompt iteration.
