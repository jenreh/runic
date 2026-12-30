"""The chat models and embedders of OpenAI and Ollama for ``runic.rag``.

Ollama speaks the same protocol, so it needs no package of its own.  The library of
OpenAI is loaded with the first model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from runic_openai.configuration import OllamaSettings, OpenAISettings

if TYPE_CHECKING:
    from runic_openai.embedding import OllamaEmbedder, OpenAIEmbedder

__all__ = ["OllamaEmbedder", "OllamaSettings", "OpenAIEmbedder", "OpenAISettings"]


def __getattr__(name: str) -> Any:
    if name not in {"OllamaEmbedder", "OpenAIEmbedder"}:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from runic_openai import embedding

    return getattr(embedding, name)
