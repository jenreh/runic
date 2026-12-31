"""The Claude chat model."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from runic.rag.core.exceptions import ConfigError
from runic_anthropic.configuration import anthropic_settings

if TYPE_CHECKING:
    from runic.rag.core.config import LLMSettings

__all__ = ["build_chat_model"]


def build_chat_model(llm: LLMSettings) -> AnthropicModel:
    """Return the Claude model that *llm* names."""
    config = anthropic_settings()
    if not config.api_key:
        raise ConfigError(
            "RUNIC_ANTHROPIC_API_KEY or ANTHROPIC_API_KEY is required when "
            "llm.provider='anthropic'."
        )
    provider = AnthropicProvider(
        api_key=config.api_key.get_secret_value(), base_url=config.base_url
    )
    return AnthropicModel(llm.model, provider=provider)
