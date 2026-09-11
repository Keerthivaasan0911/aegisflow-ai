# Phase 3 Architecture — ML Failure Prediction

## Objective

Phase 3 adds the ML failure-prediction layer on top of Phase 2's
telemetry storage. Given one telemetry observation, it produces a
failure prediction, probability, and risk level. It stops there —
explaining *why* (Phase 4: RAG + Qwen 3 root-cause analysis) and
visualizing it (Phase 5: frontend dashboard) are explicitly out of
scope for this phase.

## ML architecture / data flow

```
Data Pipeline Telemetry
        │
        ▼
Telemetry Data
  (cpu_usage, memory_usage, kafka_lag, retry_count, processing_time)
        │
        ▼
Preprocessing / Feature preparation
  (Pydantic validation → ordered feature vector)
        │
        ▼
Machine Learning Model
  (RandomForestClassifier, offline-trained)
        │
        ▼
Failure Prediction
        │
        ▼
Failure Probability (0.0 – 1.0)
        │
        ▼
Risk Level (LOW / MEDIUM / HIGH — fixed, documented thresholds)
        │
        ▼
Prediction API — POST /api/v1/predictions
        │
        ▼
Future: RAG knowledge retrieval + Qwen 3 root-cause analysis (Phase 4)
```

## Telemetry features

| Feature            | Description                            | Validation      |
|----------------------|-------------------------------------------|--------------------|
| `cpu_usage`            | CPU utilization percentage                  | 0–100                |
| `memory_usage`         | Memory utilization percentage               | 0–100                |
| `kafka_lag`             | Kafka consumer lag, in messages             | >= 0                 |
| `retry_count`           | Number of retries observed                  | >= 0                 |
| `processing_time`       | Processing time, in seconds                 | >= 0                 |

Validation is enforced via Pydantic (`backend/app/schemas/prediction.py`);
invalid values return HTTP 422 before the request ever reaches the model.

## Dataset generation

`ml/training/generate_dataset.py` produces a deterministic (fixed seed =
42), ~2000-row synthetic dataset. Each row's features are generated from
a single continuous latent "risk" score with per-row noise, and the
`failure` label is sampled probabilistically from a logistic function of
that score — not read off a hard threshold. This deliberately leaves
normal and failure cases overlapping near the decision boundary instead
of being trivially, artificially separable. See `ml/README.md` for
details and the rationale.

## Preprocessing

Preprocessing in Phase 3 is intentionally minimal: Pydantic validates
and type-coerces the incoming request
(`backend/app/schemas/prediction.py`), and the predictor
(`app/ml/predictor.py`) arranges the five validated fields into the
fixed `FEATURE_ORDER` the model was trained on before calling
`predict_proba`. No scaling/normalization is needed since
`RandomForestClassifier` is not distance-based and is insensitive to
feature scale.

## Model training

`ml/training/train_model.py`:

1. Loads the dataset and validates required columns are present.
2. Splits features (`FEATURE_COLUMNS`) from the target (`failure`).
3. Splits into an 80/20 train/test split, **stratified** on `failure`,
   fixed random seed — the model only ever sees the training split
   during `fit()`; evaluation happens strictly on the held-out test
   split (no data leakage).
4. Trains a `RandomForestClassifier` (200 trees, `class_weight="balanced"`).
5. Evaluates on the test split: accuracy, precision, **recall**
   (prioritized — a missed failure is costlier than a false alarm), F1,
   and a confusion matrix.
6. Saves the model (`ml/models/pipeline_failure_model.joblib`) and
   metadata (`ml/models/model_metadata.json`) — feature order, risk
   thresholds, training timestamp, dataset info, metrics.

Metrics are computed by `sklearn.metrics`, not fabricated — see
`ml/README.md` for representative values from an actual training run.

## Why Random Forest

`RandomForestClassifier` was chosen as an explainable, practical
baseline: it handles nonlinear relationships in tabular telemetry,
needs little tuning, and provides feature importances that make it easy
to explain in an academic/project presentation — as well as being a
natural input to the Phase 4 root-cause layer. No deep learning is used
in Phase 3, per the project's explicit scope.

## Inference

Training and inference are **strictly separate processes**. Two
predictor modules load the same trained artifact and apply the same
thresholds:

- `ml/inference/predictor.py` — standalone/offline use (notebooks,
  scripts, batch scoring).
