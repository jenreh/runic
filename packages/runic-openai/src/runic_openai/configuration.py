"""The accounts of OpenAI and Ollama.

An application holds them as sections of its configuration.  Without that they come from the
variables ``RUNIC_OPENAI_*`` and ``RUNIC_OLLAMA_*``.
"""

from __future__ import annotations

from appkit_commons.configuration.base import BaseConfig
from pydantic import SecretStr
from pydantic_settings import SettingsConfigDict

from runic.rag.core.config import environment_field
from runic.rag.core.injection import injected

__all__ = ["OllamaSettings", "OpenAISettings", "ollama_settings", "openai_settings"]


class OpenAISettings(BaseConfig):
    """The key and the address of OpenAI, or of a server with the same protocol."""

    model_config = SettingsConfigDict(
        env_prefix="RUNIC_OPENAI_", env_file=".env", extra="ignore"
    )

    api_key: SecretStr | None = environment_field("OPENAI_API_KEY", SecretStr)
    base_url: str | None = None


class OllamaSettings(BaseConfig):
    """The address of Ollama."""

    model_config = SettingsConfigDict(
        env_prefix="RUNIC_OLLAMA_", env_file=".env", extra="ignore"
    )

    base_url: str = environment_field(
        "OLLAMA_BASE_URL", default="http://localhost:11434/v1"
    )


def openai_settings() -> OpenAISettings:
    """Return the section of the application, else the variables."""
    return injected(OpenAISettings) or OpenAISettings()


def ollama_settings() -> OllamaSettings:
    """Return the section of the application, else the variables."""
    return injected(OllamaSettings) or OllamaSettings()
