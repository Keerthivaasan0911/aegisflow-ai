# Phase 7 — AI Copilot for pipeline operators

The Copilot lets an operator ask questions about one pipeline — *Why is it
HIGH risk? Is it getting better or worse? What should I check first? What
evidence is missing?* — and get answers grounded in that pipeline's stored
evidence, with every claim checked against it.

It builds on what already exists and duplicates none of it: stored
telemetry and ML predictions (Phase 6.2), stored root-cause analyses
(Phase 6.3), alerts (Phase 6.5), the TF-IDF knowledge base and the Phi-4
provider (Phase 4).

## How it differs from root-cause analysis

| | Root-cause analysis | Copilot |
|---|---|---|
| Started by | Ingestion, for HIGH observations only | The operator, at any risk level |
| Looks at | One observation | Recent observations, their stored predictions and trend, alerts, the latest stored analysis |
| Retrieval query | Built from the observation | Built from the question plus the latest signals |
| Claims | Free text | Cite evidence IDs, checked by the server |
| Missing evidence | Not reported | Listed as limitations |
| Model unavailable | No analysis | An answer built from stored evidence alone |

## Safety boundaries

- **The ML model is the only source of risk.** `risk_snapshot` is the
  server's copy of the latest stored prediction. The model's answer cannot
  change it, and the Copilot never re-runs the model or creates an analysis.
- **Read-only.** Answering a question writes nothing: no prediction, alert,
  analysis or pipeline is changed (tests check that only `SELECT`s run).
- **Advisory only.** Suggested actions are text for a human. There is no
  endpoint or button that runs, applies or schedules them; the page offers
  Copy only. Actions that would restart, delete, scale, reconfigure or run
  something are marked `high_impact` and `requires_human_approval`.
- **Checked, not trusted.** Prompt rules alone do not stop a model from
  inventing things, so the server checks every reply:
  - citations to evidence that is not in the response are removed, and
    evidence references in the answer text that do not exist are replaced
    with `[unverified reference]`;
  - probability figures and risk levels that match no stored prediction, and
    claims that an action was performed, are reported in `warnings`;
  - a reply in the wrong shape is rejected, and the answer is built from
    stored evidence instead.
  These checks are pattern matches. They catch likely problems; they cannot
  prove an answer correct.
- **The conversation is not evidence.** Earlier turns are sent to the model
  as context only; their content is never accepted as a citation.
- **No new storage.** The conversation lives in the browser tab's memory and
  is gone on reload. No tables, migrations or browser storage were added.

## Request flow

```
Copilot page ──POST /api/v1/copilot/ask──► route (plain `def`: runs in FastAPI's thread pool)
                                            │
                                    copilot_service.ask_copilot
  1. Evidence (copilot_evidence_service): existing read services only —
       recent telemetry with stored predictions, active and recently resolved
       alerts, latest stored analysis. Copied into plain values; the read-only
       transaction is then ended, so no connection is held during steps 3–5.
  2. No telemetry? Answer now, with a limitation. No retrieval, no model call.
  3. Retrieval: the existing retriever, query = question + latest signals.
       Failure, no index or no results become limitations; the answer proceeds.
  4. Model: the existing Phi-4 provider (`generate_copilot_answer`) with the
       versioned prompt `copilot_v1` (app/llm/copilot_prompt.py).
  5. Validation (copilot_guardrails), then the response.
     Model unavailable, timed out, or unusable reply →
       a deterministic answer from the same evidence (answer_source "evidence_only").
```

Evidence IDs are grounded in stored rows: `telemetry:<id>`,
`prediction:<id>`, `alert:<id>`, `rca:<telemetry id>` (an analysis is keyed
by the one observation it explains). The retriever returns a chunk's source
and text but no chunk ID, so knowledge is referenced as
`kb:<document>#<first 8 hex digits of SHA-1 of the chunk text>`: stable for
the same document content.

The trend compares the mean stored failure probability of the earlier and
later halves of the window. It needs at least 4 stored predictions
(otherwise `insufficient_data`); changes under 0.05 count as `stable`. It is
a description of stored predictions, not a risk score.

## API

`POST /api/v1/copilot/ask`

| Field | Rule |
|---|---|
| `pipeline_id` | required, 1–255 characters, not blank |
| `question` | required, 1–1000 characters, not blank |
| `history` | optional, at most 6 turns of `{"role": "operator" \| "copilot", "content": 1–2000 characters}` |
| `observation_window` | optional, 1–50, default 20 |

```powershell
$body = @{ pipeline_id = "orders_pipeline"; question = "Why is my pipeline showing HIGH risk?" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/copilot/ask -ContentType "application/json" -Body $body
```

Response (abridged; values from a local run with the mock provider):

