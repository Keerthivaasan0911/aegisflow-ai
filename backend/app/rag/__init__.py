"""
RAG (Retrieval-Augmented Generation) integration (Phase 4).

Wraps the standalone `rag/` package's `Retriever` so the backend gets a
single, cached, gracefully-degrading knowledge-retrieval entry point —
see `retriever.py`. Used by `app.services.root_cause_service` to fetch
context for LLM-based root-cause analysis; never used to compute the
failure probability itself (that stays the ML model's job — see
`app.ml.predictor`).
"""
