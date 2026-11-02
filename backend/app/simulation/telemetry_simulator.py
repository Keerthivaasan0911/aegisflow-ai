"""
Synthetic telemetry generator for the Phase 6.1 telemetry simulator.

Simulates a small set of named data pipelines whose health drifts over
time. Each pipeline carries a latent stress level that normally stays in
a healthy range and occasionally goes through an incident: stress ramps
up, stays high for a while, then recovers. Every call produces one
observation in the existing telemetry API vocabulary (the field names of
`TelemetryCreate`), ready to POST to /api/v1/telemetry.

This module is pure. It does no network or database I/O, and it never
scores a reading: failure probability and risk level belong to the
trained model behind the prediction service, which is not imported here.
"""

from __future__ import annotations

import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

import numpy as np

from app.schemas.telemetry import PipelineStatus

DEFAULT_PIPELINES: tuple[str, ...] = (
    "orders_pipeline",
    "payments_pipeline",
    "clickstream_pipeline",
)

# telemetry_records.pipeline_id is String(255); longer IDs would fail at the
# database, so they are rejected up front instead.
MAX_PIPELINE_ID_LENGTH = 255

# When the supplied clock does not move forward (identical or regressed
# wall-clock readings), timestamps are nudged by this much to stay strictly
# increasing per pipeline.
MIN_TIMESTAMP_STEP = timedelta(milliseconds=1)


class EpisodePhase(str, Enum):
    """Where a simulated pipeline is in its health cycle."""

    CALM = "calm"
    RAMP_UP = "ramp_up"
    INCIDENT = "incident"
    RECOVERY = "recovery"


# Status reported in each phase, using the existing PipelineStatus values.
# COMPLETED is never emitted: these are continuously running pipelines.
PHASE_STATUS: dict[EpisodePhase, PipelineStatus] = {
    EpisodePhase.CALM: PipelineStatus.RUNNING,
    EpisodePhase.RAMP_UP: PipelineStatus.WARNING,
    EpisodePhase.INCIDENT: PipelineStatus.FAILED,
    EpisodePhase.RECOVERY: PipelineStatus.WARNING,
}

# Calm behaviour: stress reverts toward the pipeline's baseline with small noise.
CALM_REVERSION = 0.3
CALM_NOISE = 0.03
CALM_STRESS_RANGE = (0.02, 0.45)

# Incident behaviour. Durations are counted in observations of one pipeline
# and drawn uniformly from these inclusive ranges.
RAMP_UP_STEPS = (3, 6)
INCIDENT_STEPS = (3, 7)
RECOVERY_STEPS = (4, 8)
# Peak stress during an incident. Kept below ~0.85 because the training data's
# latent risk is Beta(2, 3), whose 99th percentile is about 0.86: higher
# stress would produce readings beyond anything the model was trained on.
INCIDENT_PEAK_RANGE = (0.70, 0.85)
EPISODE_NOISE = 0.015
INCIDENT_NOISE = 0.02


@dataclass(frozen=True)
class PipelineProfile:
    """How a simulated pipeline behaves when healthy and how often it fails."""

    baseline_stress: float = 0.2
    incident_probability: float = 0.05  # chance per calm observation


PIPELINE_PROFILES: dict[str, PipelineProfile] = {
    "orders_pipeline": PipelineProfile(baseline_stress=0.18, incident_probability=0.05),
    "payments_pipeline": PipelineProfile(baseline_stress=0.14, incident_probability=0.04),
    "clickstream_pipeline": PipelineProfile(baseline_stress=0.24, incident_probability=0.06),
}
DEFAULT_PROFILE = PipelineProfile()


@dataclass(frozen=True)
class MetricReadings:
    """The five metric fields of one observation, in telemetry API names."""

    cpu_utilization: float
    memory_utilization: float
    kafka_lag: int
    retry_count: int
    processing_time_seconds: float


@dataclass(frozen=True)
class TelemetrySample:
    """One simulated observation, named exactly as `TelemetryCreate` expects."""

    pipeline_id: str
    timestamp: datetime
    cpu_utilization: float
    memory_utilization: float
    kafka_lag: int
    retry_count: int
    processing_time_seconds: float
    task_failures: int
    pipeline_status: PipelineStatus

    def to_payload(self) -> dict[str, Any]:
        """The JSON body for POST /api/v1/telemetry."""
        return {
            "pipeline_id": self.pipeline_id,
            "timestamp": self.timestamp.isoformat(),
            "cpu_utilization": self.cpu_utilization,
            "memory_utilization": self.memory_utilization,
            "kafka_lag": self.kafka_lag,
            "retry_count": self.retry_count,
            "processing_time_seconds": self.processing_time_seconds,
            "task_failures": self.task_failures,
            "pipeline_status": self.pipeline_status.value,
        }


