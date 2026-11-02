"""Tests for the Phase 6.1 telemetry simulator (app/simulation/).

Nothing here needs a running backend or PostgreSQL. Generator tests are
pure; runner tests use httpx.MockTransport; the ingestion test drives the
real POST /api/v1/telemetry route through the existing SQLite-backed
`client` fixture. The simulator is only ever invoked explicitly by a test;
it never starts on its own.
"""

from __future__ import annotations

import ast
import itertools
import json
import logging
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import numpy as np
import pytest

from app.schemas.telemetry import PipelineStatus, TelemetryCreate
from app.simulation import DEFAULT_PIPELINES, EpisodePhase, TelemetrySample, TelemetrySimulator
from app.simulation.__main__ import (
    DEFAULT_TIMEOUT_SECONDS,
    TELEMETRY_PATH,
    RunSummary,
    SimulatorConfig,
    backoff_delay,
    main,
    parse_args,
    run_simulator,
)
from app.simulation.telemetry_simulator import (
    CALM_STRESS_RANGE,
    INCIDENT_PEAK_RANGE,
    readings_for_stress,
)
from ml.training.generate_dataset import generate_dataset

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

START = datetime(2026, 10, 6, 9, 0, tzinfo=timezone.utc)
STEP = timedelta(seconds=5)
BACKEND_DIR = Path(__file__).resolve().parents[1]
SIMULATION_DIR = BACKEND_DIR / "app" / "simulation"

RUNNING = PipelineStatus.RUNNING
WARNING = PipelineStatus.WARNING
FAILED = PipelineStatus.FAILED

API_FIELDS = set(TelemetryCreate.model_fields)
ML_VOCABULARY = {"cpu_usage", "memory_usage", "processing_time"}

# Telemetry API name -> column name in the Phase 3 training data. Used only
# to compare distributions; the simulator itself never uses the ML names.
TRAINING_COLUMNS = {
    "cpu_utilization": "cpu_usage",
    "memory_utilization": "memory_usage",
    "kafka_lag": "kafka_lag",
    "retry_count": "retry_count",
    "processing_time_seconds": "processing_time",
}


def _generate(count: int = 300, seed: int = 7) -> list[TelemetrySample]:
    return TelemetrySimulator(DEFAULT_PIPELINES, seed=seed).generate(count, START, STEP)


def _readings(sample: TelemetrySample) -> tuple[object, ...]:
    """Everything except pipeline ID and timestamp."""
    payload = sample.to_payload()
    return tuple(v for k, v in payload.items() if k not in ("pipeline_id", "timestamp"))


def _mock_client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://simulator.test")


