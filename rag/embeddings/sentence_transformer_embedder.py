"""Optional embedding provider backed by `sentence-transformers`.

Not used by default (see `backend/app/core/config.py`'s `embedding_model`
setting, default `"tfidf"`) — this requires downloading pretrained model
weights, which isn't guaranteed to be available in every dev/CI
environment. Switch to it by setting `EMBEDDING_MODEL=sentence-transformers:<model-name>`,
e.g. `EMBEDDING_MODEL=sentence-transformers:all-MiniLM-L6-v2`, once the
model can actually be downloaded/cached in your environment.

`sentence-transformers` is intentionally NOT a hard dependency of this
project (see `backend/pyproject.toml`) — it's imported lazily here so
importing this module doesn't fail (and doesn't force everyone to
install a multi-hundred-MB ML stack) unless this specific provider is
actually selected.
"""

from __future__ import annotations

import numpy as np

from rag.embeddings.base import EmbeddingProvider

DEFAULT_MODEL_NAME = "all-MiniLM-L6-v2"


class SentenceTransformerEmbeddingProvider(EmbeddingProvider):
    """Pretrained sentence-transformers embedder. `fit()` is a no-op."""

    def __init__(self, model_name: str = DEFAULT_MODEL_NAME) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - exercised only if selected
            raise ImportError(
                "sentence-transformers is not installed. Install it with "
                "`poetry add sentence-transformers` (and its dependencies, "
                "including a torch build) to use this embedding provider, "
                "or use the default 'tfidf' provider instead."
            ) from exc

        self._model = SentenceTransformer(model_name)
        self._model_name = model_name

    def fit(self, texts: list[str]) -> None:
        # Pretrained model — nothing to fit on the corpus.
        return None

    def embed(self, texts: list[str]) -> np.ndarray:
        vectors = self._model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
        return vectors.astype(np.float32)

    @property
    def is_fitted(self) -> bool:
        return True
