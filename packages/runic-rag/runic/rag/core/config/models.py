"""Which model does which work.

These settings only choose: the provider by the name of its plugin, and the model.  The key
and the address of a provider are in the configuration of its own package.
"""

from __future__ import annotations

from typing import Any

from pydantic import model_validator

from runic.rag.core.config._base import SettingsSection, section_config
from runic.rag.core.domain import EmbeddingContext

__all__ = ["EmbeddingSettings", "LLMSettings"]


class _ModelSettings(SettingsSection):
    provider: str = ""
    model: str = ""

    @model_validator(mode="before")
    @classmethod
    def _without_empty_values(cls, values: dict[str, Any]) -> dict[str, Any]:
        """Treat an empty value, e.g. ``null`` in YAML, like one that is missing."""
        return {name: value for name, value in values.items() if value is not None}


class LLMSettings(_ModelSettings):
    """The chat model for extraction and answers (``RUNIC_RAG_LLM__*``)."""

    model_config = section_config("LLM")


class EmbeddingSettings(_ModelSettings):
    """The embedder, independent of the chat model (``RUNIC_RAG_EMBEDDING__*``)."""

    model_config = section_config("EMBEDDING")

    dim: int = 0
    # Instructions that some models expect, e.g. "query: " and "passage: ".
    query_prefix: str = ""
    document_prefix: str = ""
    # What is embedded together with a chunk: the title of the document and the path of
    # headings, only the path, or nothing. A change needs a new ingestion.
    context: EmbeddingContext = "title_and_section"
    # Max texts per embed_batch request during ingestion (<=0 → one request).
    batch_size: int = 128
