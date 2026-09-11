# AegisFlow AI — ML Workspace

**Status: Phase 3 — baseline failure-prediction model implemented.**

This directory holds the machine-learning workflow for pipeline failure
prediction, separate from the backend service so datasets, training
scripts, and notebooks don't bloat the API deployment. The FastAPI
backend (`backend/app/ml/predictor.py`) only ever *loads* the trained
artifact produced here — it never trains or retrains a model.

## Phase 3 objective

Take pipeline telemetry and predict whether the pipeline is likely to
fail, producing a probability and a risk level suitable for an API
response:

```
Telemetry → Preprocessing / Feature preparation → ML model
  → Failure prediction → Failure probability → Risk level → Prediction API
```

Phase 4 (RAG + Qwen 3 root-cause analysis) and Phase 5 (frontend
dashboard) are **not** implemented here — Phase 3 only produces the
prediction signal they will consume.

## Input features

| Feature            | Description                            |
|----------------------|-------------------------------------------|
| `cpu_usage`            | CPU utilization percentage (0-100)          |
| `memory_usage`         | Memory utilization percentage (0-100)       |
| `kafka_lag`             | Kafka consumer lag, in messages             |
| `retry_count`           | Number of retries observed                  |
| `processing_time`       | Processing time, in seconds                 |

## Dataset — synthetic, development-only

`ml/datasets/pipeline_telemetry.csv` is **synthetic data generated for
development**, not real production telemetry — AegisFlow AI doesn't
collect real pipeline telemetry yet (a Kafka-based collector is a later
phase). It exists so the ML pipeline can be built, trained, and tested
end to end.

**This dataset, and any model trained on it, must be retrained or at
least revalidated against real telemetry before being trusted for actual
failure-prediction decisions.** Metrics reported by `train_model.py`
describe performance on synthetic data only.

Generation (`ml/training/generate_dataset.py`) is **deterministic** — a
fixed random seed (`42`) means running it again reproduces the exact
same ~2000-row dataset. Rather than sampling two artificially separated
"normal"/"failure" clusters, each row's features are driven by a single
continuous latent "risk" score, and the failure label is sampled
probabilistically from a logistic function of that score. This leaves a
genuine gray zone of overlapping, ambiguous samples near the decision
boundary — normal and failure cases are **not** artificially perfectly
separable — closer to how real telemetry near a failure threshold would
look. `backend/tests/test_ml_pipeline.py` includes a regression test
(`test_generate_dataset_classes_overlap_near_boundary`) asserting this
overlap actually exists.

Columns: `cpu_usage, memory_usage, kafka_lag, retry_count,
processing_time, failure` (`failure`: 0 = normal, 1 = failure/risk).

## Model — Random Forest (baseline)

We use a `RandomForestClassifier` (scikit-learn) as an explainable,
practical baseline:

- Handles nonlinear relationships between telemetry metrics.
- Works well on small-to-medium tabular data without heavy tuning.
- Provides feature importances, useful for explaining *why* a prediction
  was made — a natural stepping stone toward the Phase 4 RAG/LLM
  root-cause layer.
- Straightforward to describe in an academic/project presentation.

No deep learning is used in Phase 3. Training/inference is deliberately
decoupled from the API (a loaded `.joblib` artifact + a small predictor
class), so the model can be replaced later without changing the API
contract — only `ml/training/train_model.py` and the predictor's
internals would need to change.

## Training process

1. **`generate_dataset.py`** — generates the synthetic dataset (~2000
   rows, fixed seed) and writes it to
   `ml/datasets/pipeline_telemetry.csv`, printing class balance and
   feature summary statistics.
2. **`train_model.py`** —
   - Loads the CSV and validates that all required columns are present.
   - Separates features (`FEATURE_COLUMNS`) from the target (`failure`).
   - Splits into train/test (80/20, **stratified** by the `failure`
     label, fixed seed) — the model only ever sees the training split
     during `fit()`, and evaluation happens strictly on the held-out test
     split, so there's no data leakage.
   - Trains a `RandomForestClassifier` (200 trees, `class_weight="balanced"`).
   - Evaluates on the test split and prints accuracy, precision, recall,
     F1 score, and a confusion matrix.
   - Saves the trained model to `ml/models/pipeline_failure_model.joblib`
     and metadata (feature order, thresholds, metrics, training
     timestamp) to `ml/models/model_metadata.json`.

