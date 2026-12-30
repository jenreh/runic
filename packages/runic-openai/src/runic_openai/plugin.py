"""What ``runic-openai`` adds to ``runic.rag``.

Reading the settings loads this module, so the library of OpenAI is only imported when
a model is built.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic_ai import NativeOutput

from runic.rag.core.plugins import ChatPlugin, EmbedderPlugin

if TYPE_CHECKING:
    from pydantic_ai.models import Model

    from runic.rag.core.config import EmbeddingSettings, LLMSettings
    from runic.rag.core.ports import Embedder

__all__ = ["OLLAMA_CHAT", "OLLAMA_EMBEDDER", "OPENAI_CHAT", "OPENAI_EMBEDDER"]

# Ollama limits its answer to the format, but does not show the format to the model.
_FORMAT = "Answer with JSON that fits this schema:\n\n{schema}"


def _openai_chat(llm: LLMSettings) -> Model:
    from runic_openai.chat import openai_chat_model

    return openai_chat_model(llm)


def _ollama_chat(llm: LLMSettings) -> Model:
    from runic_openai.chat import ollama_chat_model

    return ollama_chat_model(llm)


def _openai_embedder(embedding: EmbeddingSettings) -> Embedder:
    from runic_openai.embedding import OpenAIEmbedder

    return OpenAIEmbedder(embedding)


def _ollama_embedder(embedding: EmbeddingSettings) -> Embedder:
    from runic_openai.embedding import OllamaEmbedder

    return OllamaEmbedder(embedding)


def _ollama_output_form(output_type: Any) -> Any:
    """Ask for a format, because Ollama keeps it, but not the arguments of a tool call."""
    return NativeOutput(output_type, template=_FORMAT)


OPENAI_CHAT = ChatPlugin(model="gpt-5.4-nano", build=_openai_chat)
OPENAI_EMBEDDER = EmbedderPlugin(
    model="text-embedding-3-small", dim=1536, build=_openai_embedder
)
# Ollama has no default model, because none is always there.
OLLAMA_CHAT = ChatPlugin(build=_ollama_chat, output_form=_ollama_output_form)
OLLAMA_EMBEDDER = EmbedderPlugin(build=_ollama_embedder)
