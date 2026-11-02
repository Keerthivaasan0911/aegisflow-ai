"""Read-only evidence snapshot for the operations Copilot (Phase 7).

Collects a bounded picture of one pipeline from stored records, using the
existing read services only: recent telemetry with its stored predictions,
the pipeline's active and recently resolved alerts, and its latest stored
root-cause analysis. Nothing is predicted, analysed or written here.

Everything is copied into frozen plain-value objects while the database
transaction is open, and the transaction is then ended, so no ORM object can
lazy-load later and no connection is held while the Copilot waits on RAG or
the language model.

Evidence IDs are grounded in stored rows:
  telemetry:<telemetry id>    prediction:<prediction id>
  alert:<alert id>            rca:<telemetry id it explains>
(an analysis is keyed by its telemetry record, of which it has exactly one).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.schemas.alert import AlertStatusFilter
from app.schemas.copilot import EvidenceFact, EvidenceItem, PredictionTrend, RiskSnapshot
from app.services import alert_service, telemetry_service

MAX_ACTIVE_ALERTS = 2  # at most one is active per pipeline; one spare for safety
MAX_RESOLVED_ALERTS = 3
TREND_MIN_PREDICTIONS = 4
TREND_STABLE_MARGIN = 0.05
RISK_LEVELS = ("LOW", "MEDIUM", "HIGH")


@dataclass(frozen=True)
class ObservationSnapshot:
    telemetry_id: int
    observed_at: datetime
    cpu_utilization: float
    memory_utilization: float
    kafka_lag: int
    retry_count: int
    processing_time_seconds: float
    task_failures: int
    pipeline_status: str
    prediction_id: int | None
    failure_probability: float | None
    risk_level: str | None
    failure_prediction: bool | None

    @property
    def ref(self) -> str:
        return f"telemetry:{self.telemetry_id}"

    @property
    def prediction_ref(self) -> str | None:
        return None if self.prediction_id is None else f"prediction:{self.prediction_id}"


@dataclass(frozen=True)
class AlertSnapshot:
    alert_id: int
    status: str
    opened_at: datetime
    last_seen_at: datetime
    high_observation_count: int
    peak_failure_probability: float
    latest_failure_probability: float
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    resolution: str | None

    @property
    def ref(self) -> str:
        return f"alert:{self.alert_id}"


@dataclass(frozen=True)
class RcaSnapshot:
    telemetry_id: int
    observed_at: datetime
    created_at: datetime
    root_cause: str
    explanation: str
    evidence: tuple[str, ...]
    recommended_actions: tuple[str, ...]
    llm_provider: str
    prompt_version: str

    @property
    def ref(self) -> str:
        return f"rca:{self.telemetry_id}"


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _metrics(o: ObservationSnapshot) -> str:
    return (
        f"cpu {o.cpu_utilization}%, memory {o.memory_utilization}%, kafka lag {o.kafka_lag}, "
        f"retries {o.retry_count}, processing {o.processing_time_seconds}s, "
        f"task failures {o.task_failures}, status {o.pipeline_status}"
    )


@dataclass(frozen=True)
class EvidenceSnapshot:
    """A pipeline's stored evidence, as plain values. Observations are newest first."""

    pipeline_id: str
    observation_window: int
    observations: tuple[ObservationSnapshot, ...]
    active_alerts: tuple[AlertSnapshot, ...]
    resolved_alerts: tuple[AlertSnapshot, ...]
    latest_rca: RcaSnapshot | None

    @property
    def has_telemetry(self) -> bool:
        return bool(self.observations)

    def risk_snapshot(self) -> RiskSnapshot | None:
        """The latest observation's stored prediction, or None if it has none."""
        if not self.observations or self.observations[0].prediction_id is None:
            return None
        latest = self.observations[0]
        return RiskSnapshot(
            telemetry_id=latest.ref,
            prediction_id=latest.prediction_ref or "",
            observed_at=latest.observed_at,
            failure_probability=latest.failure_probability or 0.0,
            risk_level=latest.risk_level,  # type: ignore[arg-type]
            failure_prediction=bool(latest.failure_prediction),
        )

    def trend(self) -> PredictionTrend:
        """Compare mean stored failure probability, earlier half vs later half."""
        predicted = [o for o in reversed(self.observations) if o.prediction_id is not None]
        counts = {
            level: sum(1 for o in predicted if o.risk_level == level) for level in RISK_LEVELS
        }
        earliest = self.observations[-1].observed_at if self.observations else None
        latest = self.observations[0].observed_at if self.observations else None

        if len(predicted) < TREND_MIN_PREDICTIONS:
            direction = "insufficient_data"
            basis = (
                f"Only {len(predicted)} stored prediction(s) in the window; at least "
                f"{TREND_MIN_PREDICTIONS} are needed to describe a trend."
            )
        else:
            half = len(predicted) // 2
            earlier = sum(o.failure_probability or 0.0 for o in predicted[:half]) / half
            later = sum(o.failure_probability or 0.0 for o in predicted[-half:]) / half
            change = later - earlier
            if abs(change) < TREND_STABLE_MARGIN:
                direction = "stable"
            elif change > 0:
                direction = "worsening"
            else:
                direction = "improving"
            basis = (
                f"Mean stored failure probability {later:.2f} over the latest {half} "
                f"prediction(s) vs {earlier:.2f} over the earliest {half}; changes under "
                f"{TREND_STABLE_MARGIN} count as stable."
            )

        return PredictionTrend(
            observation_count=len(self.observations),
            prediction_count=len(predicted),
            risk_counts=counts,
            earliest_observed_at=earliest,
            latest_observed_at=latest,
            direction=direction,  # type: ignore[arg-type]
            basis=basis,
        )

    def limitations(self) -> list[str]:
        """What the stored evidence cannot tell the operator."""
        if not self.observations:
            return [
                f"No telemetry is stored for pipeline '{self.pipeline_id}', so there is "
                "nothing to analyse."
            ]
        notes: list[str] = []
        latest = self.observations[0]
        if latest.prediction_id is None:
            notes.append(
                f"The latest observation ({latest.ref}) has no stored ML prediction, so no "
                "current risk is shown."
            )
        missing = sum(1 for o in self.observations if o.prediction_id is None)
        if missing:
            notes.append(
                f"{missing} of the {len(self.observations)} observations in the window have "
                "no stored prediction."
            )
        if self.trend().direction == "insufficient_data":
            notes.append("There are not enough stored predictions to describe a trend.")
        if self.latest_rca is None:
            notes.append(
                "No root-cause analysis is stored for this pipeline; analyses are created "
                "only for HIGH-risk observations."
            )
        elif self.latest_rca.telemetry_id != latest.telemetry_id:
            notes.append(
                f"The latest stored root-cause analysis ({self.latest_rca.ref}) explains an "
                "earlier observation, not the latest one."
            )
        return notes

    def evidence_items(self) -> list[EvidenceItem]:
        """Every stored record the answer may cite."""
        items: list[EvidenceItem] = []
        for o in self.observations:
            items.append(
                EvidenceItem(
                    id=o.ref,
                    kind="telemetry",
                    category="observed",
                    title="Telemetry observation",
                    summary=_metrics(o),
                    observed_at=o.observed_at,
                    facts=[
                        EvidenceFact(label="CPU", value=f"{o.cpu_utilization}%"),
                        EvidenceFact(label="Memory", value=f"{o.memory_utilization}%"),
                        EvidenceFact(label="Kafka lag", value=str(o.kafka_lag)),
                        EvidenceFact(label="Retries", value=str(o.retry_count)),
                        EvidenceFact(
                            label="Processing time", value=f"{o.processing_time_seconds}s"
                        ),
                        EvidenceFact(label="Task failures", value=str(o.task_failures)),
                        EvidenceFact(label="Pipeline status", value=o.pipeline_status),
                    ],
                )
            )
            if o.prediction_ref is not None:
                items.append(
                    EvidenceItem(
                        id=o.prediction_ref,
                        kind="prediction",
                        category="ml_prediction",
                        title="Stored ML prediction",
                        summary=(
                            f"risk {o.risk_level}, failure probability {o.failure_probability} "
                            f"(for {o.ref})"
                        ),
                        observed_at=o.observed_at,
                        facts=[
                            EvidenceFact(label="Risk level", value=str(o.risk_level)),
                            EvidenceFact(
                                label="Failure probability", value=str(o.failure_probability)
                            ),
                            EvidenceFact(
                                label="Predicted outcome",
                                value="failure" if o.failure_prediction else "normal",
                            ),
                            EvidenceFact(label="Telemetry", value=o.ref),
                        ],
                    )
                )
        for alert in (*self.active_alerts, *self.resolved_alerts):
            facts = [
                EvidenceFact(label="Status", value=alert.status),
                EvidenceFact(label="Opened", value=_iso(alert.opened_at) or ""),
                EvidenceFact(label="Last HIGH", value=_iso(alert.last_seen_at) or ""),
                EvidenceFact(label="HIGH observations", value=str(alert.high_observation_count)),
                EvidenceFact(label="Peak probability", value=str(alert.peak_failure_probability)),
            ]
            if alert.resolved_at is not None:
                facts.append(EvidenceFact(label="Resolved", value=_iso(alert.resolved_at) or ""))
                facts.append(EvidenceFact(label="Resolution", value=str(alert.resolution)))
            items.append(
                EvidenceItem(
                    id=alert.ref,
                    kind="alert",
                    category="observed",
                    title="Active alert" if alert.status != "resolved" else "Resolved alert",
                    summary=(
                        f"{alert.status}, {alert.high_observation_count} HIGH observation(s), "
                        f"peak probability {alert.peak_failure_probability}"
                    ),
                    observed_at=alert.opened_at,
                    facts=facts,
                )
            )
        if self.latest_rca is not None:
            rca = self.latest_rca
            items.append(
                EvidenceItem(
                    id=rca.ref,
                    kind="rca",
                    category="rca_conclusion",
                    title="Stored root-cause analysis",
                    summary=rca.root_cause,
                    observed_at=rca.observed_at,
                    facts=[
                        EvidenceFact(label="Explains", value=f"telemetry:{rca.telemetry_id}"),
                        EvidenceFact(label="Explanation", value=rca.explanation),
                        *[
                            EvidenceFact(label="Its recommended action", value=action)
                            for action in rca.recommended_actions
                        ],
                        EvidenceFact(label="Generated by", value=rca.llm_provider),
                    ],
                )
            )
        return items

    def prompt_context(self) -> dict[str, Any]:
        """The same evidence as plain JSON-friendly values, for the prompt."""
        risk = self.risk_snapshot()
        trend = self.trend()
        return {
            "risk_snapshot": None if risk is None else risk.model_dump(mode="json"),
            "trend": trend.model_dump(mode="json"),
            "observations": [
                {
                    "id": o.ref,
                    "prediction_id": o.prediction_ref,
                    "observed_at": _iso(o.observed_at),
                    "cpu_utilization": o.cpu_utilization,
                    "memory_utilization": o.memory_utilization,
                    "kafka_lag": o.kafka_lag,
                    "retry_count": o.retry_count,
                    "processing_time_seconds": o.processing_time_seconds,
                    "task_failures": o.task_failures,
                    "pipeline_status": o.pipeline_status,
                    "risk_level": o.risk_level,
                    "failure_probability": o.failure_probability,
                }
                for o in self.observations
            ],
            "alerts": [
                {
                    "id": a.ref,
                    "status": a.status,
                    "opened_at": _iso(a.opened_at),
                    "last_seen_at": _iso(a.last_seen_at),
                    "high_observation_count": a.high_observation_count,
                    "peak_failure_probability": a.peak_failure_probability,
                    "resolved_at": _iso(a.resolved_at),
                    "resolution": a.resolution,
                }
                for a in (*self.active_alerts, *self.resolved_alerts)
            ],
            "rca": None
            if self.latest_rca is None
            else {
                "id": self.latest_rca.ref,
                "telemetry_ref": f"telemetry:{self.latest_rca.telemetry_id}",
                "root_cause": self.latest_rca.root_cause,
                "explanation": self.latest_rca.explanation,
                "recommended_actions": list(self.latest_rca.recommended_actions),
            },
        }


