"""Telemetry simulator (Phase 6.1).

An external telemetry producer for development and demos. It generates
realistic observations for a few simulated pipelines and sends them to
the backend through the existing POST /api/v1/telemetry endpoint, the
same way a monitoring agent would. It never writes to the database
directly and never scores telemetry.

Run it as a separate process, from the backend directory:

    poetry run python -m app.simulation --count 20

It is never started by the FastAPI application or by the test suite.
Only the pure generator is exported here; the HTTP runner lives in
`__main__` so importing this package has no side effects.
"""

from app.simulation.telemetry_simulator import (
    DEFAULT_PIPELINES,
    EpisodePhase,
    TelemetrySample,
    TelemetrySimulator,
)

__all__ = ["DEFAULT_PIPELINES", "EpisodePhase", "TelemetrySample", "TelemetrySimulator"]