- `backend/app/ml/predictor.py` — used by the API. Loaded **once per
  process** as a cached singleton (`get_predictor()`) and injected into
  the route handler via FastAPI's `Depends`, so the model is not
  reloaded from disk on every request. The API never trains or
  retrains a model.

## Probability and risk levels

`predict_proba` gives a probability of failure in `[0, 1]`.
`failure_prediction` uses the standard 0.5 threshold. Risk level uses
fixed, documented thresholds (kept in sync across
`ml/training/train_model.py`, `ml/inference/predictor.py`, and
`backend/app/ml/predictor.py`):

| Probability range | Risk level |
|---------------------|--------------|
| `< 0.3`                | `LOW`          |
| `0.3` – `< 0.7`         | `MEDIUM`       |
| `>= 0.7`                | `HIGH`         |

## API

`POST /api/v1/predictions`, registered in the existing
`backend/app/api/router.py` alongside `health` and `telemetry` (neither
of which is modified in behavior by this phase):

```json
// Request
{
  "cpu_usage": 95,
  "memory_usage": 91,
  "kafka_lag": 4200,
  "retry_count": 4,
  "processing_time": 800
}
```

```json
// Response
{
  "failure_prediction": true,
  "failure_probability": 0.74,
  "risk_level": "HIGH"
}
```

The exact probability is whatever the trained model produces — it is
not hard-coded, and will vary slightly between training runs / library
versions.

### Model-unavailable handling

If `ml/models/pipeline_failure_model.joblib` doesn't exist (e.g. a fresh
checkout before training has been run) or fails to load, the predictor
captures that at load time rather than raising from `__init__`. The
route handler (`backend/app/api/predictions.py`) turns this into an
**HTTP 503** with a clear message. The FastAPI process does not crash,
and the API does **not** automatically trigger training — that remains a
manual, offline step.

## Testing

`backend/tests/test_ml_pipeline.py` covers dataset generation (columns,
row count, determinism, class presence, **class overlap** — guarding
against an artificially perfect dataset), training (metrics keys/ranges,
artifact + metadata creation), and the offline predictor (normal/
high-risk telemetry, probability range, missing feature, missing
artifact).

`backend/tests/test_predictions.py` covers the API: valid normal/
high-risk requests, invalid input for each field (422), a missing-model
scenario (503, via dependency override — no real file deletion needed),
and regression checks that `GET /health` and the Phase 2 telemetry
endpoints still work unchanged.

## Non-goals for Phase 3

Per the project's phased approach, this phase does **not** implement:

- RAG knowledge retrieval or Qwen 3 LLM integration.
- Root-cause explanation beyond a probability/risk level.
- Frontend dashboard or alerting.
- A real Kafka telemetry collector — the model is trained on a
  documented synthetic dataset until real telemetry exists.
- Model retraining triggered from the API, model versioning/registry, or
  A/B testing of models.

## How Phase 3 connects to Phase 4

Phase 4 (RAG + Qwen 3) is expected to consume this phase's output —
the failure probability, risk level, and (via the Random Forest's
feature importances) which telemetry signals drove the prediction — as
context for retrieving relevant runbook/incident documents and producing
a natural-language root-cause explanation and remediation
recommendation. Phase 3 deliberately stops at risk classification so
that hand-off is a clean, well-typed `PredictionResponse` rather than
free-text the LLM layer would need to re-parse.

## Assumptions made in Phase 3

- `RandomForestClassifier` chosen over deep learning, favoring
  explainability and a low-friction baseline appropriate for a
  final-year project, per explicit instruction.
- The synthetic dataset generator avoids an artificially perfectly
  separable classification problem so reported metrics look like a
  genuine baseline rather than an inflated one — verified by a
  dedicated overlap test.
- Prediction requests use a dedicated schema
  (`backend/app/schemas/prediction.py`) with field names `cpu_usage` /
  `memory_usage` rather than reusing the Phase 2 `TelemetryCreate`
  schema's `cpu_utilization` / `memory_utilization`, since predictions
  don't need `pipeline_id` / `timestamp` / `pipeline_status` /
  `task_failures`.
- The trained model artifact's default location
  (`ml/models/pipeline_failure_model.joblib`) is resolved relative to the
  repository root from `backend/app/ml/predictor.py`, with an optional
  `ML_MODEL_PATH` environment variable override for deployments where
  that layout doesn't hold.
