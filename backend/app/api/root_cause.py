"""Root-cause analysis routes (Phase 4).

Wires together the ML predictor, RAG retriever, and LLM service — all
loaded/cached once per process via FastAPI dependencies — without
duplicating any of their internals here. This endpoint never trains a
model, never rebuilds the RAG index, and never talks to Qwen 3 directly;
it only orchestrates via `app.services.root_cause_service`.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.llm.base import LLMService
from app.llm.factory import get_llm_service
from app.ml.predictor import PipelineFailurePredictor, get_predictor
from app.rag.retriever import get_retriever
from app.schemas.root_cause import RootCauseAnalysisRequest, RootCauseAnalysisResponse
from app.services.prediction_service import PredictionServiceError
from app.services.root_cause_service import RootCauseServiceError, analyze_root_cause
from rag.retrieval.retriever import Retriever

router = APIRouter(prefix="/root-cause-analysis", tags=["root-cause-analysis"])


@router.post("", response_model=RootCauseAnalysisResponse)
async def create_root_cause_analysis(
    analysis_in: RootCauseAnalysisRequest,
    predictor: PipelineFailurePredictor = Depends(get_predictor),
    retriever: Retriever = Depends(get_retriever),
    llm_service: LLMService = Depends(get_llm_service),
) -> RootCauseAnalysisResponse:
    """Produce a structured root-cause analysis for one telemetry observation.

    Returns HTTP 503 if the ML model or the LLM backend is unavailable
    (rather than crashing or fabricating a result). A missing/empty RAG
    knowledge base does NOT return an error — analysis proceeds with no
    retrieved context, noted via an empty `retrieved_sources` list.
    """
    try:
        return analyze_root_cause(analysis_in, predictor, retriever, llm_service)
    except (PredictionServiceError, RootCauseServiceError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
