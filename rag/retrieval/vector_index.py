"""A simple, local, in-memory/on-disk vector index.

FAISS was considered (per the Phase 4 brief) but isn't used here: for a
knowledge base of a few dozen chunks, a plain NumPy matrix + cosine
similarity is simpler, has zero extra binary dependencies, and is easy
to reason about/test. `VectorIndex` exposes the same shape of interface
(`add` / `search` / `save` / `load`) a FAISS-backed implementation would,
so it can be swapped in later for a larger knowledge base without
touching `Retriever` or anything above it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class SearchResult:
    """One retrieval hit."""

    score: float
    metadata: dict


class VectorIndex:
    """Holds embedding vectors + parallel metadata, supports similarity search."""

    def __init__(self) -> None:
        self._vectors: np.ndarray | None = None  # shape (n, dim)
        self._metadata: list[dict] = []

    def add(self, vectors: np.ndarray, metadata: list[dict]) -> None:
        if len(vectors) != len(metadata):
            raise ValueError("vectors and metadata must have the same length.")
        if self._vectors is None:
            self._vectors = vectors.astype(np.float32)
        else:
            self._vectors = np.vstack([self._vectors, vectors.astype(np.float32)])
        self._metadata.extend(metadata)

    @property
    def size(self) -> int:
        return 0 if self._vectors is None else len(self._metadata)

    def search(self, query_vector: np.ndarray, top_k: int = 3) -> list[SearchResult]:
        """Return the `top_k` most similar entries by cosine similarity.

        Assumes vectors are already L2-normalized (both embedding
        providers in this project normalize their output), so cosine
        similarity reduces to a dot product.
        """
        if self._vectors is None or self.size == 0:
            return []

        query = query_vector.astype(np.float32).reshape(1, -1)
        query_norm = np.linalg.norm(query)
        if query_norm > 0:
            query = query / query_norm

        scores = (self._vectors @ query.T).ravel()
        top_k = min(top_k, len(scores))
        top_indices = np.argsort(-scores)[:top_k]

        return [
            SearchResult(score=float(scores[i]), metadata=self._metadata[i])
            for i in top_indices
        ]

    def save(self, path: Path | str) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if self._vectors is None:
            raise ValueError("Cannot save an empty index.")
        np.save(path.with_suffix(".vectors.npy"), self._vectors)
        path.with_suffix(".metadata.json").write_text(json.dumps(self._metadata))

    @classmethod
    def load(cls, path: Path | str) -> VectorIndex:
        path = Path(path)
        vectors_path = path.with_suffix(".vectors.npy")
        metadata_path = path.with_suffix(".metadata.json")
        if not vectors_path.exists() or not metadata_path.exists():
            raise FileNotFoundError(f"No saved index found at {path}")

        index = cls()
        index._vectors = np.load(vectors_path)
        index._metadata = json.loads(metadata_path.read_text())
        return index
