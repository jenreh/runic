"""An embedder that runs an open model on the own machine.

:class:`SentenceTransformerEmbedder` needs no API key. The default model is
``BAAI/bge-m3`` (MIT licence, multilingual). Models that expect an instruction in front
of the text get it from ``embedding.query_prefix`` and ``embedding.document_prefix``.
"""

from __future__ import annotations

import functools
import logging
import threading
from typing import Any, Protocol

from runic.rag.core.config import EmbeddingSettings
from runic.rag.core.exceptions import ConfigError, RagError

log = logging.getLogger(__name__)

__all__ = ["SentenceTransformerEmbedder"]


class _Model(Protocol):
    """The narrow slice of ``SentenceTransformer`` the embedder depends on."""

    def encode(self, inputs: list[str], **kwargs: Any) -> Any: ...


_LOAD_LOCK = threading.Lock()


@functools.cache
def _load(name: str) -> _Model:
    """Load *name* once per process."""
    # The import loads torch, which takes seconds.
    from sentence_transformers import SentenceTransformer

    try:
        return SentenceTransformer(name)
    except (OSError, ValueError) as exc:
        raise ConfigError(f"Cannot load embedding model {name!r}: {exc}") from exc


class SentenceTransformerEmbedder:
    """Embedder that runs an open model locally.

    :meth:`embed` is for questions and :meth:`embed_batch` is for documents,
    which is how the pipeline calls them.
    """

    def __init__(
        self, settings: EmbeddingSettings, *, model: _Model | None = None
    ) -> None:
        self._name = settings.model
        self._dim = settings.dim
        self._query_prefix = settings.query_prefix
        self._document_prefix = settings.document_prefix
        self._model = model

    @property
    def fingerprint(self) -> str:
        """What decides a document vector; a part of the cache key."""
        return f"sentence-transformers|{self._name}|{self._dim}|{self._document_prefix}"

    @property
    def dimension(self) -> int:
        """The dimensionality of vectors produced by this embedder."""
        return self._dim

    def embed(self, text: str) -> list[float]:
        """Embed a question."""
        return self._encode([text], self._query_prefix)[0]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Embed documents; result order matches *texts*."""
        if not texts:
            return []
        return self._encode(texts, self._document_prefix)

    def _encode(self, texts: list[str], prefix: str) -> list[list[float]]:
        with _LOAD_LOCK:
            model = self._model = self._model or _load(self._name)
        try:
            encoded = model.encode(
                texts,
                # None keeps the default prompt of the model.
                prompt=prefix or None,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        except (RuntimeError, ValueError) as exc:
            raise RagError(f"Embedding request failed: {exc}") from exc

        vectors = [[float(value) for value in vector] for vector in encoded]
        if len(vectors[0]) != self._dim:
            raise RagError(
                f"Model {self._name!r} returns {len(vectors[0])} dimensions, but "
                f"{self._dim} are configured. Set "
                f"RUNIC_RAG_EMBEDDING__DIM={len(vectors[0])}."
            )
        log.debug("Embedded %d text(s) with model=%s", len(vectors), self._name)
        return vectors
