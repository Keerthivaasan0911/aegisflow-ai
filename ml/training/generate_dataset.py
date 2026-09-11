"""
Generate a synthetic pipeline-telemetry dataset for Phase 3 model development.

IMPORTANT — SYNTHETIC DEVELOPMENT DATA ONLY
--------------------------------------------
AegisFlow AI does not yet have real production telemetry (Kafka
collection is a later phase). This script generates a *synthetic*
dataset so the ML pipeline can be built and tested end to end. The
resulting model is a development baseline and MUST be retrained on real
telemetry — or at minimum revalidated against it — before being trusted
for any production failure-prediction decision. Do not treat metrics
from this synthetic dataset as representative of real-world performance.

Generation is fully deterministic (fixed random seed = 42) so the
dataset, and any model trained on it, is reproducible.

Normal and failure cases are generated to genuinely OVERLAP near the
decision boundary (see `generate_dataset` docstring) rather than being
artificially, trivially separable.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

RANDOM_SEED = 42

FEATURE_COLUMNS = [
    "cpu_usage",
    "memory_usage",
    "kafka_lag",
    "retry_count",
    "processing_time",
]
LABEL_COLUMN = "failure"
ALL_COLUMNS = [*FEATURE_COLUMNS, LABEL_COLUMN]

DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parents[1] / "datasets" / "pipeline_telemetry.csv"

DEFAULT_N_SAMPLES = 2000

# Logistic-curve parameters mapping a continuous latent "risk" score
# (0-1) to a failure probability. RISK_CENTER is the risk level at which
# a sample is equally likely to be labeled normal or failing; RISK_SLOPE
# controls how sharp that transition is. A moderate slope deliberately
# creates a "gray zone" of ambiguous samples around the center instead
# of a hard, trivially separable boundary — real telemetry near a
# failure threshold is genuinely ambiguous, and the dataset should be too.
RISK_CENTER = 0.62
RISK_SLOPE = 9.0


def _failure_probability(risk: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-RISK_SLOPE * (risk - RISK_CENTER)))


def _generate_rows(rng: np.random.Generator, n: int) -> pd.DataFrame:
    """Generate telemetry features driven by a continuous latent risk score.

    Each sample's features are a noisy function of a single latent "risk"
    value in [0, 1] rather than being drawn from two cleanly separated
    regimes. This keeps correlated features (e.g. high CPU tending to
    accompany high memory) realistic while still leaving enough per-row
    noise that classes overlap near the decision boundary, instead of
    being perfectly separable.
    """
    risk = rng.beta(a=2.0, b=3.0, size=n)  # skews toward lower risk, long tail toward 1

    cpu_usage = np.clip(15 + 75 * risk + rng.normal(0, 9, size=n), 0, 100)
    memory_usage = np.clip(18 + 72 * risk + rng.normal(0, 9, size=n), 0, 100)
    kafka_lag = np.clip(40 + 4200 * risk**2 + rng.normal(0, 250, size=n), 0, None)
    retry_count = np.clip(rng.poisson(lam=np.clip(0.2 + 6.5 * risk, 0, None)), 0, None)
    processing_time = np.clip(35 + 480 * risk + rng.normal(0, 40, size=n), 1, None)

    failure_prob = _failure_probability(risk)
    failure = rng.binomial(1, failure_prob)

    return pd.DataFrame(
        {
            "cpu_usage": cpu_usage,
            "memory_usage": memory_usage,
            "kafka_lag": kafka_lag,
            "retry_count": retry_count,
            "processing_time": processing_time,
            LABEL_COLUMN: failure,
        }
    )


def generate_dataset(n_samples: int = DEFAULT_N_SAMPLES, seed: int = RANDOM_SEED) -> pd.DataFrame:
    """Build a deterministic synthetic telemetry dataset with failure labels.

    Features are driven by a single latent, continuous "risk" score per
    row (see `_generate_rows`), and labels are sampled probabilistically
    from a logistic function of that risk — not read off a hard
    threshold. This keeps the dataset from being trivially separable
    (normal and failure cases overlap near the boundary) while still
    producing a clear, learnable relationship between high resource
    pressure / lag / retries and an eventual failure label.
    """
    rng = np.random.default_rng(seed)

    df = _generate_rows(rng, n_samples)

    # Round to realistic precision.
    df["cpu_usage"] = df["cpu_usage"].round(2)
    df["memory_usage"] = df["memory_usage"].round(2)
    df["kafka_lag"] = df["kafka_lag"].round(0).astype(int)
    df["retry_count"] = df["retry_count"].round(0).astype(int)
    df["processing_time"] = df["processing_time"].round(2)
    df[LABEL_COLUMN] = df[LABEL_COLUMN].astype(int)

    # Shuffle deterministically so rows aren't grouped by risk level.
    df = df.sample(frac=1, random_state=seed).reset_index(drop=True)

    return df[ALL_COLUMNS]


def save_dataset(df: pd.DataFrame, output_path: Path = DEFAULT_OUTPUT_PATH) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    return output_path


def print_dataset_statistics(df: pd.DataFrame) -> None:
    print(f"Total samples: {len(df)}")
    counts = df[LABEL_COLUMN].value_counts().sort_index()
    print("Class balance:")
    for label, count in counts.items():
        label_name = "failure" if label == 1 else "normal"
        print(f"  {label} ({label_name}): {count} ({count / len(df):.1%})")
    print("\nFeature summary:")
    print(df[FEATURE_COLUMNS].describe().T[["mean", "std", "min", "max"]])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--n-samples", type=int, default=DEFAULT_N_SAMPLES, help="Number of rows to generate."
    )
    parser.add_argument("--seed", type=int, default=RANDOM_SEED, help="Random seed (determinism).")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH, help="Output CSV path.")
    args = parser.parse_args()

    df = generate_dataset(n_samples=args.n_samples, seed=args.seed)
    output_path = save_dataset(df, args.output)

    print(f"Synthetic telemetry dataset written to: {output_path}")
    print(
        "NOTE: this is a SYNTHETIC development dataset. It must be replaced "
        "or supplemented with real pipeline telemetry before production use.\n"
    )
    print_dataset_statistics(df)


if __name__ == "__main__":
    main()
