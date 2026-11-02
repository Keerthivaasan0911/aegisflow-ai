"""Business/database logic for pipeline telemetry.

Route handlers in `app/api/telemetry.py` stay thin and delegate all
database access here, per the project's clean-architecture rule.

Since Phase 6.2, ingesting an observation also attempts an automatic
failure prediction through the existing prediction service. Prediction is
best-effort: telemetry is the system of record, so a prediction failure is
logged and the observation is stored without one, never rejected.

Since Phase 6.3, when the stored prediction is HIGH risk, the existing
root-cause pipeline (RAG retrieval, then the configured LLM) is run on it
and the analysis is stored. This happens only after the telemetry and its
prediction have been committed, in a separate step: an analysis failure is
logged and can never reject, roll back, or delete them.

Since Phase 6.5, every stored prediction is also passed to the alert
lifecycle (`alert_service`) right after that commit and before any
root-cause analysis, so an alert exists even if the analysis is slow or
fails. Alerts are best-effort too: a failure there is logged and changes
nothing about the stored telemetry or prediction.
"""

import logging

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select
from sqlalchemy.orm import Session, contains_eager, selectinload

from app.core.config import get_settings
from app.ml.predictor import PipelineFailurePredictor
from app.models.prediction import TelemetryPrediction
from app.models.root_cause import TelemetryRootCauseAnalysis
from app.models.telemetry import TelemetryRecord
from app.schemas.prediction import PredictionResponse, RiskLevel
from app.schemas.root_cause import AutomaticRootCauseAnalysisResponse, RetrievedSource
from app.schemas.telemetry import TelemetryCreate
from app.services import alert_service
from app.services.prediction_service import (
    PredictionServiceError,
    predict_failure,
    prediction_request_from_telemetry,
)
from app.services.root_cause_service import (
    RootCauseProviders,
    RootCauseServiceError,
    explain_prediction,
)

logger = logging.getLogger(__name__)


def create_telemetry_record(
    db: Session,
    telemetry_in: TelemetryCreate,
    predictor: PipelineFailurePredictor,
    root_cause_providers: RootCauseProviders,
) -> TelemetryRecord:
    """Persist one telemetry observation with its automatic prediction.

    The observation is flushed first so it has an ID inside the open
    transaction, then the existing prediction service is asked for a
    prediction. When one is produced, it is attached and both rows are
    committed together. When prediction fails for any reason, the failure
    is logged and the observation is committed on its own, with no
    prediction row.

    Then the stored prediction is passed to the alert lifecycle (see
    `_update_alerts_best_effort`); an observation without one is not, since
    unknown is not recovery.

    Only then, if the stored prediction is HIGH risk, an automatic
    root-cause analysis is attempted (see `_analyze_root_cause_best_effort`).
    Nothing about that analysis is touched for any other risk level.
    """
    record = TelemetryRecord(
        pipeline_id=telemetry_in.pipeline_id,
        timestamp=telemetry_in.timestamp,
        cpu_utilization=telemetry_in.cpu_utilization,
        memory_utilization=telemetry_in.memory_utilization,
        kafka_lag=telemetry_in.kafka_lag,
        retry_count=telemetry_in.retry_count,
        processing_time_seconds=telemetry_in.processing_time_seconds,
        task_failures=telemetry_in.task_failures,
        pipeline_status=telemetry_in.pipeline_status.value,
    )
    db.add(record)
    db.flush()

    prediction = _predict_best_effort(telemetry_in, predictor, record)
    if prediction is not None:
        record.prediction = TelemetryPrediction(
            failure_prediction=prediction.failure_prediction,
            failure_probability=prediction.failure_probability,
            risk_level=prediction.risk_level.value,
        )

    db.commit()
    db.refresh(record)

    # Telemetry and prediction are durable from here on. Alerts and automatic
    # RCA both follow the STORED prediction; alerts come first, so an alert
    # exists however long the analysis takes or if it fails.
    stored_prediction = record.prediction
    is_high = stored_prediction is not None and stored_prediction.risk_level == RiskLevel.HIGH.value
    if stored_prediction is not None:
        _update_alerts_best_effort(db, record, stored_prediction)
    if is_high:
        _analyze_root_cause_best_effort(
            db, telemetry_in, record, stored_prediction, root_cause_providers
        )
    return record


