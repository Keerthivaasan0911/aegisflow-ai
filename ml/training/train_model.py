"""
Train the Phase 3 pipeline-failure baseline model.

Loads the synthetic telemetry dataset produced by `generate_dataset.py`,
trains a `RandomForestClassifier`, evaluates it on a held-out stratified
test split, and saves the trained model + metadata for the inference
layer to consume. This script is run manually/offline — the FastAPI
backend only ever loads the resulting artifact, never trains it.

NOTE: metrics reported here reflect performance on the *synthetic*
development dataset only, not real production telemetry. They are
computed from the actual held-out test split — not fabricated or
adjusted to look better.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import train_test_split

from ml.training.generate_dataset import (
    ALL_COLUMNS,
    FEATURE_COLUMNS,
    LABEL_COLUMN,
    RANDOM_SEED,
)

DEFAULT_DATASET_PATH = Path(__file__).resolve().parents[1] / "datasets" / "pipeline_telemetry.csv"
DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[1] / "models"
DEFAULT_MODEL_PATH = DEFAULT_MODEL_DIR / "pipeline_failure_model.joblib"
DEFAULT_METADATA_PATH = DEFAULT_MODEL_DIR / "model_metadata.json"

# Risk-level probability thresholds. Kept here as the single documented
# source of truth referenced by both inference modules
# (ml/inference/predictor.py and backend/app/ml/predictor.py):
#   probability < LOW_RISK_MAX                  -> "LOW"
#   LOW_RISK_MAX <= probability < HIGH_RISK_MIN  -> "MEDIUM"
#   probability >= HIGH_RISK_MIN                 -> "HIGH"
LOW_RISK_MAX = 0.3
HIGH_RISK_MIN = 0.7


def load_dataset(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"Dataset not found at {path}. Generate it first with "
            "`python -m ml.training.generate_dataset`."
        )
    df = pd.read_csv(path)

    missing_columns = [c for c in ALL_COLUMNS if c not in df.columns]
    if missing_columns:
        raise ValueError(
            f"Dataset at {path} is missing required column(s): {missing_columns}"
        )
    return df


def train_and_evaluate(
    df: pd.DataFrame, seed: int = RANDOM_SEED
) -> tuple[RandomForestClassifier, dict]:
    """Split, train, and evaluate. Returns (fitted_model, metrics_dict).

    Stratified train/test split keeps the class balance consistent across
    both splits. The model only ever sees the training split during
    `fit()` — evaluation happens strictly on the held-out test split, so
    there is no data leakage.
    """
    X = df[FEATURE_COLUMNS]
    y = df[LABEL_COLUMN]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=seed, stratify=y
    )

    model = RandomForestClassifier(
        n_estimators=200,
        max_depth=None,
        min_samples_leaf=2,
        class_weight="balanced",
        random_state=seed,
        n_jobs=-1,
    )
    model.fit(X_train, y_train)

    y_pred = model.predict(X_test)

    metrics = {
        "accuracy": accuracy_score(y_test, y_pred),
        "precision": precision_score(y_test, y_pred, zero_division=0),
        # Recall matters most here: missing an upcoming pipeline failure
        # (a false negative) is more costly than a false alarm.
        "recall": recall_score(y_test, y_pred, zero_division=0),
        "f1_score": f1_score(y_test, y_pred, zero_division=0),
        "confusion_matrix": confusion_matrix(y_test, y_pred).tolist(),
        "n_train": int(len(X_train)),
        "n_test": int(len(X_test)),
    }

    return model, metrics


def print_metrics(metrics: dict) -> None:
    print("\n=== Model evaluation (held-out test split) ===")
    print(f"Train samples: {metrics['n_train']}  Test samples: {metrics['n_test']}")
    print(f"Accuracy:  {metrics['accuracy']:.4f}")
    print(f"Precision: {metrics['precision']:.4f}")
    print(f"Recall:    {metrics['recall']:.4f}  (prioritized — missed failures are costly)")
    print(f"F1 score:  {metrics['f1_score']:.4f}")
    cm = metrics["confusion_matrix"]
    print("Confusion matrix ([[TN, FP], [FN, TP]]):")
    print(f"  {cm[0]}")
    print(f"  {cm[1]}")


def save_artifacts(
    model: RandomForestClassifier,
    metrics: dict,
    dataset_path: Path,
    model_path: Path = DEFAULT_MODEL_PATH,
    metadata_path: Path = DEFAULT_METADATA_PATH,
) -> None:
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, model_path)

    metadata = {
        "model_type": "RandomForestClassifier",
        "sklearn_version": sklearn.__version__,
        "feature_order": FEATURE_COLUMNS,
        "label_column": LABEL_COLUMN,
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_path": str(dataset_path),
        "dataset_is_synthetic": True,
        "random_seed": RANDOM_SEED,
        "risk_thresholds": {
            "low_max": LOW_RISK_MAX,
            "high_min": HIGH_RISK_MIN,
        },
        "metrics": metrics,
    }
    metadata_path.write_text(json.dumps(metadata, indent=2))

    print(f"\nModel artifact saved to:    {model_path}")
    print(f"Model metadata saved to:    {metadata_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--model-output", type=Path, default=DEFAULT_MODEL_PATH)
    parser.add_argument("--metadata-output", type=Path, default=DEFAULT_METADATA_PATH)
    parser.add_argument("--seed", type=int, default=RANDOM_SEED)
    args = parser.parse_args()

    df = load_dataset(args.dataset)
    print(f"Loaded {len(df)} rows from {args.dataset}")

    model, metrics = train_and_evaluate(df, seed=args.seed)
    print_metrics(metrics)

    save_artifacts(
        model,
        metrics,
        dataset_path=args.dataset,
        model_path=args.model_output,
        metadata_path=args.metadata_output,
    )


if __name__ == "__main__":
    main()
