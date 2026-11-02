"""
Run the telemetry simulator as a separate process:

    cd backend
    poetry run python -m app.simulation --count 20

Each simulated observation is sent to the backend's existing
POST /api/v1/telemetry endpoint, so it goes through the same validation
and storage as any other telemetry. This process never touches the
database and never scores telemetry. It is a development and demo
producer, not a connection to a real data pipeline or Kafka broker.

--count N sends exactly N records and then exits. Each record is sent
once, retried up to --retries times on connection errors and HTTP 5xx with
exponential backoff, and dropped (logged and counted) if it still fails. A
record whose response does not arrive within --timeout (a read timeout) is
not resent: the backend may already have stored it, and resending would
store it twice. A bounded run therefore always ends, even if the backend is
down. Without --count the simulator runs until interrupted with Ctrl+C.

Exit status is 0 when every record was accepted and 1 otherwise.
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

import httpx

from app.simulation.telemetry_simulator import (
    DEFAULT_PIPELINES,
    TelemetrySample,
    TelemetrySimulator,
    normalise_pipeline_ids,
    utc_now,
)

logger = logging.getLogger("aegisflow.simulator")

DEFAULT_API_URL = "http://127.0.0.1:8000"
TELEMETRY_PATH = "/api/v1/telemetry"
DEFAULT_INTERVAL_SECONDS = 2.0
DEFAULT_RETRIES = 3
# Longer than the backend's LLM timeout (30 s by default): a HIGH-risk record
# is answered only after its automatic root-cause analysis.
DEFAULT_TIMEOUT_SECONDS = 60.0
BACKOFF_BASE_SECONDS = 0.5
BACKOFF_MAX_SECONDS = 8.0

Sleep = Callable[[float], None]
Clock = Callable[[], datetime]


@dataclass(frozen=True)
class SimulatorConfig:
    """Everything the runner needs, as parsed from the command line."""

    api_url: str = DEFAULT_API_URL
    pipelines: tuple[str, ...] = DEFAULT_PIPELINES
    interval: float = DEFAULT_INTERVAL_SECONDS
    seed: int | None = None
    count: int | None = None
    retries: int = DEFAULT_RETRIES
    timeout: float = DEFAULT_TIMEOUT_SECONDS


@dataclass
class RunSummary:
    """Outcome of a run. `attempted` counts records whose sending finished."""

    attempted: int = 0
    accepted: int = 0
    failed: int = 0
    interrupted: bool = False


def backoff_delay(retry_number: int) -> float:
    """Seconds to wait before retry N (1-based): 0.5, 1, 2, 4, then 8 at most."""
    return min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * 2 ** (retry_number - 1))


def post_with_retry(
    client: httpx.Client,
    sample: TelemetrySample,
    *,
    retries: int,
    sleep: Sleep,
) -> bool:
    """POST one sample. Returns True if the backend accepted it.

    Connection errors and 5xx responses are retried up to `retries` times
    with exponential backoff. A 4xx response means the backend rejected the
    record itself, so it is not retried. Either way, the attempts for one
    record are bounded.

    A read timeout is not retried either. The request reached the backend
    but no response arrived in time, so the record may well have been
    stored; resending it could store it twice, with a second prediction,
    alert update, and root-cause analysis. It is logged and counted as not
    accepted, without claiming the backend failed to store it.
    """
    payload = sample.to_payload()
    label = f"{sample.pipeline_id} [{sample.pipeline_status.value}]"
    attempts = retries + 1

    for attempt in range(1, attempts + 1):
        try:
            response = client.post(TELEMETRY_PATH, json=payload)
        except httpx.ReadTimeout as exc:
            # Must come before RequestError, of which ReadTimeout is a subclass.
            logger.error(
                "no response for %s within the timeout (%s: %s); the backend may "
                "already have stored it, so it is not resent",
                label,
                type(exc).__name__,
                exc,
            )
            return False
        except httpx.RequestError as exc:
            reason = f"{type(exc).__name__}: {exc}"
        else:
            if response.is_success:
                logger.info(
                    "accepted %s cpu=%.1f%% mem=%.1f%% lag=%d retries=%d "
                    "processing=%.1fs failures=%d (id %s)",
                    label,
                    sample.cpu_utilization,
                    sample.memory_utilization,
                    sample.kafka_lag,
                    sample.retry_count,
                    sample.processing_time_seconds,
                    sample.task_failures,
                    _record_id(response),
                )
                return True
            if response.status_code < 500:
                logger.error(
                    "rejected %s: HTTP %d %s (not retried)",
                    label,
                    response.status_code,
                    response.text[:300],
                )
                return False
            reason = f"HTTP {response.status_code}"

        if attempt < attempts:
            delay = backoff_delay(attempt)
            logger.warning(
                "attempt %d/%d for %s failed (%s); retrying in %.1fs",
                attempt,
                attempts,
                label,
                reason,
                delay,
            )
            sleep(delay)
        else:
            logger.error("giving up on %s after %d attempt(s): %s", label, attempts, reason)

    return False


def run_simulator(
    config: SimulatorConfig,
    *,
    client: httpx.Client | None = None,
    simulator: TelemetrySimulator | None = None,
    sleep: Sleep = time.sleep,
    clock: Clock = utc_now,
) -> RunSummary:
    """Generate and send telemetry until `config.count` is reached or interrupted.

    `client`, `sleep`, and `clock` can be injected for testing. A client
    passed in is used as-is and left open; one created here is closed.
    """
    generator = simulator or TelemetrySimulator(config.pipelines, seed=config.seed)
    owns_client = client is None
    http = client or httpx.Client(base_url=config.api_url, timeout=config.timeout)
    summary = RunSummary()

    logger.info(
        "Telemetry simulator posting to %s%s for %s (interval %.1fs, seed %s, %s)",
        config.api_url,
        TELEMETRY_PATH,
        ", ".join(generator.pipeline_ids),
        config.interval,
        "random" if config.seed is None else config.seed,
        "until interrupted" if config.count is None else f"{config.count} records",
    )

    try:
        while config.count is None or summary.attempted < config.count:
            sample = generator.next_round_robin(clock())
            accepted = post_with_retry(http, sample, retries=config.retries, sleep=sleep)
            summary.attempted += 1
            if accepted:
                summary.accepted += 1
            else:
                summary.failed += 1

            if config.count is None or summary.attempted < config.count:
                sleep(config.interval)
    except KeyboardInterrupt:
        summary.interrupted = True
        logger.info("Interrupted; stopping.")
    finally:
        if owns_client:
            http.close()

    logger.info(
        "Simulator stopped: %d attempted, %d accepted, %d failed.",
        summary.attempted,
        summary.accepted,
        summary.failed,
    )
    return summary


def parse_args(argv: Sequence[str] | None = None) -> SimulatorConfig:
    parser = argparse.ArgumentParser(
        prog="python -m app.simulation",
        description=(
            "Development/demo telemetry producer. Sends simulated pipeline telemetry to "
            "the backend's POST /api/v1/telemetry endpoint."
        ),
    )
    parser.add_argument(
        "--api-url",
        default=DEFAULT_API_URL,
        help=f"Backend base URL (default: {DEFAULT_API_URL}).",
    )
    parser.add_argument(
        "--pipelines",
        nargs="+",
        default=list(DEFAULT_PIPELINES),
        metavar="PIPELINE_ID",
        help=f"Pipelines to simulate (default: {' '.join(DEFAULT_PIPELINES)}).",
    )
    parser.add_argument(
        "--interval",
        type=_non_negative_float,
        default=DEFAULT_INTERVAL_SECONDS,
        help=f"Seconds between records (default: {DEFAULT_INTERVAL_SECONDS}).",
    )
    parser.add_argument(
        "--seed",
        type=_non_negative_int,
        default=None,
        help="Seed for a reproducible sequence of readings (default: random).",
    )
    parser.add_argument(
        "--count",
        type=_positive_int,
        default=None,
        help="Send this many records, then exit (default: run until Ctrl+C).",
    )
    parser.add_argument(
        "--retries",
        type=_non_negative_int,
        default=DEFAULT_RETRIES,
        help=(
            "Retries per record on connection errors and HTTP 5xx; a read timeout is "
            f"not resent (default: {DEFAULT_RETRIES})."
        ),
    )
    parser.add_argument(
        "--timeout",
        type=_positive_float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=(
            f"HTTP timeout in seconds (default: {DEFAULT_TIMEOUT_SECONDS:g}). Keep it above "
            "the backend's LLM timeout so HIGH-risk records are not cut off."
        ),
    )
    args = parser.parse_args(argv)

    api_url = args.api_url.strip().rstrip("/")
    if not api_url.startswith(("http://", "https://")):
        parser.error("--api-url must start with http:// or https://")
    try:
        pipelines = normalise_pipeline_ids(args.pipelines)
    except ValueError as exc:
        parser.error(str(exc))

    return SimulatorConfig(
        api_url=api_url,
        pipelines=pipelines,
        interval=args.interval,
        seed=args.seed,
        count=args.count,
        retries=args.retries,
        timeout=args.timeout,
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    client: httpx.Client | None = None,
    sleep: Sleep = time.sleep,
) -> int:
    config = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    # httpx logs every request at INFO, duplicating the simulator's own lines.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    summary = run_simulator(config, client=client, sleep=sleep)
    return 0 if summary.failed == 0 else 1


def _record_id(response: httpx.Response) -> object:
    try:
        return response.json().get("id", "?")
    except (ValueError, AttributeError):
        return "?"


def _non_negative_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("must be a finite number, 0 or greater")
    return value


def _positive_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("must be a finite number greater than 0")
    return value


def _non_negative_int(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or greater")
    return value


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or greater")
    return value


if __name__ == "__main__":
    sys.exit(main())
