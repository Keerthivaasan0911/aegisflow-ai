"""
Build and persist the RAG vector index.

This is an OPTIONAL optimization, not a required step — unlike the ML
model in `ml/training/train_model.py`, the RAG index for this project's
small, bundled knowledge base is cheap enough to build in-memory at
backend startup every time (see `backend/app/rag/retriever.py`), so the
backend does NOT require this script to have been run first.

Run this if you want to persist a built index to disk (e.g.
`RAG_INDEX_PATH`) to skip rebuilding it on every process start, or to
inspect index size/build time for a larger knowledge base.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rag.ingestion.loader import DEFAULT_DOCUMENTS_PATH
from rag.retrieval.retriever import Retriever

DEFAULT_INDEX_PATH = Path(__file__).resolve().parents[1] / "index" / "rag_index"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=Path, default=DEFAULT_DOCUMENTS_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_INDEX_PATH)
    args = parser.parse_args()

    retriever = Retriever()
    retriever.build(documents_path=args.documents)

    if not retriever.is_ready:
        print(f"No documents found at {args.documents}; nothing to index.")
        return

    retriever._index.save(args.output)  # noqa: SLF001 - simple CLI script, not public API
    print(f"Indexed {retriever.document_count} chunk(s) from {args.documents}")
    print(f"Index saved to: {args.output}")


if __name__ == "__main__":
    main()
