"""The configuration of the application, read from ``configuration/config.yaml``."""

from __future__ import annotations

from functools import lru_cache

from appkit_commons.configuration.configuration import (
    ApplicationConfig,
    Configuration,
)
from appkit_commons.registry import service_registry

from runic.rag import RagSettings
from runic_anthropic import AnthropicSettings
from runic_openai import OpenAISettings

__all__ = ["AppConfig", "configure"]


class AppConfig(ApplicationConfig):
    """The section ``app`` of the file, with one section for each package of runic."""

    rag: RagSettings
    anthropic: AnthropicSettings
    openai: OpenAISettings


@lru_cache(maxsize=1)
def configure() -> Configuration[AppConfig]:
    """Read the configuration and register its sections.

    The packages of the providers then find their accounts in the service registry.
    """
    return service_registry().configure(AppConfig)