## Evaluation metrics

The training script reports accuracy, precision, **recall**, and F1 on
the held-out test split. **Recall is prioritized** — for a failure
prediction system, a missed failure (false negative) is more costly than
a false alarm (false positive), so `class_weight="balanced"` is used and
recall is called out explicitly in the printed report.

Metrics are computed directly from `sklearn.metrics` against the actual
held-out test split — **not** manually set, adjusted, or claimed at
100% unless the model genuinely achieves it (it doesn't, by design — see
"Dataset" above). A representative run on the committed dataset produced:

| Metric      | Value  |
|--------------|--------|
| Accuracy      | ~0.82    |
| Precision     | ~0.57    |
| Recall        | ~0.48    |
| F1 score      | ~0.52    |

(Exact numbers vary slightly by environment/library version; see
`ml/models/model_metadata.json` for the numbers from the last actual
training run, and re-run `train_model.py` to reproduce them yourself.)

## Model artifact

- `ml/models/pipeline_failure_model.joblib` — the trained
  `RandomForestClassifier`, loaded via `joblib`.
- `ml/models/model_metadata.json` — feature order, risk thresholds,
  training timestamp, dataset info, and the evaluation metrics above.

Both are **generated artifacts** — regenerate them locally with the
commands below if missing. `ml/models/.gitkeep` preserves the directory
if the artifacts themselves aren't tracked in your Git setup.

## Inference & risk levels

`ml/inference/predictor.py` (standalone/offline) and
`backend/app/ml/predictor.py` (FastAPI-facing) both load the same model
artifact and expose a `predict(features: dict) -> dict` method returning:

```json
{
  "failure_prediction": true,
  "failure_probability": 0.74,
  "risk_level": "HIGH"
}
```

Risk level is derived from `failure_probability` using fixed, documented
thresholds (kept in sync across both predictor modules and
`train_model.py`):

| Probability range | Risk level |
|--------------------|------------|
| `< 0.3`              | `LOW`        |
| `0.3` – `< 0.7`       | `MEDIUM`     |
| `>= 0.7`              | `HIGH`       |

`failure_prediction` uses the standard 0.5 probability threshold from the
classifier. Training and inference are separate — the API never
retrains the model, and neither predictor module contains any training
code.

## How to train the model

From the repository root:

```bash
cd backend
poetry install
poetry run python -m ml.training.generate_dataset
poetry run python -m ml.training.train_model
```

(Both scripts also accept `--help` for options like `--n-samples`,
`--seed`, or custom output paths.)

## How to run a prediction

Via the offline predictor:

```bash
poetry run python -c "
from ml.inference.predictor import PipelineFailurePredictor
p = PipelineFailurePredictor()
print(p.predict({
    'cpu_usage': 95,
    'memory_usage': 91,
    'kafka_lag': 4200,
    'retry_count': 4,
    'processing_time': 800,
}))
"
```

Via the running API:

```bash
curl -X POST http://localhost:8000/api/v1/predictions \
  -H "Content-Type: application/json" \
  -d '{"cpu_usage":95,"memory_usage":91,"kafka_lag":4200,"retry_count":4,"processing_time":800}'
```

## Limitations

- **Synthetic data only.** No real pipeline telemetry has been used to
  train or validate this model.
- Fixed risk thresholds are reasonable defaults, not calibrated against
  any real cost of false positives vs. false negatives.
- No feature engineering beyond the raw five metrics (no rolling
  windows, trends, or per-pipeline baselines).
- No model versioning/registry — only one trained artifact exists at a
  time.

## Future improvements

- Replace/augment the synthetic dataset with real pipeline telemetry once
  a Kafka collector exists.
- Feature engineering: rolling windows, rate-of-change, per-pipeline
  historical baselines instead of point-in-time snapshots.
- Model comparison against XGBoost/LightGBM baselines; hyperparameter
  tuning with cross-validation.
- Threshold calibration against real-world cost of false negatives vs.
  false positives.
- Feed model output (probability + feature importances) into the Phase 4
  RAG/Qwen root-cause layer — see
  `docs/architecture/PHASE3_ML_ARCHITECTURE.md` for how that connection
  is expected to work.