def _predict_best_effort(
    telemetry_in: TelemetryCreate,
    predictor: PipelineFailurePredictor,
    record: TelemetryRecord,
) -> PredictionResponse | None:
    """Ask the existing prediction service for a prediction; never raise.

    Only the prediction is guarded here, never database work. Model
    unavailability is expected and logged as a warning; anything else is
    unexpected and logged as an error. Both include the traceback.
    """
    try:
        request = prediction_request_from_telemetry(telemetry_in)
        return predict_failure(request, predictor)
    except PredictionServiceError:
        logger.warning(
            "Automatic prediction unavailable for telemetry id=%s pipeline_id=%s; "
            "storing the observation without a prediction.",
            record.id,
            record.pipeline_id,
            exc_info=True,
        )
    except Exception:
        logger.exception(
            "Automatic prediction failed for telemetry id=%s pipeline_id=%s; "
            "storing the observation without a prediction.",
            record.id,
            record.pipeline_id,
        )
    return None


def _update_alerts_best_effort(
    db: Session,
    record: TelemetryRecord,
    stored_prediction: TelemetryPrediction,
) -> None:
    """Apply the stored prediction to the pipeline's alerts; never raise.

    On failure only the alert change is rolled back: the telemetry and its
    prediction were committed earlier, and root-cause analysis still runs.
    """
    telemetry_id = record.id
    pipeline_id = record.pipeline_id
    risk_level = stored_prediction.risk_level
    try:
        alert_service.process_prediction(
            db,
            record,
            stored_prediction,
            auto_resolve_after=get_settings().alert_auto_resolve_after,
        )
    except Exception:
        db.rollback()
        logger.exception(
            "Alert processing failed for telemetry id=%s pipeline_id=%s risk_level=%s; "
            "telemetry and prediction are stored without an alert update.",
            telemetry_id,
            pipeline_id,
            risk_level,
        )


def _release_connection(db: Session) -> None:
    """End the session's open transaction so its pooled connection is returned.

    Called just before automatic root-cause analysis, which can wait on the
    language model for up to the LLM timeout and needs no database access.

    By then every write of this ingestion is committed: telemetry with its
    prediction, then the alert update in its own commit (or rolled back if
    that failed). A transaction can still be open only because expired
    attributes were reloaded after those commits, so it is read-only and
    committing it writes nothing; it just returns the connection to the pool.
    The session stays open and usable: the next query starts a new
    transaction.
    """
    if db.new or db.dirty or db.deleted:
        # Not expected here. Committing would write unrelated pending changes
        # early, so refuse instead; the caller then skips the analysis.
        raise RuntimeError("Session has unsaved changes before automatic root-cause analysis.")
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


