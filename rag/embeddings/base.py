"""Embedding provider interface.

Any embedding backend (TF-IDF, sentence-transformers, or something else
entirely) implements this so `rag/retrieval/` never needs to know which
one is in use.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np


class EmbeddingProvider(ABC):
    """Turns text into fixed-size numeric vectors for similarity search."""

    @abstractmethod
    def fit(self, texts: list[str]) -> None:
        """Fit the embedder on a corpus, if the backend requires it.

        For a pretrained model (e.g. sentence-transformers) this is a
        no-op. For a corpus-fitted method (e.g. TF-IDF) this builds the
        vocabulary. Must be called once before `embed()`.
        """

    @abstractmethod
    def embed(self, texts: list[str]) -> np.ndarray:
        """Return an (n_texts, embedding_dim) float32 array of vectors."""

    @property
    @abstractmethod
    def is_fitted(self) -> bool:
        """Whether `fit()` has been called (or isn't required)."""
