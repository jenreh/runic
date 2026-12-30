"""Chat models that speak the protocol of OpenAI."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from runic.rag.core.exceptions import ConfigError
from runic_openai.configuration import ollama_settings, openai_settings

if TYPE_CHECKING:
    from runic.rag.core.config import LLMSettings

__all__ = ["ollama_chat_model", "openai_chat_model"]


def openai_chat_model(llm: LLMSettings) -> OpenAIChatModel:
    """Return the model of OpenAI that *llm* names."""
    config = openai_settings()
    if not config.api_key:
        raise ConfigError(
            "RUNIC_OPENAI_API_KEY or OPENAI_API_KEY is required when "
            "llm.provider='openai'."
        )
    provider = OpenAIProvider(
        api_key=config.api_key.get_secret_value(), base_url=config.base_url
    )
    return OpenAIChatModel(llm.model, provider=provider)


def ollama_chat_model(llm: LLMSettings) -> OpenAIChatModel:
    """Return the model of Ollama that *llm* names."""
    if not llm.model:
        raise ConfigError(
            "RUNIC_RAG_LLM__MODEL is required when llm.provider='ollama'."
        )
    provider = OpenAIProvider(base_url=ollama_settings().base_url, api_key="ollama")
    return OpenAIChatModel(llm.model, provider=provider)
