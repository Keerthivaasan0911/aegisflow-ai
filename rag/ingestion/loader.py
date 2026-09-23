"""Load raw knowledge documents from disk.

Documents are plain Markdown/text files under `rag/documents/` (see that
directory's files for the included sample troubleshooting knowledge).
This module only reads files — chunking happens separately in
`rag/ingestion/chunker.py`, and embedding/indexing happens in
`rag/embeddings/` and `rag/retrieval/`, so each concern has a clear,
independently testable interface.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DEFAULT_DOCUMENTS_PATH = Path(__file__).resolve().parents[1] / "documents"

SUPPORTED_EXTENSIONS = {".md", ".markdown", ".txt"}


@dataclass(frozen=True)
class Document:
    """One raw knowledge document."""

    doc_id: str
    source: str
    text: str


def load_documents(path: Path | str = DEFAULT_DOCUMENTS_PATH) -> list[Document]:
    """Load every supported file in `path` as a `Document`.

    Returns an empty list (rather than raising) if the directory doesn't
    exist or contains no supported files — callers decide whether an
    empty knowledge base is an error for their use case.
    """
    directory = Path(path)
    if not directory.exists() or not directory.is_dir():
        return []

    documents: list[Document] = []
    for file_path in sorted(directory.iterdir()):
        if file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        text = file_path.read_text(encoding="utf-8").strip()
        if not text:
            continue
        documents.append(
            Document(doc_id=file_path.stem, source=file_path.name, text=text)
        )
    return documents