def _alert(alert: Any) -> AlertSnapshot:
    return AlertSnapshot(
        alert_id=alert.id,
        status=alert.status,
        opened_at=alert.opened_at,
        last_seen_at=alert.last_seen_at,
        high_observation_count=alert.high_observation_count,
        peak_failure_probability=alert.peak_failure_probability,
        latest_failure_probability=alert.latest_failure_probability,
        acknowledged_at=alert.acknowledged_at,
        resolved_at=alert.resolved_at,
        resolution=alert.resolution,
    )


def build_evidence_snapshot(
    db: Session, pipeline_id: str, observation_window: int
) -> EvidenceSnapshot:
    """Read the pipeline's evidence, then end the read-only transaction.

    Rolling back writes nothing, since nothing was written; it returns the
    connection to the pool, so none is held during the slow steps that follow.
    """
    try:
        records = telemetry_service.get_recent_telemetry(db, pipeline_id, limit=observation_window)
        observations = tuple(
            ObservationSnapshot(
                telemetry_id=r.id,
                observed_at=r.timestamp,
                cpu_utilization=r.cpu_utilization,
                memory_utilization=r.memory_utilization,
                kafka_lag=r.kafka_lag,
                retry_count=r.retry_count,
                processing_time_seconds=r.processing_time_seconds,
                task_failures=r.task_failures,
                pipeline_status=r.pipeline_status,
                prediction_id=r.prediction.id if r.prediction else None,
                failure_probability=r.prediction.failure_probability if r.prediction else None,
                risk_level=r.prediction.risk_level if r.prediction else None,
                failure_prediction=r.prediction.failure_prediction if r.prediction else None,
            )
            for r in records
        )
        active = tuple(
            _alert(a)
            for a in alert_service.list_alerts(
                db, AlertStatusFilter.ACTIVE, pipeline_id, MAX_ACTIVE_ALERTS
            )
        )
        resolved = tuple(
            _alert(a)
            for a in alert_service.list_alerts(
                db, AlertStatusFilter.RESOLVED, pipeline_id, MAX_RESOLVED_ALERTS
            )
        )
        stored_rca = telemetry_service.get_latest_root_cause_analysis(db, pipeline_id)
        latest_rca = (
            None
            if stored_rca is None
            else RcaSnapshot(
                telemetry_id=stored_rca.telemetry_id,
                observed_at=stored_rca.observed_at,
                created_at=stored_rca.created_at,
                root_cause=stored_rca.root_cause,
                explanation=stored_rca.explanation,
                evidence=tuple(stored_rca.evidence),
                recommended_actions=tuple(stored_rca.recommended_actions),
                llm_provider=stored_rca.llm_provider,
                prompt_version=stored_rca.prompt_version,
            )
        )
    finally:
        db.rollback()

    return EvidenceSnapshot(
        pipeline_id=pipeline_id,
        observation_window=observation_window,
        observations=observations,
        active_alerts=active,
        resolved_alerts=resolved,
        latest_rca=latest_rca,
    )
