"""Operations Copilot endpoint (Phase 7).

Answers an operator's question about one pipeline from stored evidence. It
reads only: it never changes a prediction, an alert or a pipeline, and never
runs a suggested action.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.copilot import CopilotRequest, CopilotResponse
from app.services import copilot_service
from app.services.root_cause_service import RootCauseProviders, get_root_cause_providers

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/copilot", tags=["copilot"])


@router.post("/ask", response_model=CopilotResponse)
def ask_copilot(
    request: CopilotRequest,
    db: Session = Depends(get_db),
    providers: RootCauseProviders = Depends(get_root_cause_providers),
) -> CopilotResponse:
    """Answer a question about a pipeline, with evidence and advisory actions.

    Always HTTP 200 for a valid request that can be answered: if the language
    model is unavailable, times out or replies unusably, the answer is built
    from stored evidence alone (`answer_source: "evidence_only"`). A pipeline
    with no telemetry gets an explicit limitation, without a model call.
    HTTP 503 only if the database cannot be read, since then there is no
    evidence to answer from.

    Declared with `def`: FastAPI runs it in its worker thread pool, so a slow
    model call blocks only this request, never the event loop.
    """
    try:
        return copilot_service.ask_copilot(db, request, providers)
    except SQLAlchemyError as exc:
        logger.warning("Copilot could not read pipeline evidence (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="The database is unavailable, so the Copilot cannot read pipeline evidence.",
        ) from exc
