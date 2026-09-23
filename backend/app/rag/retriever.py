"""
RAG retrieval for the FastAPI backend.

Wraps the standalone `rag.retrieval.retriever.Retriever` (loading,
chunking, embedding, and indexing the sample knowledge documents under
`rag/documents/`) and caches it as a process-wide singleton — the index
is built once, not on every request.

Unlike the ML predictor (`app/ml/predictor.py`), a missing/empty
knowledge base is NOT treated as a hard failure: root-cause analysis is
still useful with just telemetry + the ML prediction, so this module
degrades to returning no retrieved context rather than raising. Callers
(`app.services.root_cause_service`) check `is_ready` and note the
degraded mode in the response instead of failing the request.
"""

from __future__ import annotations

import sys
from pathlib import Path

# The top-level `rag/` package lives alongside `backend/` (repo_root/rag),
# not inside it, so it isn't on sys.path by default when running
# `uvicorn app.main:app` from within `backend/`. Add it once, here, so
# this module (and only this module) can import from `rag.*` — mirrors
# what `backend/tests/conftest.py` already does for the test suite.
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.core.config import get_settings
from rag.embeddings.base import EmbeddingProvider
from rag.embeddings.tfidf_embedder import TfidfEmbeddingProvider
from rag.ingestion.loader import DEFAULT_DOCUMENTS_PATH
from rag.retrieval.retriever import Retriever, RetrievedChunk

__all__ = ["RetrievedChunk", "get_retriever", "reset_retriever_cache"]


def _default_documents_path() -> Path:
    # backend/app/rag/retriever.py -> <repo_root>/rag/documents
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "rag" / "documents"


def _build_embedder() -> EmbeddingProvider:
    settings = get_settings()
    model_setting = settings.embedding_model

    if model_setting.startswith("sentence-transformers"):
        from rag.embeddings.sentence_transformer_embedder import (
            DEFAULT_MODEL_NAME,
            SentenceTransformerEmbeddingProvider,
        )

        _, _, model_name = model_setting.partition(":")
        return SentenceTransformerEmbeddingProvider(model_name or DEFAULT_MODEL_NAME)

    # Default: local, offline, no model download.
    return TfidfEmbeddingProvider()


def _build_retriever() -> Retriever:
    settings = get_settings()
    documents_path = (
        Path(settings.rag_documents_path)
        if settings.rag_documents_path
        else _default_documents_path()
    )

    retriever = Retriever(embedder=_build_embedder())
    retriever.build(documents_path=documents_path)
    return retriever


_retriever: Retriever | None = None


def get_retriever() -> Retriever:
    """Return a process-wide `Retriever` singleton, built once.

    Building failures (e.g. an embedding backend that can't load) are
    intentionally NOT caught here — an embedder that fails to construct
    is a configuration problem worth surfacing loudly at startup, unlike
    a merely-empty documents directory, which `Retriever.build()` already
    handles gracefully via `is_ready`.
    """
    global _retriever
    if _retriever is None:
        _retriever = _build_retriever()
    return _retriever


def reset_retriever_cache() -> None:
    """Clear the cached singleton. Used by tests to force a rebuild."""
    global _retriever
    _retriever = None