def _analyze_root_cause_best_effort(
    db: Session,
    telemetry_in: TelemetryCreate,
    record: TelemetryRecord,
    stored_prediction: TelemetryPrediction,
    providers: RootCauseProviders,
) -> None:
    """Explain a stored HIGH-risk prediction and store the analysis; never raise.

    Reuses the existing root-cause pipeline through `explain_prediction`,
    passing the stored prediction so no second prediction is computed, and
    the readings through the one telemetry-to-feature mapping. The retriever
    and LLM service are obtained here, inside the guard, so even a broken
    configuration only costs the analysis.

    Two guarded stages: if the analysis fails, nothing is written; if
    storing it fails, only that write is rolled back. The telemetry and its
    prediction were committed earlier and are unaffected either way.

    No database connection is held while the analysis runs: everything it
    needs is captured as plain values first, then the session's open
    transaction is ended (see `_release_connection`). Storing the analysis
    afterwards uses only the captured IDs, in a new, short transaction.
    """
    # From the identity map: available without a query.
    telemetry_id = sa_inspect(record).identity[0]
    try:
        # The alert step's commit expired these objects, so reading them back
        # queries the database. A failure here is an analysis failure like any
        # other: skip the analysis, never fail the ingestion.
        pipeline_id = record.pipeline_id
        prediction_id = stored_prediction.id
        risk_level = stored_prediction.risk_level
    except Exception:
        db.rollback()
        logger.exception(
            "Automatic root-cause analysis skipped for telemetry id=%s: the stored telemetry "
            "and prediction could not be read back; they remain stored without an analysis.",
            telemetry_id,
        )
        return

    try:
        request = prediction_request_from_telemetry(telemetry_in)
        prediction = PredictionResponse.model_validate(stored_prediction, from_attributes=True)
        _release_connection(db)
        # From here until the analysis is stored, no ORM attribute is read:
        # an expired one would reload and check a connection out again.
        analysis = explain_prediction(
            request,
            prediction,
            providers.retriever(),
            providers.llm_service(),
        )
    except RootCauseServiceError:
        logger.warning(
            "Automatic root-cause analysis unavailable for telemetry id=%s pipeline_id=%s "
            "risk_level=%s; telemetry and prediction are stored without an analysis.",
            telemetry_id,
            pipeline_id,
            risk_level,
            exc_info=True,
        )
        return
    except Exception:
        logger.exception(
            "Automatic root-cause analysis failed for telemetry id=%s pipeline_id=%s "
            "risk_level=%s; telemetry and prediction are stored without an analysis.",
            telemetry_id,
            pipeline_id,
            risk_level,
        )
        return

    try:
        db.add(
            TelemetryRootCauseAnalysis(
                telemetry_id=telemetry_id,
                prediction_id=prediction_id,
                root_cause=analysis.root_cause,
                explanation=analysis.explanation,
                evidence=list(analysis.evidence),
                recommended_actions=list(analysis.recommended_actions),
                retrieved_sources=[source.model_dump() for source in analysis.retrieved_sources],
                prompt_version=analysis.prompt_version,
                llm_provider=analysis.llm_provider,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.exception(
            "Could not store the automatic root-cause analysis for telemetry id=%s "
            "pipeline_id=%s risk_level=%s; telemetry and prediction are unaffected.",
            telemetry_id,
            pipeline_id,
            risk_level,
        )


def get_telemetry_for_pipeline(
    db: Session, pipeline_id: str, limit: int = 50, offset: int = 0
) -> list[TelemetryRecord]:
    """Return telemetry history for a pipeline, newest first.

    Returns an empty list if the pipeline has no recorded telemetry —
    there is no separate pipeline registry in this phase, so "unknown
    pipeline" and "pipeline with no telemetry yet" are indistinguishable,
    and both are represented the same way.
    """
    stmt = (
        select(TelemetryRecord)
        .options(selectinload(TelemetryRecord.prediction))
        .where(TelemetryRecord.pipeline_id == pipeline_id)
        .order_by(TelemetryRecord.timestamp.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.execute(stmt).scalars().all())


def get_recent_telemetry(db: Session, pipeline_id: str, limit: int = 10) -> list[TelemetryRecord]:
    """Return the most recent telemetry observations for a pipeline."""
    stmt = (
        select(TelemetryRecord)
        .options(selectinload(TelemetryRecord.prediction))
        .where(TelemetryRecord.pipeline_id == pipeline_id)
        .order_by(TelemetryRecord.timestamp.desc())
        .limit(limit)
    )
    return list(db.execute(stmt).scalars().all())


def get_latest_root_cause_analysis(
    db: Session, pipeline_id: str
) -> AutomaticRootCauseAnalysisResponse | None:
    """Return the newest stored automatic analysis for a pipeline, or None.

    "Newest" follows the same rule as the telemetry endpoints: the analysis
    of the most recent observation by timestamp. None, not an error, when
    the pipeline has no analysis yet (or is unknown — this phase has no
    pipeline registry to tell the two apart).
    """
    stmt = (
        select(TelemetryRootCauseAnalysis)
        .join(TelemetryRootCauseAnalysis.telemetry)
        .options(
            contains_eager(TelemetryRootCauseAnalysis.telemetry),
            selectinload(TelemetryRootCauseAnalysis.prediction),
        )
        .where(TelemetryRecord.pipeline_id == pipeline_id)
        .order_by(TelemetryRecord.timestamp.desc(), TelemetryRootCauseAnalysis.id.desc())
        .limit(1)
    )
    analysis = db.execute(stmt).scalars().first()
    if analysis is None:
        return None
    return AutomaticRootCauseAnalysisResponse(
        prediction=PredictionResponse.model_validate(analysis.prediction, from_attributes=True),
        root_cause=analysis.root_cause,
        explanation=analysis.explanation,
        evidence=list(analysis.evidence),
        recommended_actions=list(analysis.recommended_actions),
        retrieved_sources=[RetrievedSource(**source) for source in analysis.retrieved_sources],
        prompt_version=analysis.prompt_version,
        llm_provider=analysis.llm_provider,
        telemetry_id=analysis.telemetry_id,
        pipeline_id=analysis.telemetry.pipeline_id,
        observed_at=analysis.telemetry.timestamp,
        created_at=analysis.created_at,
    )