```json
{
  "pipeline_id": "orders_pipeline",
  "question": "Why is my pipeline showing HIGH risk?",
  "answer": "The latest stored ML prediction (prediction:5) rates this pipeline HIGH risk, with failure probability 0.9. ...",
  "answer_source": "llm",
  "risk_snapshot": {
    "telemetry_id": "telemetry:5", "prediction_id": "prediction:5",
    "observed_at": "2026-10-07T09:04:00Z", "failure_probability": 0.9,
    "risk_level": "HIGH", "failure_prediction": true, "source": "stored_ml_prediction"
  },
  "trend": { "direction": "worsening", "prediction_count": 5, "basis": "Mean stored failure probability 0.85 over ...", "...": "..." },
  "evidence": [ { "id": "telemetry:5", "kind": "telemetry", "category": "observed", "title": "Telemetry observation", "summary": "...", "facts": [] } ],
  "cited_evidence_ids": ["telemetry:5", "prediction:5", "alert:1", "rca:5", "kb:kafka_consumer_lag.md#14170cca"],
  "suggested_actions": [
    { "action": "Check consumer group health ... consider scaling out consumers.", "rationale": "...",
      "evidence_ids": ["telemetry:5"], "impact": "high_impact", "requires_human_approval": true }
  ],
  "limitations": [],
  "warnings": ["Some suggested actions would change or restart production systems; ..."],
  "llm_provider": "mock", "prompt_version": "copilot_v1", "generated_at": "..."
}
```

| Situation | Status | Result |
|---|---|---|
| Valid question | 200 | `answer_source: "llm"` |
| Phi-4 down, timed out, or unusable reply | 200 | `answer_source: "evidence_only"`; first limitation says why |
| Pipeline has no telemetry | 200 | `evidence_only`, explicit limitation, no model call |
| Knowledge base failed / empty | 200 | answer continues; limitation recorded |
| Invalid request or malformed JSON | 422 | — |
| Database unreachable | 503 | generic message, no connection details |

## Files

**Backend — added**

- `app/api/copilot.py` — the endpoint
- `app/schemas/copilot.py` — request, evidence and response schemas
- `app/services/copilot_evidence_service.py` — read-only evidence snapshot
- `app/services/copilot_service.py` — orchestration and evidence-only answers
- `app/services/copilot_guardrails.py` — validation of model replies
- `app/llm/copilot_prompt.py` — versioned prompt `copilot_v1`
- `tests/test_llm_provider_contract.py` — pins the RCA provider contract (written and passing before the provider changed)
- `tests/test_copilot_llm.py`, `test_copilot_guardrails.py`, `test_copilot_evidence.py`, `test_copilot_service.py`, `test_copilot_api.py`

**Backend — modified**

- `app/llm/base.py` — `generate_copilot_answer`, not abstract: earlier providers and test doubles keep working (they report the Copilot as unavailable)
- `app/llm/openai_compatible_provider.py` — HTTP/JSON handling shared through `_complete_json`; the RCA request is unchanged (pinned by the contract tests)
- `app/llm/mock_provider.py` — deterministic Copilot answers for tests
- `app/api/router.py` — registers the Copilot router
- `tests/test_postgres_integration.py` — one opt-in test of the evidence snapshot on PostgreSQL

**Frontend — added**

- `src/pages/CopilotPage.tsx`, `src/components/copilot/CopilotConversation.tsx`, `CopilotEvidencePanel.tsx`, `CopilotActions.tsx`
- `src/hooks/useCopilot.ts` — in-memory conversation
- `src/api/copilot.ts`, `src/utils/copilot.ts`

**Frontend — modified**

- `src/api/types.ts`, `src/api/endpoints.ts`, `src/api/index.ts` — Copilot types, path and export
- `src/App.tsx`, `src/navigation.ts` — `/copilot` route and navigation entry
- `src/components/dashboard/AlertsPanel.tsx` — "Ask Copilot" on each active alert
- `src/components/dashboard/LatestAnalysisPanel.tsx` — "Ask the Copilot about this pipeline"
- `src/styles/index.css` — Copilot styles (appended; existing tokens only)

No dependencies, migrations, environment files or model artifacts were added
or changed.

## Install, run and test

Extract into the project (from PowerShell):

```powershell
Expand-Archive -Path "E:\aegisflow-phase7.zip" -DestinationPath "E:\aegisflow-ai" -Force
```

Start as before:

```powershell
cd E:\aegisflow-ai\backend
poetry run uvicorn app.main:app --reload

# in a second window
cd E:\aegisflow-ai\frontend
npm run dev
```

Open `http://localhost:5173/copilot?pipeline=orders_pipeline`, or use the
**Copilot** item in the navigation.

Backend tests (the default suite uses SQLite and skips PostgreSQL tests):

```powershell
cd E:\aegisflow-ai\backend
poetry run python -m pytest -v -rs
```

