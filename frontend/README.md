# AegisFlow AI — Frontend

React + TypeScript + Vite dashboard for the AegisFlow FastAPI backend.

**Status: Phase 6.5 complete — the Overview page is the unified live
dashboard, headed by the active alerts; telemetry, failure risk, and root
cause pages are in place.**

The application shell, routing, design tokens, and API client are in place,
the dashboard verifies its connection to the live backend, the Telemetry page
reads observations for a pipeline, the Failure risk page runs the trained
model against a set of readings, and the Root cause page shows the backend's
full analysis of a set of readings.

## Requirements

- Node.js 18.18 or newer (20 LTS or newer recommended)
- The AegisFlow backend running locally

## Getting started

```bash
cd frontend
npm install
npm run dev
```

The dashboard runs at <http://localhost:5173>.

The port is fixed with `strictPort: true` in `vite.config.ts`. This is
deliberate: the backend allows CORS for `http://localhost:5173` only
(`backend/app/core/config.py` -> `cors_allow_origins`). Without it, Vite would
quietly move to 5174 when 5173 is busy and every request would fail CORS,
which looks like a backend fault but is not one.

Start the backend in a second terminal:

```bash
cd backend
poetry run uvicorn app.main:app --reload
```

## Configuration

No configuration is required for local development. API requests are made to
the dashboard's own origin and the Vite dev server forwards `/api` and
`/health` to the backend at `http://127.0.0.1:8000` (see `server.proxy` in
`vite.config.ts`).

Proxying keeps API calls same-origin, which matters for two reasons:

- `localhost` and `127.0.0.1` are different origins, and on Windows
  `localhost` can resolve to `::1` first, where a uvicorn bound to
  `127.0.0.1` is not listening. The proxy resolves the backend server-side.
- An unhandled backend exception returns HTTP 500 **without** CORS headers,
  because Starlette generates that response outside the CORS middleware.
  Across origins the browser blocks it, and the failure becomes
  indistinguishable from the backend being down. Same-origin, the 500 arrives
  intact and the dashboard shows the real reason.

To point the proxy at a different backend, copy `.env.example` to `.env.local`
and set `VITE_API_PROXY_TARGET`.

To bypass the proxy and call a backend directly — required for a production
build, where no dev server exists — set `VITE_API_BASE_URL` instead. Do not
include the `/api/v1` prefix; the API client adds it per endpoint, because
`/health` is served unversioned at the root.

## Scripts

| Command | Purpose |
| --- | --- |
| `npm run dev` | Start the dev server on port 5173 |
| `npm run build` | Type-check the project and build for production |
| `npm run preview` | Serve the production build locally |
| `npm run typecheck` | Type-check without emitting |
| `npm run lint` | Run ESLint |

## Structure

```
src/
  api/          Backend client, endpoint map, and contract types
  components/
    common/     Reusable presentational pieces
    layout/     Application frame: brand, header, navigation rail
  hooks/        Shared stateful logic
  pages/        One component per route
  styles/       Design tokens and global styles
  utils/        Display formatting helpers
  navigation.ts Dashboard sections, including ones not yet built
```

`src/api/types.ts` mirrors the backend Pydantic schemas field for field. The
backend contract is authoritative — if it changes, update the types to match,
never the reverse.

Note that telemetry and the ML endpoints use two different field
vocabularies on purpose (`cpu_utilization` versus `cpu_usage`, and
`processing_time_seconds` versus `processing_time`). They are separate
schemas and must not be merged.

## Handling backend errors

`src/api/errors.ts` distinguishes the backend's real failure modes. A 503 is
expected and recoverable — it means the trained model artifact is missing or
the LLM server is not running — and should be shown differently from a fault.
An empty `retrieved_sources` array on a root-cause response is a success, not
an error: the backend degrades gracefully when the knowledge base is
unavailable.

## Telemetry page

The Telemetry page reads one pipeline at a time through the two existing
backend endpoints, which differ in what they accept:

