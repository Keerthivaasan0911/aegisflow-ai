"""
AegisFlow AI — RAG (Retrieval-Augmented Generation) workspace.

Phase 4 knowledge-retrieval subsystem: a small set of local troubleshooting
documents (`documents/`) are loaded and chunked (`ingestion/`), embedded and
indexed (`embeddings/`, `retrieval/`), and made searchable so the Phase 4
root-cause-analysis layer can ground its LLM prompt in real reference text
instead of the model's own (unverifiable) recollection.

This package is intentionally independent of the ML failure-prediction
layer (`ml/`) and of the backend — it doesn't import from either. The
FastAPI-facing integration point is `backend/app/rag/retriever.py`, which
loads/builds an index once and exposes it to the root-cause-analysis
service, mirroring how `backend/app/ml/predictor.py` wraps `ml/`.
"""
