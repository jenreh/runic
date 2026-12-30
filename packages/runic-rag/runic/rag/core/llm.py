"""pydantic-ai model and agent construction for runic.rag.

The chat model comes from the plugin that ``llm.provider`` names.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from pydantic_ai import Agent

from runic.rag.core.config import RagSettings
from runic.rag.core.plugins import CHAT_MODELS

if TYPE_CHECKING:
    from pydantic_ai.models import Model

log = logging.getLogger(__name__)

__all__ = [
    "build_agent",
    "build_chat_model",
    "output_form",
]


def build_chat_model(settings: RagSettings) -> Model:
    """Construct the chat model that *settings* names."""
    model = CHAT_MODELS.load(settings.llm.provider).build(settings.llm)
    log.debug(
        "Built chat model %s via provider=%s", settings.llm.model, settings.llm.provider
    )
    return model


def output_form(settings: RagSettings, output_type: Any) -> Any:
    """Return how the model of the provider is asked for *output_type*."""
    if output_type is str:
        return output_type
    return CHAT_MODELS.load(settings.llm.provider).output_form(output_type)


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
