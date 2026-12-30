"""Embedding adapters for runic.rag.

Two interchangeable :class:`~runic.rag.core.ports.Embedder` implementations, both
backed by the OpenAI Python SDK's sync client (the Ollama variant simply points
that client at an OpenAI-compatible Ollama endpoint):

* :class:`OpenAIEmbedder` (default) — uses ``OPENAI_API_KEY`` and the optional
  ``openai_base_url``.
* :class:`OllamaEmbedder` (opt-in) — an OpenAI-compatible client pointed at
  ``OLLAMA_BASE_URL`` (default ``http://localhost:11434/v1``).

Both batch :meth:`embed_batch` into a single request and surface an empty or
failed provider response as a clear :class:`~runic.rag.core.exceptions.RagError`.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Protocol

from runic.rag.core.config import RagSettings
from runic.rag.core.exceptions import ConfigError, RagError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from openai import OpenAI

log = logging.getLogger(__name__)

__all__ = [
    "OllamaEmbedder",
    "OpenAIEmbedder",
]

_DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434/v1"


def _openai_client(*, api_key: str, base_url: str | None) -> OpenAI:
    """Return an OpenAI client; the import is lazy because it is optional."""
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise ConfigError(
            "This embedding provider needs the openai package: "
            "pip install 'runic-py[graphrag-openai]'"
        ) from exc
    return OpenAI(api_key=api_key, base_url=base_url)


class _EmbeddingResponse(Protocol):
    """Structural view of an embeddings response (only ``data`` is read)."""

    @property
    def data(self) -> object: ...


class _Embeddings(Protocol):
    """The ``embeddings`` namespace of an OpenAI-compatible client."""

    def create(self, *, model: str, input: list[str]) -> _EmbeddingResponse: ...  # noqa: A002


class _EmbeddingsClient(Protocol):
    """The narrow slice of the OpenAI client the embedder depends on (ISP)."""

    @property
    def embeddings(self) -> _Embeddings: ...


class _BaseEmbedder:
    """Shared embedding logic over an OpenAI-compatible sync client.

    The concrete subclasses only differ in how the client is constructed; all
    request shaping, batching and error handling lives here (DRY / SRP).
    """

    def __init__(self, settings: RagSettings, client: _EmbeddingsClient) -> None:
        self._model = settings.embedding.model
        self._dim = settings.embedding.dim
        self._client = client
        self._query_prefix = settings.embedding.query_prefix
        self._document_prefix = settings.embedding.document_prefix

    @property
    def fingerprint(self) -> str:
        """What decides a document vector; a part of the cache key."""
        parts = [self._model, self._endpoint, self._document_prefix]
        return "|".join(part for part in parts if part)

    _endpoint: str = ""

    @property
    def dimension(self) -> int:
        """The dimensionality of vectors produced by this embedder."""
        return self._dim

    def embed(self, text: str) -> list[float]:
        """Embed a question."""
        return self._request([self._query_prefix + text])[0]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Embed documents in one request; result order matches *texts*."""
        return self._request([self._document_prefix + text for text in texts])

    def _request(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        from openai import OpenAIError

        try:
            response = self._client.embeddings.create(
                model=self._model,
                input=texts,
            )
        except OpenAIError as exc:
            raise RagError(f"Embedding request failed: {exc}") from exc

        vectors = self._extract_vectors(response, expected=len(texts))
        log.debug(
            "Embedded %d text(s) with model=%s dim=%d",
            len(vectors),
            self._model,
            self._dim,
        )
        return vectors

    def _extract_vectors(
        self, response: _EmbeddingResponse, *, expected: int
    ) -> list[list[float]]:
        """Pull ordered embedding lists out of a provider response.

        Raises :class:`RagError` if the response is empty or its item count
        does not match the number of inputs.
        """
        data: Sequence[object] | None = getattr(response, "data", None)
        if not data:
            raise RagError("Embedding response contained no data.")
        if len(data) != expected:
            raise RagError(
                f"Embedding response size mismatch: expected {expected}, "
                f"got {len(data)}."
            )
        ordered = sorted(data, key=lambda item: getattr(item, "index", 0))
        vectors: list[list[float]] = []
        for item in ordered:
            embedding = getattr(item, "embedding", None)
            if not embedding:
                raise RagError("Embedding response contained an empty vector.")
            vectors.append([float(value) for value in embedding])
        return vectors


class OpenAIEmbedder(_BaseEmbedder):
    """Default embedder using the OpenAI embeddings endpoint."""

    def __init__(
        self, settings: RagSettings, *, client: _EmbeddingsClient | None = None
    ) -> None:
        super().__init__(settings, client or self._build_client(settings))
        self._endpoint = settings.embedding.base_url or ""

    @staticmethod
    def _build_client(settings: RagSettings) -> OpenAI:
        """Construct an OpenAI client from *settings* credentials."""
        if not settings.embedding.api_key:
            raise ConfigError(
                "OPENAI_API_KEY is required when embedding.provider='openai'."
            )
        return _openai_client(
            api_key=settings.embedding.api_key.get_secret_value(),
            base_url=settings.embedding.base_url,
        )


class OllamaEmbedder(_BaseEmbedder):
    """Opt-in embedder using an OpenAI-compatible Ollama endpoint."""

    def __init__(
        self, settings: RagSettings, *, client: _EmbeddingsClient | None = None
    ) -> None:
        super().__init__(settings, client or self._build_client(settings))
        url = settings.embedding.base_url or _DEFAULT_OLLAMA_BASE_URL
        self._endpoint = f"ollama|{url}"

    @staticmethod
    def _build_client(settings: RagSettings) -> OpenAI:
        """Construct an OpenAI-compatible client pointed at the Ollama server."""
        base_url = settings.embedding.base_url or _DEFAULT_OLLAMA_BASE_URL
        return _openai_client(api_key="ollama", base_url=base_url)
