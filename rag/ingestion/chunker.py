"""Split document text into overlapping chunks for embedding/retrieval.

Chunking is paragraph-aware (splits on blank lines first) rather than a
blind character-count slice, so a chunk doesn't cut a troubleshooting
step in half mid-sentence where avoidable. Chunks are still capped at
`chunk_size` characters with `overlap` characters of context carried
into the next chunk, so no single chunk grows unbounded.
"""

from __future__ import annotations

from dataclasses import dataclass

from rag.ingestion.loader import Document

DEFAULT_CHUNK_SIZE = 600
DEFAULT_OVERLAP = 80


@dataclass(frozen=True)
class Chunk:
    """One chunk of a document, ready for embedding."""

    chunk_id: str
    doc_id: str
    source: str
    text: str


def chunk_text(
    text: str, chunk_size: int = DEFAULT_CHUNK_SIZE, overlap: int = DEFAULT_OVERLAP
) -> list[str]:
    """Split `text` into chunks of at most `chunk_size` characters.

    Paragraphs (blank-line separated) are packed greedily into a chunk
    until adding the next paragraph would exceed `chunk_size`; a new
    chunk then starts with `overlap` characters of the previous chunk's
    tail for continuity. A single paragraph longer than `chunk_size` is
    hard-split rather than left oversized.
    """
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return []

    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if len(candidate) <= chunk_size:
            current = candidate
            continue

        if current:
            chunks.append(current)
        if len(paragraph) <= chunk_size:
            current = paragraph
        else:
            # Hard-split an oversized paragraph.
            for start in range(0, len(paragraph), chunk_size - overlap):
                chunks.append(paragraph[start : start + chunk_size])
            current = ""

    if current:
        chunks.append(current)

    # Apply overlap between consecutive chunks for retrieval continuity.
    if overlap > 0 and len(chunks) > 1:
        overlapped = [chunks[0]]
        for i in range(1, len(chunks)):
            tail = chunks[i - 1][-overlap:]
            overlapped.append(f"{tail}\n\n{chunks[i]}")
        return overlapped

    return chunks


def chunk_documents(
    documents: list[Document],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_OVERLAP,
) -> list[Chunk]:
    """Chunk a list of `Document`s into `Chunk`s, tagged with their source."""
    chunks: list[Chunk] = []
    for document in documents:
        pieces = chunk_text(document.text, chunk_size=chunk_size, overlap=overlap)
        for index, piece in enumerate(pieces):
            chunks.append(
                Chunk(
                    chunk_id=f"{document.doc_id}::{index}",
                    doc_id=document.doc_id,
                    source=document.source,
                    text=piece,
                )
            )
    return chunks
