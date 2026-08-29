# AegisFlow AI — RAG Workspace

**Status: empty (planned for Phase 5).**

This directory will hold the Retrieval-Augmented Generation pipeline that
grounds Qwen 3's root-cause analysis and recommendations in a curated
knowledge base (runbooks, past incident reports, pipeline documentation).

Planned layout:

```
rag/
├── documents/   # Source knowledge-base documents
├── ingestion/   # Chunking, embedding, and indexing pipeline
├── retrieval/   # Query-time retrieval logic against the vector database
└── README.md
```

No embedding model, vector database, or ingestion code is added in
Phase 1. Integration with the backend (`backend/app/rag/`) and the LLM
layer will happen once the ML risk-scoring output (Phase 4) exists to
trigger retrieval.
