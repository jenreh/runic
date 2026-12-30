"""pydantic-ai model and agent construction for runic.rag.

Builds a chat model and an :class:`~pydantic_ai.Agent` from
:class:`~runic.rag.core.config.RagSettings`. Three providers are supported:

* ``openai`` (default) — uses ``OPENAI_API_KEY`` and the optional
  ``llm.base_url``.
* ``ollama`` — an OpenAI-compatible endpoint reached via
  :class:`~pydantic_ai.providers.openai.OpenAIProvider` configured with
  ``llm.base_url`` (default ``http://localhost:11434/v1``).
* ``anthropic`` — uses ``ANTHROPIC_API_KEY`` and the optional ``llm.base_url``.  It
  needs the ``anthropic`` package, which the extra ``graphrag-anthropic`` installs.

Verified against pydantic-ai-slim v1.107: ``OpenAIChatModel`` and
``OpenAIProvider`` live at the import paths used below.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from pydantic_ai import Agent, NativeOutput

from runic.rag.core.config import RagSettings
from runic.rag.core.exceptions import ConfigError

if TYPE_CHECKING:
    from pydantic_ai.models import Model
    from pydantic_ai.providers.openai import OpenAIProvider

log = logging.getLogger(__name__)

__all__ = [
    "build_agent",
    "build_chat_model",
    "output_form",
]

# Ollama limits its answer to the format, but does not show the format to the model.
_FORMAT = "Answer with JSON that fits this schema:\n\n{schema}"
_DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434/v1"


def _build_provider(settings: RagSettings) -> OpenAIProvider:
    """Return an OpenAI-compatible provider for the configured LLM backend."""
    try:
        from pydantic_ai.providers.openai import OpenAIProvider
    except ImportError as exc:
        raise ConfigError(
            f"llm.provider={settings.llm.provider!r} needs the openai package: "
            "pip install 'runic-py[graphrag-openai]'"
        ) from exc

    if settings.llm.provider == "ollama":
        base_url = settings.llm.base_url or _DEFAULT_OLLAMA_BASE_URL
        return OpenAIProvider(base_url=base_url, api_key="ollama")

    if not settings.llm.api_key:
        raise ConfigError("OPENAI_API_KEY is required when llm.provider='openai'.")
    return OpenAIProvider(
        api_key=settings.llm.api_key.get_secret_value(),
        base_url=settings.llm.base_url,
    )


def _build_anthropic_model(settings: RagSettings) -> Model:
    """Return a Claude model; the import is lazy because the package is optional."""
    if not settings.llm.api_key:
        raise ConfigError(
            "ANTHROPIC_API_KEY is required when llm.provider='anthropic'."
        )
    try:
        from pydantic_ai.models.anthropic import AnthropicModel
        from pydantic_ai.providers.anthropic import AnthropicProvider
    except ImportError as exc:
        raise ConfigError(
            "llm.provider='anthropic' needs the anthropic package: "
            "pip install 'runic-py[graphrag-anthropic]'"
        ) from exc
    provider = AnthropicProvider(
        api_key=settings.llm.api_key.get_secret_value(),
        base_url=settings.llm.base_url,
    )
    return AnthropicModel(settings.llm.model, provider=provider)


def build_chat_model(settings: RagSettings) -> Model:
    """Construct the chat model that *settings* names."""
    if settings.llm.provider == "anthropic":
        model: Model = _build_anthropic_model(settings)
    else:
        provider = _build_provider(settings)
        from pydantic_ai.models.openai import OpenAIChatModel

        model = OpenAIChatModel(settings.llm.model, provider=provider)
    log.debug(
        "Built chat model %s via provider=%s", settings.llm.model, settings.llm.provider
    )
    return model


def output_form(settings: RagSettings, output_type: Any) -> Any:
    """Return how the model is asked for *output_type*.

    Ollama keeps an answer to a format, but not the arguments of a tool call.
    """
    if settings.llm.provider != "ollama" or output_type is str:
        return output_type
    return NativeOutput(output_type, template=_FORMAT)


def build_agent(
    settings: RagSettings,
    *,
    output_type: Any = None,
    system_prompt: str,
) -> Agent[None, Any]:
    """Construct a pydantic-ai :class:`Agent` over the configured chat model.

    When *output_type* is None the agent yields plain ``str`` output; otherwise
    pydantic-ai validates the model response against the given schema.
    """
    model = build_chat_model(settings)
    if output_type is None:
        return Agent(model, system_prompt=system_prompt)
    form = output_form(settings, output_type)
    return Agent(model, output_type=form, system_prompt=system_prompt)