Frontend checks:

```powershell
cd E:\aegisflow-ai\frontend
npm run typecheck
npm run lint
npm run build
```

Optional PostgreSQL suite, against the disposable `aegisflow_test` database
only (never the main `aegisflow` database; see backend/README.md):

```powershell
cd E:\aegisflow-ai\backend
$env:AEGISFLOW_TEST_POSTGRES_URL = "postgresql+psycopg2://aegisflow:aegisflow@localhost:5432/aegisflow_test"
poetry run python -m pytest tests/test_postgres_integration.py -v -rs
Remove-Item Env:AEGISFLOW_TEST_POSTGRES_URL
```

## Phi-4

The Copilot uses the same configuration as root-cause analysis:
`LLM_PROVIDER=openai_compatible`, `OPENAI_COMPATIBLE_BASE_URL` (default
`http://localhost:8001/v1`), `OPENAI_COMPATIBLE_MODEL`, and `LLM_TIMEOUT`
(default 30 seconds). With `LLM_PROVIDER=mock` the page labels answers
"Mock provider (not a language model)".

**Context size: not verified.** No file in this project records how
`llama-server` is started, so its `--ctx-size` is unknown. The Copilot
prompt was measured at about **8,500 characters (roughly 2,100 tokens) for a
typical question** and **about 11,800 characters (roughly 2,950 tokens)
with every input at its maximum** — estimates at ~4 characters per token;
Phi-4's tokenizer may differ. That fits a 4,096-token context with room for
the answer, but **not** a 2,048-token one. To check yours:

```powershell
Invoke-RestMethod http://localhost:8001/props
Get-CimInstance Win32_Process -Filter "Name LIKE 'llama-server%'" | Select-Object -ExpandProperty CommandLine
```

Look for `n_ctx` (its location in `/props` depends on the llama.cpp
version) or `--ctx-size` / `-c` on the command line. If the prompt does not
fit, the server rejects the request; the Copilot treats that like an
unavailable model and answers from evidence alone, saying so.

Manual check with Phi-4 running: ask a starter question and confirm
`answer_source` is `llm`, the risk panel matches the Overview page, and the
citations open their evidence cards. Then stop `llama-server` and ask again:
the answer should be labelled "Evidence-only answer" with a limitation
explaining why.

## Known limitations and failure modes

- **Phi-4's context size is unverified** (above).
- **The claim checks are heuristic.** They flag probabilities near words
  like "probability" or "chance", risk levels absent from stored
  predictions, and "I have restarted…"-style claims. They do not understand
  the answer and can miss or over-flag wording.
- **Impact classification is keyword-based.** "Scale out consumers" is
  high-impact; an unusually worded risky action could be classed routine.
  Every action is advisory regardless.
- **One question at a time** per page; a second question waits until the
  first is answered or cancelled. A slow Phi-4 answer occupies one backend
  worker thread for up to `LLM_TIMEOUT`.
- **The trend is a simple comparison of means** over the window; it does not
  model seasonality or noise.
- **History is short:** at most 6 turns are sent, newest first, and older
  context is dropped.
- **The conversation is lost on reload** by design (no storage).

## Test results

These were produced in the development sandbox used to build Phase 7, which
could not install FastAPI, Pydantic or npm packages. Treat them as partial;
the full local run is the authoritative result.

Executed:

- `tests/test_llm_provider_contract.py` — 7 passed, both **before** and
  **after** the provider change
- `tests/test_copilot_llm.py` — 10 passed
- `tests/test_copilot_guardrails.py` — 27 passed
- `tests/test_copilot_evidence.py` — 13 passed
- `tests/test_copilot_service.py` — 18 passed (including the real provider
  timing out against a local stub server, with no database connection held)
- `tests/test_postgres_integration.py` — 6 passed, 7 skipped (no PostgreSQL)
- Five deliberately injected safety bugs (citation filtering, transaction
  release, no-telemetry model call, probability check, impact
  classification) were each caught by these tests.
- Frontend: all 59 source files compile; rendering checks of the Copilot
  components and the conversation hook passed.

- `tests/test_copilot_api.py` — imports and collects all 23 tests; only
  the one that needs no test client (the handler runs in the thread pool)
  was executed, and passed.

**Not executed:** the other 22 tests in `tests/test_copilot_api.py` (they
need FastAPI's test client), the full backend suite, the PostgreSQL suite,
and `npm run typecheck`, `npm run lint` and `npm run build`. Run them with
the commands above.

**Expected counts.** Phase 7 adds 99 backend tests (7 + 10 + 27 + 13 + 18 +
23, plus 1 PostgreSQL test) to the 282 of Phase 6.6: **381 passed** with
`AEGISFLOW_TEST_POSTGRES_URL` set, or **374 passed, 7 skipped** without it.
