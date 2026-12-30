"""Settings of the models: one generic shape for the chat model and the embedder."""

from __future__ import annotations

import os
from typing import Literal, Self

from dotenv import dotenv_values
from pydantic import SecretStr, model_validator

from runic.rag.core.config._base import SettingsSection, section_config
from runic.rag.core.domain import EmbeddingContext
from runic.rag.core.exceptions import ConfigError

__all__ = ["EmbeddingSettings", "LLMSettings", "ModelSettings"]

_ANTHROPIC_MODEL = "claude-haiku-5-5"
_LOCAL_EMBEDDING_MODEL = "BAAI/bge-m3"
_LOCAL_EMBEDDING_DIM = 1024

# The variables that the clients of the providers read themselves.
_KEY_VARIABLES = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
_URL_VARIABLES = {"ollama": "OLLAMA_BASE_URL"}


def _environment_value(variables: dict[str, str], provider: str) -> str | None:
    """Return the value of the variable of *provider*, also from ``.env``."""
    name = variables.get(provider)
    if name is None:
        return None
    return os.environ.get(name) or dotenv_values(".env").get(name)


class ModelSettings(SettingsSection):
    """A model of a provider and how to reach it.

    Without an ``api_key`` or ``base_url``, the variable of the provider is used:
    ``OPENAI_API_KEY``, ``ANTHROPIC_API_KEY`` or ``OLLAMA_BASE_URL``.
    """

    provider: str
    model: str
    api_key: SecretStr | None = None
    base_url: str | None = None

    @model_validator(mode="after")
    def _from_the_provider_variables(self) -> Self:
        if self.api_key is None and (
            key := _environment_value(_KEY_VARIABLES, self.provider)
        ):
            self.api_key = SecretStr(key)
        if self.base_url is None:
            self.base_url = _environment_value(_URL_VARIABLES, self.provider)
        return self


class LLMSettings(ModelSettings):
    """The chat model for extraction and answers (``RUNIC_RAG_LLM__*``)."""

    model_config = section_config("LLM")

    # The default model belongs to OpenAI; Anthropic has its own default.
    # Each model narrows the providers that the generic shape allows.
    provider: Literal["openai", "ollama", "anthropic"] = "openai"  # ty: ignore[incompatible-mutable-override]
    model: str = "gpt-5.4-nano"

    @model_validator(mode="after")
    def _default_model(self) -> Self:
        """Use a Claude model when only the provider was changed."""
        if self.provider == "anthropic" and "model" not in self.model_fields_set:
            self.model = _ANTHROPIC_MODEL
        return self


class EmbeddingSettings(ModelSettings):
    """The embedder, independent of the chat model (``RUNIC_RAG_EMBEDDING__*``)."""

    model_config = section_config("EMBEDDING")

    # "sentence-transformers" runs the model locally and is the default for
    # Anthropic, which has no embedding model.
    provider: Literal["openai", "ollama", "sentence-transformers"] = "openai"  # ty: ignore[incompatible-mutable-override]
    model: str = "text-embedding-3-small"
    dim: int = 1536
    # Instructions that some local models expect, e.g. "query: " and "passage: ".
    query_prefix: str = ""
    document_prefix: str = ""
    # What is embedded together with a chunk: the title of the document and the path of
    # headings, only the path, or nothing. A change needs a new ingestion.
    context: EmbeddingContext = "title_and_section"
    # Max texts per embed_batch request during ingestion (<=0 → one request).
    batch_size: int = 128

    @model_validator(mode="after")
    def _default_local_model(self) -> Self:
        """Pick a model and dimension that fit the local embedder."""
        if self.provider != "sentence-transformers":
            return self
        if "model" not in self.model_fields_set:
            self.model = _LOCAL_EMBEDDING_MODEL
        if "dim" not in self.model_fields_set:
            self.dim = _LOCAL_EMBEDDING_DIM
        return self

    def moved_to_local(self) -> EmbeddingSettings:
        """Return these settings for the local embedder.

        Raises :class:`~runic.rag.core.exceptions.ConfigError` if they still describe an
        OpenAI model.
        """
        update: dict[str, object] = {"provider": "sentence-transformers"}
        if "model" in self.model_fields_set:
            leftover = self.model.startswith("text-embedding-")
        else:
            leftover = (
                "dim" in self.model_fields_set and self.dim != _LOCAL_EMBEDDING_DIM
            )
            update["model"] = _LOCAL_EMBEDDING_MODEL
        if leftover:
            raise ConfigError(
                "With llm.provider='anthropic' embeddings are now created locally, "
                "but the embedding settings are those of an OpenAI model. Set "
                "RUNIC_RAG_EMBEDDING__PROVIDER=openai to keep it, or remove "
                "RUNIC_RAG_EMBEDDING__MODEL and RUNIC_RAG_EMBEDDING__DIM."
            )
        if "dim" not in self.model_fields_set:
            update["dim"] = _LOCAL_EMBEDDING_DIM
        return self.model_copy(update=update)
