"""Embedding providers for the RAG pipeline.

`EmbeddingProvider` (base.py) is the interface the rest of the RAG
system depends on, so the concrete embedding backend can be swapped
without touching indexing/retrieval code. Two implementations are
provided:

- `TfidfEmbeddingProvider` (default) — a lightweight, dependency-light,
  fully local/offline embedder built on scikit-learn's TF-IDF vectorizer
  (already a project dependency from Phase 3). No model download, no
  network access, deterministic. Good enough for a small, curated
  knowledge base like the one included here.
- `SentenceTransformerEmbeddingProvider` (optional) — a real
  sentence-transformers-backed embedder for higher-quality semantic
  search, for environments where the model weights can actually be
  downloaded/cached. Not used by default (see
  `backend/app/core/config.py`'s `embedding_model` setting) so tests and
  fresh checkouts don't depend on network access to Hugging Face.
"""