| View | Endpoint | Limit | Offset |
| --- | --- | --- | --- |
| Recent | `GET /api/v1/telemetry/{pipeline_id}/recent` | 1–100 | not supported |
| History | `GET /api/v1/telemetry/{pipeline_id}` | 1–500 | supported |

The record limit is clamped to the selected view's bound before the request
is sent, so the backend is never asked for a value it would reject with 422.

Both endpoints return records newest first, and both answer HTTP 200 with an
empty array when a pipeline has no telemetry. The backend has no pipeline
registry in this phase, so an unknown pipeline ID and a pipeline with no data
yet are indistinguishable — the page says so rather than reporting a
nonexistent pipeline as an error.

The threshold tints on the summary cards are the backend's own constants from
`app/llm/mock_provider.py` (CPU and memory 80, Kafka lag 1000, retries 3,
processing time 300s). They are a reading aid only; no risk scoring happens in
the frontend.

## Failure risk page

The Failure risk page sends five readings to `POST /api/v1/predictions` and
shows the trained model's answer: the failure probability as a percentage,
the risk level, and the predicted outcome. **Nothing is computed in the
browser.** The probability is multiplied by 100 to display it as a percentage
and is otherwise shown exactly as returned, as are the risk level and the
outcome — even where they appear to disagree, since a MEDIUM risk can come
back with either outcome. The probability bar has no threshold markers for the
same reason: drawing the band boundaries would restate backend logic in the
frontend.

Input is checked before sending, against bounds mirrored from
`PredictionRequest` in `backend/app/schemas/prediction.py` (see
`PREDICTION_INPUT_RULES` in `src/api/predictions.ts`):

| Field | Rule |
| --- | --- |
| `cpu_usage` | 0–100 |
| `memory_usage` | 0–100 |
| `kafka_lag` | whole number, 0 or more |
| `retry_count` | whole number, 0 or more |
| `processing_time` | seconds, 0 or more |

`kafka_lag` and `retry_count` are declared `int` on the backend, which
rejects a value with a fractional part with 422, so the form requires whole
numbers for both.

### When the model is unavailable

The endpoint answers 503 when the trained model artifact is missing, and its
`detail` names the commands that generate and train it. The page shows that
message as-is.

Note that the backend loads the model **once per process** and remembers a
failed load, so after training the model the backend must be restarted before
predictions will succeed. The 503 message on the page says so.

## Root cause page

The Root cause page sends five readings to `POST /api/v1/root-cause-analysis`.
The backend does all of the work in that one request: it scores the readings
with the trained ML model, retrieves related passages from the knowledge base,
and asks the configured language model to reason over both. **The browser runs
no model, no retrieval, and no language model.**

The request uses the same fields and bounds as the prediction endpoint —
`RootCauseAnalysisRequest` subclasses `PredictionRequest` on the backend — so
the page reuses the failure-risk validation rather than keeping a second copy.

The page shows every field of the response and nothing else:

| Response field | Shown as |
| --- | --- |
| `prediction` | The ML prediction panel from the Failure risk page |
| `root_cause`, `explanation` | Verbatim, with the model's line breaks kept |
| `evidence` | A list, in the backend's order |
| `recommended_actions` | A numbered list, in the backend's order |
| `retrieved_sources` | Document name and cosine similarity per retrieved passage |
| `llm_provider`, `prompt_version` | Provenance, below the analysis |

The response does not include the retrieved passage text, only each passage's
source document and score, so the page shows those. A document can appear more
than once when several of its passages were retrieved.

An empty `retrieved_sources` list is a valid response, not an error: the
backend continues without retrieved context when the knowledge base is
unavailable.

### Mock provider

The backend's `llm_provider` setting defaults to `mock`, a deterministic,
rule-based fallback that needs no model server. When a response reports
`mock`, the page says plainly that the analysis did not come from Phi-4. To use
the language model, set `LLM_PROVIDER=openai_compatible` in the backend's
`.env` and restart the backend; the provider is created once per process.

