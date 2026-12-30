"""The account of Anthropic.

An application holds it as a section of its configuration.  Without that it comes from the
variables ``RUNIC_ANTHROPIC_*``.
"""

from __future__ import annotations

from appkit_commons.configuration.base import BaseConfig
from pydantic import SecretStr
from pydantic_settings import SettingsConfigDict

from runic.rag.core.config import environment_field
from runic.rag.core.injection import injected

__all__ = ["AnthropicSettings", "anthropic_settings"]


class AnthropicSettings(BaseConfig):
    """The key of Anthropic.  ``base_url`` is the address of a gateway."""

    model_config = SettingsConfigDict(
        env_prefix="RUNIC_ANTHROPIC_", env_file=".env", extra="ignore"
    )

    api_key: SecretStr | None = environment_field("ANTHROPIC_API_KEY", SecretStr)
    base_url: str | None = None


def anthropic_settings() -> AnthropicSettings:
    """Return the section of the application, else the variables."""
    return injected(AnthropicSettings) or AnthropicSettings()
