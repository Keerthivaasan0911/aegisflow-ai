"""Tests for the Phase 3 ML pipeline: dataset generation, training, inference.

These exercise the real `ml.training` / `ml.inference` modules, but write
generated datasets/models to temporary paths so they never touch (or
depend on) the "production" dataset/model committed under `ml/datasets/`
and `ml/models/`.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from ml.inference.predictor import ModelNotAvailableError, PipelineFailurePredictor
from ml.training.generate_dataset import (
    ALL_COLUMNS,
    DEFAULT_N_SAMPLES,
    FEATURE_COLUMNS,
    generate_dataset,
)
from ml.training.train_model import load_dataset, save_artifacts, train_and_evaluate


# --- Dataset generation -----------------------------------------------------


def test_generate_dataset_has_expected_columns() -> None:
    df = generate_dataset(n_samples=200)
    assert list(df.columns) == ALL_COLUMNS
    assert list(df.columns) == [
        "cpu_usage",
        "memory_usage",
        "kafka_lag",
        "retry_count",
        "processing_time",
        "failure",
    ]


def test_generate_dataset_row_count() -> None:
    df = generate_dataset(n_samples=200)
    assert len(df) == 200


def test_generate_dataset_default_size_is_approximately_2000() -> None:
    assert DEFAULT_N_SAMPLES == 2000
    df = generate_dataset()
    assert len(df) == 2000


def test_generate_dataset_is_deterministic() -> None:
    df1 = generate_dataset(n_samples=300, seed=42)
    df2 = generate_dataset(n_samples=300, seed=42)
    pd.testing.assert_frame_equal(df1, df2)


def test_generate_dataset_labels_are_binary_and_both_present() -> None:
    df = generate_dataset(n_samples=500)
    assert set(df["failure"].unique()) <= {0, 1}
    # Both classes should appear so the model has something to learn from,
    # and neither class should be (near-)empty, which would make the
    # dataset trivially "perfect" rather than realistic.
    counts = df["failure"].value_counts()
    assert counts.get(0, 0) > 0
    assert counts.get(1, 0) > 0


def test_generate_dataset_classes_overlap_near_boundary() -> None:
    """Normal and failure rows should NOT be perfectly separable on cpu_usage alone.

    This guards against an artificially "perfect" synthetic dataset: the
    max cpu_usage among normal rows should exceed the min cpu_usage
    among failure rows, i.e. there's a genuine overlap region.
    """
    df = generate_dataset(n_samples=2000)
    normal_max_cpu = df.loc[df["failure"] == 0, "cpu_usage"].max()
    failure_min_cpu = df.loc[df["failure"] == 1, "cpu_usage"].min()
    assert normal_max_cpu > failure_min_cpu


def test_generate_dataset_feature_values_are_within_expected_ranges() -> None:
    df = generate_dataset(n_samples=300)
    for column in FEATURE_COLUMNS:
        assert (df[column] >= 0).all(), f"{column} contains negative values"
    assert (df["cpu_usage"] <= 100).all()
    assert (df["memory_usage"] <= 100).all()


# --- Training -----------------------------------------------------------


def test_train_model_creates_artifact_and_metadata(tmp_path: Path) -> None:
    df = generate_dataset(n_samples=400)
    model, metrics = train_and_evaluate(df)

    for key in ("accuracy", "precision", "recall", "f1_score", "confusion_matrix"):
        assert key in metrics
    assert 0.0 <= metrics["accuracy"] <= 1.0
    assert 0.0 <= metrics["precision"] <= 1.0
    assert 0.0 <= metrics["recall"] <= 1.0
    assert 0.0 <= metrics["f1_score"] <= 1.0

    model_path = tmp_path / "model.joblib"
    metadata_path = tmp_path / "metadata.json"
    save_artifacts(
        model,
        metrics,
        dataset_path=tmp_path / "dataset.csv",
        model_path=model_path,
        metadata_path=metadata_path,
    )

    assert model_path.exists()
    assert metadata_path.exists()

    import json

    metadata = json.loads(metadata_path.read_text())
    assert metadata["feature_order"] == FEATURE_COLUMNS
    assert metadata["model_type"] == "RandomForestClassifier"
    assert metadata["dataset_is_synthetic"] is True


def test_load_dataset_rejects_missing_columns(tmp_path: Path) -> None:
    bad_csv = tmp_path / "bad.csv"
    pd.DataFrame({"cpu_usage": [1, 2]}).to_csv(bad_csv, index=False)

    with pytest.raises(ValueError):
        load_dataset(bad_csv)


def test_load_dataset_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_dataset(tmp_path / "does_not_exist.csv")


# --- Inference ---------------------------------------------------------


@pytest.fixture(scope="module")
def trained_predictor(tmp_path_factory: pytest.TempPathFactory) -> PipelineFailurePredictor:
    """Train a model into a temp path and load it via the offline predictor."""
    tmp_dir = tmp_path_factory.mktemp("ml_test_artifacts")
    df = generate_dataset(n_samples=2000)
    model, metrics = train_and_evaluate(df)
    model_path = tmp_dir / "model.joblib"
    save_artifacts(
        model,
        metrics,
        dataset_path=tmp_dir / "dataset.csv",
        model_path=model_path,
        metadata_path=tmp_dir / "meta.json",
    )
    return PipelineFailurePredictor(model_path=model_path)


def test_predictor_loads_successfully(trained_predictor: PipelineFailurePredictor) -> None:
    assert trained_predictor.model is not None


def test_predictor_normal_telemetry_is_low_risk(trained_predictor: PipelineFailurePredictor) -> None:
    result = trained_predictor.predict(
        {
            "cpu_usage": 20,
            "memory_usage": 25,
            "kafka_lag": 30,
            "retry_count": 0,
            "processing_time": 40,
        }
    )
    assert result["failure_prediction"] is False
    assert result["risk_level"] == "LOW"
    assert 0.0 <= result["failure_probability"] < 0.3


def test_predictor_high_risk_telemetry_is_flagged(trained_predictor: PipelineFailurePredictor) -> None:
    result = trained_predictor.predict(
        {
            "cpu_usage": 95,
            "memory_usage": 91,
            "kafka_lag": 4200,
            "retry_count": 4,
            "processing_time": 800,
        }
    )
    assert result["failure_prediction"] is True
    assert result["risk_level"] == "HIGH"
    assert result["failure_probability"] >= 0.7


def test_predictor_probability_is_within_valid_range(
    trained_predictor: PipelineFailurePredictor,
) -> None:
    result = trained_predictor.predict(
        {
            "cpu_usage": 60,
            "memory_usage": 55,
            "kafka_lag": 1000,
            "retry_count": 2,
            "processing_time": 250,
        }
    )
    assert 0.0 <= result["failure_probability"] <= 1.0
    assert result["risk_level"] in {"LOW", "MEDIUM", "HIGH"}


def test_predictor_missing_feature_raises(trained_predictor: PipelineFailurePredictor) -> None:
    with pytest.raises(ValueError):
        trained_predictor.predict({"cpu_usage": 50})


def test_predictor_missing_artifact_raises_model_not_available(tmp_path: Path) -> None:
    with pytest.raises(ModelNotAvailableError):
        PipelineFailurePredictor(model_path=tmp_path / "does_not_exist.joblib")
