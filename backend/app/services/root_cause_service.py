"""
Root-cause analysis orchestration (Phase 4).

Combines three independent subsystems into one structured response:

1. The existing ML prediction service (`app.services.prediction_service`)
   — reused as-is, never duplicated. The failure probability and risk
   level always come from here, never from the LLM.
2. RAG retrieval (`app.rag.retriever`) — supplementary context. Degrades
   gracefully (empty context) if the knowledge base is unavailable.
3. The LLM service (`app.llm`) — reasons over telemetry + prediction +
   retrieved context to produce root_cause / explanation / evidence /
   recommended_actions. Never computes the probability itself.

`analyze_root_cause` (the manual endpoint) runs all three steps.
`explain_prediction` runs steps 2 and 3 for a prediction that already
exists; automatic root-cause analysis (Phase 6.3) uses it to explain the
prediction stored at ingestion instead of computing a second one.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# See app/rag/retriever.py for why this is needed: the top-level rag/
# package is a sibling of backend/, not inside it.
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.core.config import get_settings
from app.llm.base import LLMResponseError, LLMService, LLMUnavailableError
from app.llm.factory import get_llm_service
from app.llm.prompt_builder import PROMPT_VERSION, build_root_cause_prompt
from app.ml.predictor import PipelineFailurePredictor
from app.rag.retriever import get_retriever
from app.schemas.prediction import PredictionRequest, PredictionResponse
from app.schemas.root_cause import RetrievedSource, RootCauseAnalysisRequest, RootCauseAnalysisResponse
from app.services.prediction_service import PredictionServiceError, predict_failure
from rag.retrieval.retriever import Retriever

RETRIEVAL_TOP_K = 3


class RootCauseServiceError(RuntimeError):
    """Raised when root-cause analysis cannot be produced (e.g. LLM unavailable)."""


@dataclass(frozen=True)
class RootCauseProviders:
    """Where automatic root-cause analysis gets its retriever and LLM service.

    Holds the provider functions rather than the resolved objects, so that
    the RAG index and the LLM client are only obtained when an analysis
    actually runs (high-risk telemetry). A misconfigured retriever or LLM
    provider then fails inside the guarded analysis step instead of failing
    telemetry ingestion while its dependencies are being resolved.
    """

    retriever: Callable[[], Retriever]
    llm_service: Callable[[], LLMService]


def get_root_cause_providers() -> RootCauseProviders:
    """FastAPI dependency: the same retriever and LLM singletons as the manual endpoint."""
    return RootCauseProviders(retriever=get_retriever, llm_service=get_llm_service)


def _build_retrieval_query(telemetry: dict, risk_level: str) -> str:
    """Turn telemetry + risk level into a short text query for retrieval."""
    parts = [f"{key.replace('_', ' ')} {value}" for key, value in telemetry.items()]
    parts.append(f"risk level {risk_level}")
    return " ".join(parts)


def analyze_root_cause(
    request: RootCauseAnalysisRequest,
    predictor: PipelineFailurePredictor,
    retriever: Retriever,
    llm_service: LLMService,
) -> RootCauseAnalysisResponse:
    """Run the full Phase 4 pipeline for one telemetry observation.

    Raises `PredictionServiceError` if the ML model is unavailable (same
    error the Phase 3 prediction endpoint raises) or
    `RootCauseServiceError` if the LLM backend is unavailable/misbehaves.
    The route handler (`app/api/root_cause.py`) translates both into
    HTTP 503.
    """
    # Step 1: ML prediction — reuse the existing service, don't duplicate it.
    prediction_request = PredictionRequest(**request.model_dump())
    prediction = predict_failure(prediction_request, predictor)

    return explain_prediction(request, prediction, retriever, llm_service)


def explain_prediction(
    request: PredictionRequest,
    prediction: PredictionResponse,
    retriever: Retriever,
    llm_service: LLMService,
) -> RootCauseAnalysisResponse:
    """Explain an existing prediction: RAG retrieval, then the LLM.

    Steps 2 and 3 of `analyze_root_cause`, for a prediction that has
    already been made. The prediction is passed through unchanged; nothing
    here computes or alters the failure probability or risk level. Raises
    `RootCauseServiceError` if the LLM backend is unavailable/misbehaves.
    """
    telemetry = request.model_dump()

    # Step 2: RAG retrieval — supplementary, degrades gracefully.
    retrieved_chunks = (
        retriever.retrieve(
            _build_retrieval_query(telemetry, prediction.risk_level.value),
            top_k=RETRIEVAL_TOP_K,
        )
        if retriever.is_ready
        else []
    )
    retrieved_chunk_dicts = [
        {"text": chunk.text, "source": chunk.source, "score": chunk.score}
        for chunk in retrieved_chunks
    ]

    # Step 3: build the structured prompt and call the LLM.
    prompt = build_root_cause_prompt(telemetry, prediction.model_dump(mode="json"), retrieved_chunk_dicts)
    context = {
        "telemetry": telemetry,
        "prediction": prediction.model_dump(mode="json"),
        "retrieved_chunks": retrieved_chunk_dicts,
    }

    try:
        analysis = llm_service.generate_analysis(prompt, context)
    except (LLMUnavailableError, LLMResponseError) as exc:
        raise RootCauseServiceError(str(exc)) from exc

    return RootCauseAnalysisResponse(
        prediction=prediction,
        root_cause=analysis["root_cause"],
        explanation=analysis["explanation"],
        evidence=list(analysis.get("evidence", [])),
        recommended_actions=list(analysis.get("recommended_actions", [])),
        retrieved_sources=[
            RetrievedSource(source=chunk.source, score=round(chunk.score, 4))
            for chunk in retrieved_chunks
        ],
        prompt_version=PROMPT_VERSION,
        llm_provider=get_settings().llm_provider,
    )


__all__ = [
    "PredictionServiceError",
    "RootCauseProviders",
    "RootCauseServiceError",
    "analyze_root_cause",
    "explain_prediction",
    "get_root_cause_providers",
]
