"""High-level retrieval interface: documents -> index -> similarity search.

This is the main entry point the rest of the RAG system (and the
backend's `app/rag/retriever.py` wrapper) uses. It composes the
independently-testable pieces (`rag.ingestion.loader`,
`rag.ingestion.chunker`, an `EmbeddingProvider`, `VectorIndex`) into one
`build()` / `retrieve()` interface.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rag.embeddings.base import EmbeddingProvider
from rag.embeddings.tfidf_embedder import TfidfEmbeddingProvider
from rag.ingestion.chunker import chunk_documents
from rag.ingestion.loader import DEFAULT_DOCUMENTS_PATH, load_documents
from rag.retrieval.vector_index import VectorIndex


@dataclass(frozen=True)
class RetrievedChunk:
    """One piece of retrieved context, with provenance and a similarity score."""

    text: str
    source: str
    score: float


class Retriever:
    """Loads/embeds/indexes documents and serves similarity search."""

    def __init__(self, embedder: EmbeddingProvider | None = None) -> None:
        self._embedder = embedder or TfidfEmbeddingProvider()
        self._index = VectorIndex()
        self._built = False

    @property
    def is_ready(self) -> bool:
        return self._built and self._index.size > 0

    @property
    def document_count(self) -> int:
        return self._index.size

    def build(self, documents_path: Path | str = DEFAULT_DOCUMENTS_PATH) -> None:
        """Load documents from `documents_path`, chunk, embed, and index them.

        Leaves the retriever in a not-ready state (rather than raising)
        if no documents are found — callers use `is_ready` to detect
        this and degrade gracefully instead of crashing.
        """
        documents = load_documents(documents_path)
        if not documents:
            self._built = True  # attempted, but nothing to index
            return

        chunks = chunk_documents(documents)
        texts = [chunk.text for chunk in chunks]

        self._embedder.fit(texts)
        vectors = self._embedder.embed(texts)
        metadata = [
            {"text": chunk.text, "source": chunk.source, "doc_id": chunk.doc_id}
            for chunk in chunks
        ]
        self._index.add(vectors, metadata)
        self._built = True

    def retrieve(self, query: str, top_k: int = 3) -> list[RetrievedChunk]:
        """Return the `top_k` most relevant chunks for `query`.

        Returns an empty list if the retriever hasn't been built or has
        no indexed documents, rather than raising — retrieval is
        supplementary context for root-cause analysis, not a hard
        dependency (see `backend/app/rag/retriever.py`).
        """
        if not self.is_ready:
            return []

        query_vector = self._embedder.embed([query])[0]
        results = self._index.search(query_vector, top_k=top_k)
        return [
            RetrievedChunk(
                text=r.metadata["text"], source=r.metadata["source"], score=r.score
            )
            for r in results
        ]