def readings_for_stress(stress: float, rng: np.random.Generator) -> MetricReadings:
    """Map a latent stress level in [0, 1] to the five metric readings.

    MIRROR of `_generate_rows` and the rounding in `generate_dataset` in
    ml/training/generate_dataset.py, with stress in the role of that
    module's latent "risk". Using the same formulas keeps simulated
    readings inside the distribution the Phase 3 model was trained on.

    That module is deliberately neither imported nor modified: its
    formulas live inline in a private function that existing tests pin,
    and the trained model's provenance depends on it. If its formulas
    change, the distribution test in tests/test_telemetry_simulator.py
    fails, flagging this mirror for update.

    Names follow the telemetry API (`cpu_utilization`, not `cpu_usage`).
    Mapping them onto the ML request belongs to the prediction flow.
    """
    s = min(1.0, max(0.0, float(stress)))

    cpu = min(100.0, max(0.0, 15 + 75 * s + float(rng.normal(0, 9))))
    memory = min(100.0, max(0.0, 18 + 72 * s + float(rng.normal(0, 9))))
    lag = max(0.0, 40 + 4200 * s**2 + float(rng.normal(0, 250)))
    retries = int(rng.poisson(max(0.0, 0.2 + 6.5 * s)))
    processing = max(1.0, 35 + 480 * s + float(rng.normal(0, 40)))

    return MetricReadings(
        cpu_utilization=round(cpu, 2),
        memory_utilization=round(memory, 2),
        kafka_lag=int(round(lag)),
        retry_count=retries,
        processing_time_seconds=round(processing, 2),
    )


def task_failures_for(phase: EpisodePhase, stress: float, rng: np.random.Generator) -> int:
    """Failed tasks in one observation, driven by the episode phase.

    Rare while calm, more frequent while degrading or recovering, and at
    least one during an incident, so a `failed` status always comes with
    a failed task.
    """
    if phase is EpisodePhase.INCIDENT:
        return 1 + int(rng.poisson(1.0 + 3.0 * stress))
    if phase is EpisodePhase.CALM:
        return int(rng.poisson(0.02 + 0.2 * stress))
    return int(rng.poisson(0.3 + 1.5 * stress))


