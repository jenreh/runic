"""The embedders of OpenAI and Ollama.

Both use the sync client of the OpenAI SDK, because Ollama speaks the same protocol.
:meth:`embed_batch` is one request, and an empty or failed answer is a
:class:`~runic.rag.core.exceptions.RagError`.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Protocol

from openai import OpenAI, OpenAIError

from runic.rag.core.exceptions import ConfigError, RagError
from runic_openai.configuration import (
    OllamaSettings,
    OpenAISettings,
    ollama_settings,
    openai_settings,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from runic.rag.core.config import EmbeddingSettings


log = logging.getLogger(__name__)

__all__ = [
    "OllamaEmbedder",
    "OpenAIEmbedder",
]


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

    def __init__(self, settings: EmbeddingSettings, client: _EmbeddingsClient) -> None:
        self._model = settings.model
        self._dim = settings.dim
        self._client = client
        self._query_prefix = settings.query_prefix
        self._document_prefix = settings.document_prefix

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
    """Embedder using the OpenAI embeddings endpoint."""

    def __init__(
        self,
        settings: EmbeddingSettings,
        *,
        config: OpenAISettings | None = None,
        client: _EmbeddingsClient | None = None,
    ) -> None:
        config = config or openai_settings()
        super().__init__(settings, client or self._build_client(config))
        self._endpoint = config.base_url or ""

    @staticmethod
    def _build_client(config: OpenAISettings) -> OpenAI:
        if not config.api_key:
            raise ConfigError(
                "RUNIC_OPENAI_API_KEY or OPENAI_API_KEY is required when "
                "embedding.provider='openai'."
            )
        return OpenAI(
            api_key=config.api_key.get_secret_value(), base_url=config.base_url
        )


class OllamaEmbedder(_BaseEmbedder):
    """Embedder using an OpenAI-compatible Ollama endpoint."""

    def __init__(
        self,
        settings: EmbeddingSettings,
        *,
        config: OllamaSettings | None = None,
        client: _EmbeddingsClient | None = None,
    ) -> None:
        if not settings.model or settings.dim <= 0:
            raise ConfigError(
                "RUNIC_RAG_EMBEDDING__MODEL and RUNIC_RAG_EMBEDDING__DIM are required "
                "when embedding.provider='ollama'."
            )
        url = (config or ollama_settings()).base_url
        super().__init__(settings, client or OpenAI(api_key="ollama", base_url=url))
        self._endpoint = f"ollama|{url}"
