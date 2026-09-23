"""Default embedding provider: TF-IDF vectors + L2 normalization.

Chosen as the default over sentence-transformers because it needs no
model download, no network access, and no GPU/heavy ML runtime — just
scikit-learn, already a Phase 3 dependency. For a small, curated
knowledge base (a handful of troubleshooting documents) TF-IDF
similarity is a reasonable, fully-local baseline; swap in
`SentenceTransformerEmbeddingProvider` (see `sentence_transformer_embedder.py`)
for higher-quality semantic search where model downloads are available.
"""

from __future__ import annotations

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from rag.embeddings.base import EmbeddingProvider


class TfidfEmbeddingProvider(EmbeddingProvider):
    """TF-IDF embedder. Must be `fit()` on the full corpus before `embed()`."""

    def __init__(self) -> None:
        self._vectorizer = TfidfVectorizer(
            lowercase=True,
            stop_words="english",
            ngram_range=(1, 2),
            max_features=4096,
        )
        self._fitted = False

    def fit(self, texts: list[str]) -> None:
        if not texts:
            raise ValueError("Cannot fit an embedder on an empty corpus.")
        self._vectorizer.fit(texts)
        self._fitted = True

    def embed(self, texts: list[str]) -> np.ndarray:
        if not self._fitted:
            raise RuntimeError("TfidfEmbeddingProvider.fit() must be called before embed().")
        vectors = self._vectorizer.transform(texts).toarray().astype(np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return vectors / norms

    @property
    def is_fitted(self) -> bool:
        return self._fitted
