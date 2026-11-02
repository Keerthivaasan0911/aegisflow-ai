"""Operations Copilot orchestration (Phase 7).

Answers an operator's question about one pipeline:

1. read a bounded evidence snapshot (read-only; the database transaction is
   ended before anything slow happens);
2. with no telemetry, answer at once, without RAG or the language model;
3. retrieve knowledge with the existing retriever, using the question and
   the latest stored signals;
4. ask the configured language model (Phi-4) through the existing LLM
   service, with the versioned Copilot prompt;
5. validate the reply against the evidence (`copilot_guardrails`).

If the model is unavailable, times out, or replies with something unusable,
the answer is built deterministically from the same validated evidence
(`answer_source="evidence_only"`), never by another hidden model call.

The risk shown is always the server's copy of the stored ML prediction.
Nothing here writes to the database, changes an alert, or runs anything.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.llm.base import LLMResponseError, LLMUnavailableError
from app.llm.copilot_prompt import COPILOT_PROMPT_VERSION, build_copilot_prompt
from app.schemas.copilot import (
    CopilotRequest,
    CopilotResponse,
    EvidenceFact,
    EvidenceItem,
    SuggestedAction,
)
from app.services.copilot_evidence_service import EvidenceSnapshot, build_evidence_snapshot
from app.services.copilot_guardrails import (
    MAX_ACTIONS,
    CopilotOutputError,
    make_action,
    validate_model_output,
)
from app.services.root_cause_service import RootCauseProviders

logger = logging.getLogger(__name__)

RETRIEVAL_TOP_K = 3
KNOWLEDGE_SUMMARY_CHARS = 300


@dataclass(frozen=True)
class KnowledgeChunk:
    id: str
    source: str
    score: float
    text: str


def knowledge_id(source: str, text: str) -> str:
    """A deterministic reference for a retrieved chunk.

    The retriever returns a chunk's source and text but no chunk ID, so the
    reference is the source plus a short hash of the text: stable for the
    same document content, and grounded in what was actually retrieved.
    """
    return f"kb:{source}#{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}"


def build_retrieval_query(question: str, snapshot: EvidenceSnapshot) -> str:
    """The question plus the latest stored signals, as a short text query."""
    parts = [question]
    if snapshot.observations:
        latest = snapshot.observations[0]
        parts += [
            f"cpu utilization {latest.cpu_utilization}",
            f"memory utilization {latest.memory_utilization}",
            f"kafka lag {latest.kafka_lag}",
            f"retry count {latest.retry_count}",
            f"processing time {latest.processing_time_seconds}",
        ]
        if latest.risk_level:
            parts.append(f"risk level {latest.risk_level}")
    return " ".join(parts)


def _retrieve(
    providers: RootCauseProviders, query: str, pipeline_id: str
) -> tuple[list[KnowledgeChunk], list[str]]:
    """Retrieved knowledge, and any limitation about it. Never raises."""
    try:
        retriever = providers.retriever()
        if not retriever.is_ready:
            return [], [
                "The knowledge base is unavailable, so no troubleshooting documents were consulted."
            ]
        found = retriever.retrieve(query, top_k=RETRIEVAL_TOP_K)
    except Exception:
        logger.exception("Copilot knowledge retrieval failed for pipeline_id=%s.", pipeline_id)
        return [], [
            "Knowledge-base retrieval failed, so no troubleshooting documents were consulted."
        ]
    if not found:
        return [], ["No relevant knowledge-base documents were found for this question."]
    chunks: dict[str, KnowledgeChunk] = {}
    for chunk in found:
        ref = knowledge_id(chunk.source, chunk.text)
        chunks.setdefault(
            ref, KnowledgeChunk(ref, chunk.source, round(float(chunk.score), 4), chunk.text)
        )
    return list(chunks.values()), []


def _knowledge_item(chunk: KnowledgeChunk) -> EvidenceItem:
    summary = " ".join(chunk.text.split())
    if len(summary) > KNOWLEDGE_SUMMARY_CHARS:
        summary = summary[: KNOWLEDGE_SUMMARY_CHARS - 1].rstrip() + "…"
    return EvidenceItem(
        id=chunk.id,
        kind="knowledge",
        category="retrieved_knowledge",
        title=chunk.source,
        summary=summary,
        facts=[
            EvidenceFact(label="Document", value=chunk.source),
            EvidenceFact(label="Similarity", value=str(chunk.score)),
        ],
    )


def _evidence_only(
    snapshot: EvidenceSnapshot, knowledge: list[KnowledgeChunk]
) -> tuple[str, list[str], list[SuggestedAction]]:
    """A deterministic summary of the stored evidence, with its citations."""
    parts: list[str] = []
    cited: list[str] = []

    risk = snapshot.risk_snapshot()
    if risk is not None:
        parts.append(
            f"Stored ML risk for the latest observation ({risk.telemetry_id}, "
            f"{risk.observed_at.isoformat(timespec='seconds')}): {risk.risk_level}, failure "
            f"probability {risk.failure_probability}."
        )
        cited += [risk.telemetry_id, risk.prediction_id]
    else:
        parts.append(
            "The latest observation has no stored ML prediction, so no current risk is available."
        )

    trend = snapshot.trend()
    parts.append(f"Trend: {trend.direction.replace('_', ' ')}. {trend.basis}")

    if snapshot.active_alerts:
        for alert in snapshot.active_alerts:
            parts.append(
                f"{alert.ref} is {alert.status}, with {alert.high_observation_count} HIGH "
                f"observation(s) since {alert.opened_at.isoformat(timespec='seconds')} and a "
                f"peak failure probability of {alert.peak_failure_probability}."
            )
            cited.append(alert.ref)
    else:
        parts.append("There is no active alert.")

    actions: list[SuggestedAction] = []
    rca = snapshot.latest_rca
    if rca is not None:
        parts.append(
            f"The latest stored root-cause analysis ({rca.ref}) concluded: {rca.root_cause}"
        )
        cited.append(rca.ref)
        actions = [
            make_action(
                action, f"Recommended by the stored root-cause analysis {rca.ref}.", [rca.ref]
            )
            for action in rca.recommended_actions[:MAX_ACTIONS]
        ]

    if knowledge:
        parts.append(
            "Possibly relevant troubleshooting documents: "
            + ", ".join(f"{chunk.source} ({chunk.id})" for chunk in knowledge)
            + "."
        )
        cited += [chunk.id for chunk in knowledge]

    return " ".join(parts), list(dict.fromkeys(cited)), actions


def ask_copilot(
    db: Session, request: CopilotRequest, providers: RootCauseProviders
) -> CopilotResponse:
    settings = get_settings()
    snapshot = build_evidence_snapshot(db, request.pipeline_id, request.observation_window)
    risk = snapshot.risk_snapshot()
    trend = snapshot.trend()
    limitations = snapshot.limitations()

    def respond(**fields: object) -> CopilotResponse:
        return CopilotResponse(
            pipeline_id=request.pipeline_id,
            question=request.question,
            risk_snapshot=risk,
            trend=trend,
            llm_provider=settings.llm_provider,
            prompt_version=COPILOT_PROMPT_VERSION,
            generated_at=datetime.now(timezone.utc),
            **fields,  # type: ignore[arg-type]
        )

    if not snapshot.has_telemetry:
        return respond(
            answer=(
                f"No telemetry is stored for pipeline '{request.pipeline_id}'. Check the "
                "pipeline ID, or wait for telemetry to be ingested: the Copilot answers only "
                "from stored evidence."
            ),
            answer_source="evidence_only",
            evidence=[],
            cited_evidence_ids=[],
            suggested_actions=[],
            limitations=limitations,
            warnings=[],
        )

    knowledge, retrieval_limitations = _retrieve(
        providers, build_retrieval_query(request.question, snapshot), request.pipeline_id
    )
    limitations += retrieval_limitations
    evidence = snapshot.evidence_items() + [_knowledge_item(chunk) for chunk in knowledge]
    valid_ids = {item.id for item in evidence}

    context = {
        **snapshot.prompt_context(),
        "question": request.question,
        "history": [turn.model_dump() for turn in request.history],
        "knowledge": [
            {"id": c.id, "source": c.source, "score": c.score, "text": c.text} for c in knowledge
        ],
        "evidence_ids": [item.id for item in evidence],
    }

    alerts = (*snapshot.active_alerts, *snapshot.resolved_alerts)
    stored_probabilities = (
        {o.failure_probability for o in snapshot.observations if o.failure_probability is not None}
        | {a.peak_failure_probability for a in alerts}
        | {a.latest_failure_probability for a in alerts}
    )
    stored_levels = {o.risk_level for o in snapshot.observations if o.risk_level is not None}

    try:
        llm = providers.llm_service()
        raw = llm.generate_copilot_answer(build_copilot_prompt(context), context)
        output = validate_model_output(raw, valid_ids, risk, stored_probabilities, stored_levels)
    except LLMUnavailableError:
        logger.warning(
            "Copilot language model unavailable for pipeline_id=%s; answering from evidence only.",
            request.pipeline_id,
            exc_info=True,
        )
        reason = "the language model (Phi-4) is unavailable or did not answer in time"
    except (LLMResponseError, CopilotOutputError):
        logger.warning(
            "Copilot language model reply unusable for pipeline_id=%s; "
            "answering from evidence only.",
            request.pipeline_id,
            exc_info=True,
        )
        reason = "the language model's reply could not be validated"
    except Exception:
        logger.exception(
            "Copilot language model failed for pipeline_id=%s; answering from evidence only.",
            request.pipeline_id,
        )
        reason = "the language model failed unexpectedly"
    else:
        return respond(
            answer=output.answer,
            answer_source="llm",
            evidence=evidence,
            cited_evidence_ids=output.cited_evidence_ids,
            suggested_actions=output.suggested_actions,
            limitations=list(dict.fromkeys([*limitations, *output.limitations])),
            warnings=output.warnings,
        )

    answer, cited, actions = _evidence_only(snapshot, knowledge)
    return respond(
        answer=answer,
        answer_source="evidence_only",
        evidence=evidence,
        cited_evidence_ids=[c for c in cited if c in valid_ids],
        suggested_actions=actions,
        limitations=[
            f"No AI-generated answer: {reason}. This summary was built from stored evidence only.",
            *limitations,
        ],
        warnings=[],
    )