def utc_now() -> datetime:
    """The current time as a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def normalise_pipeline_ids(pipeline_ids: Sequence[str]) -> tuple[str, ...]:
    """Strip, validate, and de-duplicate pipeline IDs, keeping their order."""
    ids: list[str] = []
    for raw in pipeline_ids:
        pipeline_id = raw.strip()
        if not pipeline_id:
            raise ValueError("pipeline IDs must not be blank")
        if len(pipeline_id) > MAX_PIPELINE_ID_LENGTH:
            raise ValueError(
                f"pipeline ID {pipeline_id[:40]!r}... exceeds {MAX_PIPELINE_ID_LENGTH} characters"
            )
        if pipeline_id not in ids:
            ids.append(pipeline_id)
    if not ids:
        raise ValueError("at least one pipeline ID is required")
    return tuple(ids)


@dataclass
class _PipelineState:
    """Mutable health state of one simulated pipeline."""

    profile: PipelineProfile
    rng: np.random.Generator
    stress: float
    phase: EpisodePhase = EpisodePhase.CALM
    phase_step: int = 0
    phase_length: int = 0
    phase_from: float = 0.0
    phase_to: float = 0.0
    last_timestamp: datetime | None = None


class TelemetrySimulator:
    """Generates realistic telemetry sequences for a few simulated pipelines.

    With a seed, each pipeline's sequence is reproducible and independent
    of which other pipelines are simulated alongside it: every pipeline
    draws from its own generator, seeded from the seed and the pipeline ID.
    """

    def __init__(
        self,
        pipeline_ids: Sequence[str] = DEFAULT_PIPELINES,
        seed: int | None = None,
    ) -> None:
        if seed is not None and seed < 0:
            raise ValueError("seed must be a non-negative integer")
        self._order = normalise_pipeline_ids(pipeline_ids)
        self._states = {pid: self._initial_state(pid, seed) for pid in self._order}
        self._cursor = 0

    @property
    def pipeline_ids(self) -> tuple[str, ...]:
        return self._order

    def phase(self, pipeline_id: str) -> EpisodePhase:
        """The pipeline's current episode phase (read-only view)."""
        return self._state(pipeline_id).phase

    def stress(self, pipeline_id: str) -> float:
        """The pipeline's current latent stress level (read-only view)."""
        return self._state(pipeline_id).stress

    def next_sample(self, pipeline_id: str, observed_at: datetime) -> TelemetrySample:
        """Advance one pipeline by one observation and return it.

        `observed_at` must be timezone-aware; it is converted to UTC. If it
        does not move forward relative to this pipeline's previous
        observation, it is nudged so timestamps stay strictly increasing.
        """
        state = self._state(pipeline_id)
        timestamp = _strictly_after(_as_utc(observed_at), state.last_timestamp)

        self._advance(state)
        readings = readings_for_stress(state.stress, state.rng)
        failures = task_failures_for(state.phase, state.stress, state.rng)
        state.last_timestamp = timestamp

        return TelemetrySample(
            pipeline_id=pipeline_id,
            timestamp=timestamp,
            cpu_utilization=readings.cpu_utilization,
            memory_utilization=readings.memory_utilization,
            kafka_lag=readings.kafka_lag,
            retry_count=readings.retry_count,
            processing_time_seconds=readings.processing_time_seconds,
            task_failures=failures,
            pipeline_status=PHASE_STATUS[state.phase],
        )

    def next_round_robin(self, observed_at: datetime) -> TelemetrySample:
        """Produce the next observation, cycling through the pipelines in order."""
        pipeline_id = self._order[self._cursor % len(self._order)]
        self._cursor += 1
        return self.next_sample(pipeline_id, observed_at)

    def generate(self, count: int, start: datetime, step: timedelta) -> list[TelemetrySample]:
        """Produce `count` observations round-robin on a synthetic clock.

        Observation i is stamped `start + i * step`, so the result depends
        only on the seed and arguments. Used by tests and reproducible demos.
        """
        if count < 0:
            raise ValueError("count must not be negative")
        if step <= timedelta(0):
            raise ValueError("step must be positive")
        return [self.next_round_robin(start + index * step) for index in range(count)]

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _state(self, pipeline_id: str) -> _PipelineState:
        try:
            return self._states[pipeline_id]
        except KeyError:
            raise ValueError(f"unknown pipeline {pipeline_id!r}") from None

    @staticmethod
    def _initial_state(pipeline_id: str, seed: int | None) -> _PipelineState:
        profile = PIPELINE_PROFILES.get(pipeline_id, DEFAULT_PROFILE)
        # zlib.crc32 is stable across processes; Python's str hash is not.
        entropy = None if seed is None else [seed, zlib.crc32(pipeline_id.encode("utf-8"))]
        return _PipelineState(
            profile=profile,
            rng=np.random.default_rng(entropy),
            stress=profile.baseline_stress,
        )

    def _advance(self, state: _PipelineState) -> None:
        """Move one observation forward in the pipeline's health cycle."""
        if state.phase is EpisodePhase.CALM:
            if state.rng.random() < state.profile.incident_probability:
                peak = float(state.rng.uniform(*INCIDENT_PEAK_RANGE))
                self._begin(state, EpisodePhase.RAMP_UP, RAMP_UP_STEPS, target=peak)
            else:
                self._drift_calm(state)
                return
        elif state.phase_step >= state.phase_length:
            if state.phase is EpisodePhase.RAMP_UP:
                self._begin(state, EpisodePhase.INCIDENT, INCIDENT_STEPS, target=state.phase_to)
            elif state.phase is EpisodePhase.INCIDENT:
                self._begin(
                    state,
                    EpisodePhase.RECOVERY,
                    RECOVERY_STEPS,
                    target=state.profile.baseline_stress,
                )
            else:
                state.phase = EpisodePhase.CALM
                self._drift_calm(state)
                return

        state.phase_step += 1
        if state.phase is EpisodePhase.INCIDENT:
            noisy = state.phase_to + float(state.rng.normal(0, INCIDENT_NOISE))
            state.stress = _clip(noisy, 0.0, 1.0)
        else:
            fraction = state.phase_step / state.phase_length
            planned = state.phase_from + (state.phase_to - state.phase_from) * fraction
            noisy = planned + float(state.rng.normal(0, EPISODE_NOISE))
            state.stress = _clip(noisy, 0.0, 1.0)

    @staticmethod
    def _begin(
        state: _PipelineState,
        phase: EpisodePhase,
        length_range: tuple[int, int],
        target: float,
    ) -> None:
        state.phase = phase
        state.phase_step = 0
        state.phase_length = int(state.rng.integers(length_range[0], length_range[1] + 1))
        state.phase_from = state.stress
        state.phase_to = target

    @staticmethod
    def _drift_calm(state: _PipelineState) -> None:
        pull = CALM_REVERSION * (state.profile.baseline_stress - state.stress)
        noisy = state.stress + pull + float(state.rng.normal(0, CALM_NOISE))
        state.stress = _clip(noisy, *CALM_STRESS_RANGE)


def _clip(value: float, low: float, high: float) -> float:
    return min(high, max(low, value))


def _as_utc(observed_at: datetime) -> datetime:
    if observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise ValueError("observed_at must be timezone-aware; naive datetimes are not accepted")
    return observed_at.astimezone(timezone.utc)


def _strictly_after(timestamp: datetime, previous: datetime | None) -> datetime:
    if previous is not None and timestamp <= previous:
        return previous + MIN_TIMESTAMP_STEP
    return timestamp
