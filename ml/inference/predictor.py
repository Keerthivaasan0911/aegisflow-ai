"""
Reusable predictor for the trained pipeline-failure RandomForest model.

This is the standalone/offline counterpart to
`backend/app/ml/predictor.py`, useful for notebooks, batch scoring
scripts, or ad-hoc evaluation outside the running FastAPI process. Both
modules load the same `ml/models/pipeline_failure_model.joblib` artifact
and apply the same documented risk-level thresholds; the API-facing
loader is kept as a separate, small module so the backend's ML
integration doesn't require the `ml/` package to be importable from
inside the deployed backend container.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import joblib
import pandas as pd

FEATURE_ORDER = [
    "cpu_usage",
    "memory_usage",
    "kafka_lag",
    "retry_count",
    "processing_time",
]

# Kept identical to backend/app/ml/predictor.py and
# ml/training/train_model.py — see train_model.py for the documented
# rationale.
LOW_RISK_MAX = 0.3
HIGH_RISK_MIN = 0.7

DEFAULT_MODEL_PATH = (
    Path(__file__).resolve().parents[1] / "models" / "pipeline_failure_model.joblib"
)


class ModelNotAvailableError(RuntimeError):
    """Raised when the trained model artifact cannot be found or loaded."""


class PipelineFailurePredictor:
    """Loads a trained model once and serves failure predictions from it."""

    def __init__(self, model_path: Path | str = DEFAULT_MODEL_PATH) -> None:
        self.model_path = Path(model_path)
        try:
            self.model = joblib.load(self.model_path)
        except FileNotFoundError as exc:
            raise ModelNotAvailableError(
                f"Model artifact not found at {self.model_path}. Train it first "
                "with `python -m ml.training.train_model`."
            ) from exc

    def predict(self, features: dict[str, Any]) -> dict[str, Any]:
        """Run inference on one telemetry observation.

        `features` must contain exactly the keys in `FEATURE_ORDER`
        (extra keys are ignored). Raises `ValueError` if any required
        feature is missing.
        """
        missing = [name for name in FEATURE_ORDER if name not in features]
        if missing:
            raise ValueError(f"Missing required feature(s): {', '.join(missing)}")

        ordered_values = pd.DataFrame([features], columns=FEATURE_ORDER)
        probability = float(self.model.predict_proba(ordered_values)[0][1])
        prediction = bool(probability >= 0.5)
        risk_level = self.risk_level_for(probability)

        return {
            "failure_prediction": prediction,
            "failure_probability": round(probability, 4),
            "risk_level": risk_level,
        }

    @staticmethod
    def risk_level_for(probability: float) -> str:
        """Map a failure probability to a documented LOW/MEDIUM/HIGH band.

        Thresholds (see also ml/training/train_model.py):
          probability < 0.3            -> LOW
          0.3 <= probability < 0.7     -> MEDIUM
          probability >= 0.7           -> HIGH
        """
        if probability < LOW_RISK_MAX:
            return "LOW"
        if probability < HIGH_RISK_MIN:
            return "MEDIUM"
        return "HIGH"