def _accepting(captured: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(201, json={"id": len(captured)})

    return handler


def _refusing(captured: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        raise httpx.ConnectError("connection refused", request=request)

    return handler


def _parse_utc(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    # SQLite (the test database) drops the UTC offset; PostgreSQL keeps it.
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Generator: schema, determinism, timestamps, ranges
# ---------------------------------------------------------------------------


def test_every_generated_record_validates_against_telemetry_create() -> None:
    for sample in _generate(600):
        record = TelemetryCreate.model_validate_json(json.dumps(sample.to_payload()))
        assert record.pipeline_id == sample.pipeline_id
        assert record.pipeline_status == sample.pipeline_status
        assert record.timestamp == sample.timestamp


def test_fixed_seed_is_deterministic() -> None:
    first = [s.to_payload() for s in _generate(300, seed=11)]
    second = [s.to_payload() for s in _generate(300, seed=11)]
    other = [s.to_payload() for s in _generate(300, seed=12)]

    assert first == second
    assert first != other


def test_pipeline_sequence_does_not_depend_on_other_pipelines() -> None:
    together = [_readings(s) for s in _generate(300, seed=11) if s.pipeline_id == "orders_pipeline"]
    alone = [
        _readings(s)
        for s in TelemetrySimulator(["orders_pipeline"], seed=11).generate(100, START, STEP)
    ]
    assert together == alone


def test_timestamps_are_timezone_aware_utc() -> None:
    for sample in _generate(120):
        assert sample.timestamp.tzinfo is not None
        assert sample.timestamp.utcoffset() == timedelta(0)
        assert datetime.fromisoformat(sample.to_payload()["timestamp"]).utcoffset() == timedelta(0)


def test_naive_datetimes_are_rejected() -> None:
    simulator = TelemetrySimulator(seed=1)
    with pytest.raises(ValueError):
        simulator.next_sample("orders_pipeline", datetime(2026, 10, 6, 9, 0))


def test_non_utc_clock_is_converted_to_utc() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    observed = datetime(2026, 10, 6, 14, 30, tzinfo=ist)
    sample = TelemetrySimulator(seed=1).next_sample("orders_pipeline", observed)
    assert sample.timestamp.utcoffset() == timedelta(0)
    assert sample.timestamp == observed


def test_timestamps_increase_per_pipeline() -> None:
    samples = _generate(450)
    for pipeline_id in DEFAULT_PIPELINES:
        stamps = [s.timestamp for s in samples if s.pipeline_id == pipeline_id]
        assert len(stamps) == 150
        assert all(earlier < later for earlier, later in itertools.pairwise(stamps))


def test_timestamps_increase_even_if_the_clock_stalls_or_goes_back() -> None:
    simulator = TelemetrySimulator(["orders_pipeline"], seed=1)
    first = simulator.next_sample("orders_pipeline", START)
    stalled = simulator.next_sample("orders_pipeline", START)
    regressed = simulator.next_sample("orders_pipeline", START - timedelta(seconds=30))
    assert first.timestamp < stalled.timestamp < regressed.timestamp


def test_generated_values_stay_within_valid_ranges() -> None:
    for sample in _generate(1500):
        assert 0 <= sample.cpu_utilization <= 100
        assert 0 <= sample.memory_utilization <= 100
        assert isinstance(sample.kafka_lag, int) and sample.kafka_lag >= 0
        assert isinstance(sample.retry_count, int) and sample.retry_count >= 0
        assert isinstance(sample.task_failures, int) and sample.task_failures >= 0
        assert sample.processing_time_seconds >= 1
        # Continuously running pipelines never report COMPLETED.
        assert sample.pipeline_status in {RUNNING, WARNING, FAILED}


def test_metric_mirror_matches_the_training_generator_distribution() -> None:
    """The mirrored formulas must reproduce the Phase 3 training distribution.

    Both sides draw the latent risk from Beta(2, 3), as generate_dataset
    does. If its formulas change, this fails and flags the mirror in
    telemetry_simulator.readings_for_stress for update.
    """
    training = generate_dataset(n_samples=20_000, seed=123)
    rng = np.random.default_rng(456)
    risks = rng.beta(2.0, 3.0, size=20_000)
    simulated = [readings_for_stress(risk, rng) for risk in risks]

    for field, column in TRAINING_COLUMNS.items():
        ours = np.array([getattr(r, field) for r in simulated], dtype=float)
        theirs = training[column].to_numpy(dtype=float)
        assert abs(ours.mean() - theirs.mean()) <= 0.05 * theirs.mean(), field
        assert abs(ours.std() - theirs.std()) <= 0.06 * theirs.std(), field


def test_low_and_high_stress_stay_within_the_training_distribution() -> None:
    """Calm readings look healthy and incident readings look stressed, without
    leaving the range the model was trained on."""
    training = generate_dataset()  # the model's actual training set: 2,000 rows, seed 42
    rng = np.random.default_rng(99)
    low = [readings_for_stress(0.1, rng) for _ in range(500)]
    high = [readings_for_stress(INCIDENT_PEAK_RANGE[1], rng) for _ in range(500)]

    for field, column in TRAINING_COLUMNS.items():
        train = training[column].to_numpy(dtype=float)
        low_values = np.array([getattr(r, field) for r in low], dtype=float)
        high_values = np.array([getattr(r, field) for r in high], dtype=float)

        assert np.median(low_values) <= np.percentile(train, 50), field
        assert np.median(high_values) >= np.percentile(train, 75), field
        assert np.percentile(high_values, 95) <= train.max(), field


# ---------------------------------------------------------------------------
# Generator: episodes and statuses
# ---------------------------------------------------------------------------


def test_status_follows_the_episode_cycle() -> None:
    simulator = TelemetrySimulator(["orders_pipeline"], seed=3)
    statuses: list[PipelineStatus] = []
    for index in range(600):
        sample = simulator.next_sample("orders_pipeline", START + index * STEP)
        statuses.append(sample.pipeline_status)
        stress = simulator.stress("orders_pipeline")
        assert 0.0 <= stress <= 1.0
        if simulator.phase("orders_pipeline") is EpisodePhase.CALM:
            assert CALM_STRESS_RANGE[0] <= stress <= CALM_STRESS_RANGE[1]

    # A pipeline degrades before it fails and recovers before it is healthy:
    # never running -> failed or failed -> running directly.
    allowed = {
        (RUNNING, RUNNING),
        (RUNNING, WARNING),
        (WARNING, WARNING),
        (WARNING, FAILED),
        (WARNING, RUNNING),
        (FAILED, FAILED),
        (FAILED, WARNING),
    }
    for previous, current in itertools.pairwise(statuses):
        assert (previous, current) in allowed

    collapsed = [status for status, _ in itertools.groupby(statuses)]
    full_episode = [RUNNING, WARNING, FAILED, WARNING, RUNNING]
    assert any(
        collapsed[i : i + len(full_episode)] == full_episode for i in range(len(collapsed))
    )


def test_failed_status_always_comes_with_a_failed_task() -> None:
    failed = [s for s in _generate(1500) if s.pipeline_status is FAILED]
    assert failed
    assert all(s.task_failures >= 1 for s in failed)


def test_calm_and_incident_behaviour_both_occur() -> None:
    samples = _generate(900, seed=5)
    statuses = [s.pipeline_status for s in samples]
    share = {status: statuses.count(status) / len(statuses) for status in PipelineStatus}

    # Healthy operation dominates; incidents happen but are not constant.
    assert share[RUNNING] >= 0.35
    assert 0.02 <= share[FAILED] <= 0.35
    assert share[PipelineStatus.COMPLETED] == 0

    calm_cpu = np.median([s.cpu_utilization for s in samples if s.pipeline_status is RUNNING])
    incident_cpu = np.median([s.cpu_utilization for s in samples if s.pipeline_status is FAILED])
    assert calm_cpu < 45 < 60 < incident_cpu


# ---------------------------------------------------------------------------
# Isolation: no ML, no database
# ---------------------------------------------------------------------------

ALLOWED_IMPORTS = {
    "__future__",
    "argparse",
    "logging",
    "math",
    "sys",
    "time",
    "zlib",
    "collections.abc",
    "dataclasses",
    "datetime",
    "enum",
    "typing",
    "numpy",
    "httpx",
    "app.schemas.telemetry",
    "app.simulation.telemetry_simulator",
}


def test_simulator_source_imports_only_allowed_modules() -> None:
    for path in SIMULATION_DIR.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                assert name in ALLOWED_IMPORTS, f"{path.name} imports {name}"


def test_importing_the_simulator_loads_no_ml_or_database_code() -> None:
    forbidden = (
        "app.ml", "app.services", "app.llm", "app.rag", "app.db", "app.models",
        "app.api", "app.main", "ml", "rag", "sklearn", "joblib", "sqlalchemy",
    )  # fmt: skip
    code = (
        "import json, sys\n"
        "import app.simulation\n"
        "import app.simulation.__main__\n"
        f"forbidden = {forbidden!r}\n"
        "loaded = sorted(m for m in sys.modules\n"
        "                if any(m == f or m.startswith(f + '.') for f in forbidden))\n"
        "print(json.dumps(loaded))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == []


# ---------------------------------------------------------------------------
# Runner: HTTP behaviour
# ---------------------------------------------------------------------------


def test_http_payload_shape() -> None:
    requests: list[httpx.Request] = []
    summary = run_simulator(
        SimulatorConfig(count=6, interval=0, seed=1),
        client=_mock_client(_accepting(requests)),
        sleep=lambda _: None,
    )

    assert summary == RunSummary(attempted=6, accepted=6, failed=0)
    assert [json.loads(r.content)["pipeline_id"] for r in requests] == [*DEFAULT_PIPELINES] * 2
    for request in requests:
        assert request.method == "POST"
        assert request.url.path == TELEMETRY_PATH
        assert request.headers["content-type"] == "application/json"
        body = json.loads(request.content)
        assert set(body) == API_FIELDS
        assert not set(body) & ML_VOCABULARY
        assert datetime.fromisoformat(body["timestamp"]).utcoffset() == timedelta(0)
        assert body["pipeline_status"] in {"running", "warning", "failed"}
        for field in ("kafka_lag", "retry_count", "task_failures"):
            assert isinstance(body[field], int)


def test_connection_errors_do_not_crash_the_runner() -> None:
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    summary = run_simulator(
        SimulatorConfig(count=2, interval=0, retries=2, seed=1),
        client=_mock_client(_refusing(requests)),
        sleep=sleeps.append,
    )

    assert summary == RunSummary(attempted=2, accepted=0, failed=2)
    assert len(requests) == 2 * 3  # each record: first attempt + 2 retries
    assert sleeps == [0.5, 1.0, 0.0, 0.5, 1.0]  # backoff, interval, backoff


def test_read_timeout_is_not_resent() -> None:
    """The backend may already have stored the record: one attempt only,
    even with retries configured, and the run carries on with the next one."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(201, json={"id": len(calls)})

    sleeps: list[float] = []
    summary = run_simulator(
        SimulatorConfig(count=2, interval=0, retries=3, seed=1),
        client=_mock_client(handler),
        sleep=sleeps.append,
    )
    assert summary == RunSummary(attempted=2, accepted=1, failed=1)
    assert len(calls) == 2
    assert calls[0].content != calls[1].content  # the second call is the next record
    assert sleeps == [0.0]  # the interval only: no backoff


def test_read_timeout_is_logged_as_an_unknown_outcome(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    caplog.set_level(logging.ERROR, logger="aegisflow.simulator")
    run_simulator(
        SimulatorConfig(count=1, interval=0, seed=1),
        client=_mock_client(handler),
        sleep=lambda _: None,
    )
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 1
    assert "ReadTimeout" in messages[0]
    assert "may already have stored it" in messages[0]
    assert "not resent" in messages[0]


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError, httpx.ConnectTimeout],
    ids=["connect-error", "connect-timeout"],
)
def test_connection_failures_are_still_retried(error: type[httpx.RequestError]) -> None:
    """The request never reached the backend, so resending it is safe. A
    ConnectTimeout is a timeout too, but not the ambiguous kind."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            raise error("could not connect", request=request)
        return httpx.Response(201, json={"id": 1})

    sleeps: list[float] = []
    summary = run_simulator(
        SimulatorConfig(count=1, interval=0, retries=3, seed=1),
        client=_mock_client(handler),
        sleep=sleeps.append,
    )
    assert summary == RunSummary(attempted=1, accepted=1, failed=0)
    assert len(calls) == 2
    assert calls[0].content == calls[1].content  # the same record, resent
    assert sleeps == [0.5]


def test_server_errors_are_retried_with_backoff() -> None:
    responses = iter([503, 502, 201])
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(next(responses), json={"id": 1})

    sleeps: list[float] = []
    summary = run_simulator(
        SimulatorConfig(count=1, interval=0, retries=3, seed=1),
        client=_mock_client(handler),
        sleep=sleeps.append,
    )
    assert summary == RunSummary(attempted=1, accepted=1, failed=0)
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]


def test_persistent_server_errors_give_up_after_bounded_retries() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(500, json={"detail": "Internal Server Error"})

    sleeps: list[float] = []
    summary = run_simulator(
        SimulatorConfig(count=2, interval=0, retries=3, seed=1),
        client=_mock_client(handler),
        sleep=sleeps.append,
    )
    assert summary == RunSummary(attempted=2, accepted=0, failed=2)
    assert len(calls) == 2 * 4
    assert sleeps == [0.5, 1.0, 2.0, 0.0, 0.5, 1.0, 2.0]


def test_client_errors_are_not_retried() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(422, json={"detail": "invalid"})

    sleeps: list[float] = []
    summary = run_simulator(
        SimulatorConfig(count=3, interval=0, retries=3, seed=1),
        client=_mock_client(handler),
        sleep=sleeps.append,
    )
    assert summary == RunSummary(attempted=3, accepted=0, failed=3)
    assert len(calls) == 3
    assert sleeps == [0.0, 0.0]  # interval only, no backoff


def test_backoff_grows_and_is_capped() -> None:
    assert [backoff_delay(n) for n in range(1, 7)] == [0.5, 1.0, 2.0, 4.0, 8.0, 8.0]


# ---------------------------------------------------------------------------
# Runner: --count, interruption, CLI
# ---------------------------------------------------------------------------


def test_count_stops_after_exactly_that_many_records() -> None:
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    summary = run_simulator(
        SimulatorConfig(count=5, seed=1),
        client=_mock_client(_accepting(requests)),
        sleep=sleeps.append,
    )
    assert summary == RunSummary(attempted=5, accepted=5, failed=0)
    assert len(requests) == 5
    assert sleeps == [2.0] * 4  # default interval between records, none after the last


def test_count_includes_records_that_failed() -> None:
    """--count bounds attempted records, so a run ends even if the backend is down."""
    requests: list[httpx.Request] = []
    summary = run_simulator(
        SimulatorConfig(count=3, interval=0, retries=0, seed=1),
        client=_mock_client(_refusing(requests)),
        sleep=lambda _: None,
    )
    assert summary == RunSummary(attempted=3, accepted=0, failed=3)
    assert len(requests) == 3


def test_ctrl_c_stops_an_unbounded_run_cleanly() -> None:
    def interrupt(_: float) -> None:
        raise KeyboardInterrupt

    requests: list[httpx.Request] = []
    summary = run_simulator(
        SimulatorConfig(count=None, interval=1.0, seed=1),
        client=_mock_client(_accepting(requests)),
        sleep=interrupt,
    )
    assert summary == RunSummary(attempted=1, accepted=1, failed=0, interrupted=True)


def test_main_exit_status_is_1_after_a_read_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    assert main(["--count", "1", "--interval", "0"], client=_mock_client(handler)) == 1


def test_main_exit_status_reflects_failures() -> None:
    ok = main(["--count", "2", "--interval", "0"], client=_mock_client(_accepting([])))
    failing = main(
        ["--count", "2", "--interval", "0", "--retries", "0"],
        client=_mock_client(_refusing([])),
    )
    assert ok == 0
    assert failing == 1


def test_parse_args_defaults() -> None:
    config = parse_args([])
    assert config == SimulatorConfig()
    assert config.api_url == "http://127.0.0.1:8000"
    assert "orders_pipeline" in config.pipelines
    assert config.count is None
    assert config.seed is None


def test_default_timeout_is_60_seconds() -> None:
    """Longer than the backend's 30-second LLM timeout, so a HIGH-risk record
    is not cut off while its root-cause analysis runs."""
    assert DEFAULT_TIMEOUT_SECONDS == 60.0
    assert SimulatorConfig().timeout == 60.0
    assert parse_args([]).timeout == 60.0


def test_timeout_reaches_the_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """The client the simulator creates uses the default, or --timeout."""
    created: list[httpx.Client] = []
    real_client = httpx.Client

    def make_client(**kwargs: object) -> httpx.Client:
        client = real_client(transport=httpx.MockTransport(_accepting([])), **kwargs)
        created.append(client)
        return client

    monkeypatch.setattr(httpx, "Client", make_client)
    run_simulator(SimulatorConfig(count=1, interval=0, seed=1), sleep=lambda _: None)
    run_simulator(parse_args(["--count", "1", "--timeout", "12.5"]), sleep=lambda _: None)
    assert [client.timeout.read for client in created] == [60.0, 12.5]


def test_parse_args_timeout_and_retries_override_the_defaults() -> None:
    config = parse_args(["--timeout", "15.5", "--retries", "5"])
    assert (config.timeout, config.retries) == (15.5, 5)


def test_parse_args_custom_values() -> None:
    config = parse_args(
        [
            "--api-url", "http://localhost:9000/",
            "--pipelines", "orders_pipeline", "orders_pipeline", "billing_pipeline",
            "--interval", "0.5",
            "--seed", "7",
            "--count", "20",
        ]
    )  # fmt: skip
    assert config.api_url == "http://localhost:9000"
    assert config.pipelines == ("orders_pipeline", "billing_pipeline")
    assert (config.interval, config.seed, config.count) == (0.5, 7, 20)


@pytest.mark.parametrize(
    "argv",
    [
        ["--count", "0"],
        ["--interval", "-1"],
        ["--interval", "nan"],
        ["--seed", "-3"],
        ["--api-url", "localhost:8000"],
        ["--pipelines", " "],
        ["--timeout", "0"],
        ["--timeout", "-5"],
        ["--timeout", "nan"],
        ["--timeout", "inf"],
        ["--timeout", "soon"],
    ],
)
def test_parse_args_rejects_invalid_values(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        parse_args(argv)


# ---------------------------------------------------------------------------
# Integration with the existing ingestion endpoint
# ---------------------------------------------------------------------------


def test_generated_records_are_accepted_by_existing_ingestion(client: TestClient) -> None:
    """Drive the real POST /api/v1/telemetry route (SQLite test database)."""
    times = iter([START + index * STEP for index in range(6)])
    config = SimulatorConfig(pipelines=("orders_pipeline",), count=6, interval=0, seed=21)

    summary = run_simulator(config, client=client, sleep=lambda _: None, clock=lambda: next(times))
    assert summary == RunSummary(attempted=6, accepted=6, failed=0)

    expected = TelemetrySimulator(["orders_pipeline"], seed=21).generate(6, START, STEP)
    response = client.get("/api/v1/telemetry/orders_pipeline/recent", params={"limit": 10})
    assert response.status_code == 200
    stored = response.json()
    assert len(stored) == 6

    # The API returns newest first.
    for record, sample in zip(stored, reversed(expected), strict=True):
        assert _parse_utc(record["timestamp"]) == sample.timestamp
        assert record["pipeline_status"] == sample.pipeline_status.value
        assert record["cpu_utilization"] == sample.cpu_utilization
        assert record["memory_utilization"] == sample.memory_utilization
        assert record["kafka_lag"] == sample.kafka_lag
        assert record["retry_count"] == sample.retry_count
        assert record["processing_time_seconds"] == sample.processing_time_seconds
        assert record["task_failures"] == sample.task_failures
