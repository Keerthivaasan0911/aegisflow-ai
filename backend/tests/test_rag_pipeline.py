"""Tests for the Phase 4 RAG pipeline: loading, chunking, embedding, retrieval.

These exercise the real `rag.*` package against the actual sample
documents committed under `rag/documents/`, plus a couple of synthetic
in-memory cases for chunking edge cases.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from rag.embeddings.tfidf_embedder import TfidfEmbeddingProvider
from rag.ingestion.chunker import chunk_documents, chunk_text
from rag.ingestion.loader import DEFAULT_DOCUMENTS_PATH, Document, load_documents
from rag.retrieval.retriever import Retriever
from rag.retrieval.vector_index import VectorIndex


# --- Document loading -----------------------------------------------------


def test_load_documents_finds_sample_knowledge_base() -> None:
    documents = load_documents(DEFAULT_DOCUMENTS_PATH)
    assert len(documents) >= 5
    sources = {doc.source for doc in documents}
    assert "kafka_consumer_lag.md" in sources


def test_load_documents_empty_directory_returns_empty_list(tmp_path: Path) -> None:
    assert load_documents(tmp_path) == []


def test_load_documents_missing_directory_returns_empty_list(tmp_path: Path) -> None:
    assert load_documents(tmp_path / "does_not_exist") == []


def test_load_documents_ignores_unsupported_files(tmp_path: Path) -> None:
    (tmp_path / "notes.md").write_text("# Notes\n\nSome content here.")
    (tmp_path / "ignored.bin").write_bytes(b"\x00\x01")
    documents = load_documents(tmp_path)
    assert len(documents) == 1
    assert documents[0].source == "notes.md"


# --- Chunking -----------------------------------------------------


def test_chunk_text_splits_long_text_into_multiple_chunks() -> None:
    paragraphs = "\n\n".join([f"Paragraph {i} " + "word " * 40 for i in range(10)])
    chunks = chunk_text(paragraphs, chunk_size=200, overlap=20)
    assert len(chunks) > 1
    for chunk in chunks:
        # Allow a little slack for the overlap prefix appended to each chunk.
        assert len(chunk) <= 200 + 20 + 5


def test_chunk_text_short_text_produces_single_chunk() -> None:
    chunks = chunk_text("A short paragraph.", chunk_size=500, overlap=50)
    assert chunks == ["A short paragraph."]


def test_chunk_text_empty_string_produces_no_chunks() -> None:
    assert chunk_text("") == []


def test_chunk_documents_tags_each_chunk_with_source() -> None:
    doc = Document(doc_id="doc1", source="doc1.md", text="Para one.\n\nPara two.")
    chunks = chunk_documents([doc], chunk_size=5, overlap=0)
    assert all(chunk.source == "doc1.md" for chunk in chunks)
    assert all(chunk.doc_id == "doc1" for chunk in chunks)


# --- Embedding / indexing -----------------------------------------------------


def test_tfidf_embedder_produces_normalized_vectors() -> None:
    embedder = TfidfEmbeddingProvider()
    texts = ["kafka consumer lag is high", "cpu utilization is high", "database timeout error"]
    embedder.fit(texts)
    vectors = embedder.embed(texts)
    assert vectors.shape[0] == 3
    norms = np.linalg.norm(vectors, axis=1)
    for norm in norms:
        assert norm == pytest.approx(1.0, abs=1e-5) or norm == pytest.approx(0.0, abs=1e-5)


def test_embed_before_fit_raises() -> None:
    embedder = TfidfEmbeddingProvider()
    with pytest.raises(RuntimeError):
        embedder.embed(["some text"])


def test_vector_index_search_returns_most_similar_first() -> None:
    index = VectorIndex()
    vectors = np.array(
        [
            [1.0, 0.0],
            [0.0, 1.0],
            [0.9, 0.1],
        ],
        dtype=np.float32,
    )
    metadata = [{"text": "a"}, {"text": "b"}, {"text": "c"}]
    index.add(vectors, metadata)

    results = index.search(np.array([1.0, 0.0], dtype=np.float32), top_k=2)
    assert results[0].metadata["text"] == "a"
    assert results[1].metadata["text"] == "c"


def test_vector_index_save_and_load_round_trip(tmp_path: Path) -> None:
    index = VectorIndex()
    index.add(np.array([[1.0, 0.0]], dtype=np.float32), [{"text": "a"}])
    path = tmp_path / "index"
    index.save(path)

    loaded = VectorIndex.load(path)
    assert loaded.size == 1
    results = loaded.search(np.array([1.0, 0.0], dtype=np.float32), top_k=1)
    assert results[0].metadata["text"] == "a"


# --- Retriever (build + retrieve) -----------------------------------------------------


@pytest.fixture(scope="module")
def built_retriever() -> Retriever:
    retriever = Retriever()
    retriever.build()  # default documents path — the real sample knowledge base
    return retriever


def test_retriever_builds_and_is_ready(built_retriever: Retriever) -> None:
    assert built_retriever.is_ready
    assert built_retriever.document_count > 0


def test_retriever_returns_relevant_knowledge_for_kafka_query(built_retriever: Retriever) -> None:
    results = built_retriever.retrieve("kafka consumer lag rising retries", top_k=3)
    assert len(results) > 0
    sources = {chunk.source for chunk in results}
    assert "kafka_consumer_lag.md" in sources


def test_retriever_returns_relevant_knowledge_for_memory_query(built_retriever: Retriever) -> None:
    results = built_retriever.retrieve("out of memory OOM killed executor", top_k=3)
    assert len(results) > 0
    sources = {chunk.source for chunk in results}
    assert "memory_resource_pressure.md" in sources


def test_retriever_results_are_ordered_by_score(built_retriever: Retriever) -> None:
    results = built_retriever.retrieve("kafka lag", top_k=5)
    scores = [chunk.score for chunk in results]
    assert scores == sorted(scores, reverse=True)


def test_retriever_on_empty_documents_directory_is_not_ready(tmp_path: Path) -> None:
    retriever = Retriever()
    retriever.build(documents_path=tmp_path)
    assert retriever.is_ready is False
    assert retriever.retrieve("anything") == []


def test_retriever_retrieve_before_build_returns_empty() -> None:
    retriever = Retriever()
    assert retriever.retrieve("anything") == []