### Timing and errors

Requests use `LLM_TIMEOUT_MS` (two minutes) from `src/api/config.ts`, longer
than the backend's own 30-second default `llm_timeout`. A slow language model
therefore produces the backend's 503 with its real reason, rather than a
client-side timeout that hides it. While waiting, the page shows elapsed time
and offers Cancel; cancelling stops the dashboard waiting, but the backend may
still finish the request.

A 503 can come from either the ML model or the language model server, so the
page titles it neutrally and shows the backend's `detail`, which names the
component.

## Overview — live dashboard (Phase 6.4)

The Overview page watches one pipeline and shows what the backend has
stored for it, refreshing every 5 seconds:

- **Latest observation** — the newest telemetry record.
- **Failure risk** — the prediction the backend stored for that record when
  it was ingested (Phase 6.2): probability, risk level, and outcome. This is
  the authoritative risk indicator.
- **Latest automatic root-cause analysis** — the newest analysis stored for
  the pipeline (Phase 6.3), rendered with the same panel as the Root cause
  page, and labelled with the observation it explains. That may be an earlier
  observation than the latest one, and the page says so.
- **Recent observations** — the last 20 records, each with the risk level of
  its stored prediction.

The browser computes none of this. It reads two existing endpoints:

```
GET /api/v1/telemetry/{pipeline_id}/recent?limit=20
GET /api/v1/telemetry/{pipeline_id}/root-cause-analysis/latest
```

### Choosing a pipeline

The watched pipeline is in the URL — `/?pipeline=orders_pipeline` — so a view
survives a reload and can be shared. Without one, `orders_pipeline` is shown.
The input suggests the simulator's default pipelines, but accepts any ID: the
backend has no pipeline registry, and reports an unknown pipeline as having
no telemetry.

### Refreshing

Both endpoints are read in parallel. The next refresh is scheduled only after
the previous one finishes, so refreshes never overlap, and requests in flight
are cancelled when the pipeline changes or the page is left. If a refresh
fails, the last good data stays on screen, marked as stale, and the delay
backs off from 5 s to 10, 20, then 30 s; a successful refresh resets it to
5 s. Refreshing pauses while the tab is hidden and resumes, with an immediate
refresh, when it is visible again. **Pause** and **Refresh now** are always
available.

### What the analysis panel can and cannot tell you

The backend stores an analysis only for observations whose stored prediction
is HIGH, and only after that prediction is stored. It reports no in-progress
or failed state. So when the latest observation is HIGH but has no analysis,
the page says only that no analysis is stored for it yet; it does not claim
that one is running or that one failed.

### Metric colours

The coloured metric values in the observation summary mark readings above
fixed per-metric thresholds. They are a reading guide only, labelled as such,
and are not the model's prediction; the ML risk level is authoritative.

## Alerts (Phase 6.5)

The top of the Overview page lists **active alerts** across all pipelines,
followed by the ten most **recently resolved**. The backend creates and
resolves alerts; the page only displays them and sends two actions.

- An alert opens when a pipeline's stored prediction is **HIGH**, and stays
  one alert while further HIGH observations arrive (their count, the latest
  probability and the peak probability are shown).
- It resolves itself after a configured number of consecutive non-HIGH
  predictions (4 by default), or when you press **Resolve**.
- **Acknowledge** marks an alert as seen without resolving it.
- Clicking a pipeline name switches the dashboard to that pipeline, and the
  pipeline being watched is highlighted in the list.

The list refreshes every 5 seconds with the same polling as the rest of the
dashboard: no overlapping requests, the last good list kept on failure, the
same backoff, and a pause while the tab is hidden. After Acknowledge or
Resolve the change shows at once, from the alert the backend returns.

```
GET  /api/v1/alerts?status=active
GET  /api/v1/alerts?status=resolved&limit=10
POST /api/v1/alerts/{id}/acknowledge
POST /api/v1/alerts/{id}/resolve
```
