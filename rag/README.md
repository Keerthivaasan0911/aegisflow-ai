# AegisFlow AI — RAG Workspace

**Status: Phase 4 — implemented.**

This directory is the standalone Retrieval-Augmented Generation
pipeline that grounds Phase 4's root-cause analysis in a small, local
knowledge base, independent of the ML failure-prediction layer (`ml/`)
and of the backend. See
[`docs/architecture/PHASE4_RAG_PHI4_ARCHITECTURE.md`](../docs/architecture/PHASE4_RAG_PHI4_ARCHITECTURE.md)
for the full design.

## Layout

```
rag/
├── documents/    # 8 sample troubleshooting knowledge docs (Markdown)
├── ingestion/    # loader.py, chunker.py, build_index.py (optional CLI)
├── embeddings/   # EmbeddingProvider interface + TF-IDF (default) / sentence-transformers (optional)
├── retrieval/    # VectorIndex (NumPy cosine similarity) + Retriever
├── index/        # (generated, optional) persisted index from build_index.py
└── README.md
```

## Quick start

```python
from rag.retrieval.retriever import Retriever

retriever = Retriever()
retriever.build()  # loads rag/documents/, chunks, embeds, indexes — in-memory
results = retriever.retrieve("kafka consumer lag rising retries", top_k=3)
for chunk in results:
    print(chunk.score, chunk.source, chunk.text[:80])
```

The backend doesn't need this run manually — `backend/app/rag/retriever.py`
builds the index in-memory once per process at first use. The knowledge
base is small enough that this is cheap; `rag/ingestion/build_index.py`
exists only as an optional way to pre-build and persist an index to disk
(see `RAG_INDEX_PATH` in `backend/app/core/config.py`) if you grow the
knowledge base large enough that rebuilding on every start becomes
noticeable.

## Knowledge base

The 8 documents in `rag/documents/` are original, hand-written reference
material (not downloaded), covering: Kafka consumer lag, CPU resource
pressure, memory resource pressure, task retries and failures,
processing time delays, Spark job failures, Airflow task failures, and
database connection failures — matching the telemetry signals AegisFlow
AI's ML model predicts on.

## Embeddings

Default: `TfidfEmbeddingProvider` (`rag/embeddings/tfidf_embedder.py`) —
scikit-learn TF-IDF + L2 normalization. Fully local and deterministic,
no model download or network access required. An optional
`SentenceTransformerEmbeddingProvider` is available for higher-quality
semantic search where downloading model weights is feasible; select it
via `EMBEDDING_MODEL=sentence-transformers:<model-name>`.

## Vector index

`rag/retrieval/vector_index.py`'s `VectorIndex` is a plain NumPy matrix +
cosine similarity — not FAISS. For a knowledge base of a few dozen
chunks this is simpler and has zero extra binary dependencies, while
exposing the same `add`/`search`/`save`/`load` shape a FAISS-backed
index would, so it can be swapped in later without touching
`Retriever` or the backend.
