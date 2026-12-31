"""What ``runic-anthropic`` adds to ``runic.rag``.

Reading the settings loads this module, so the library of Anthropic is only imported
when a model is built.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from runic.rag.core.plugins import ChatPlugin

if TYPE_CHECKING:
    from pydantic_ai.models import Model

    from runic.rag.core.config import LLMSettings

__all__ = ["CHAT"]


def _chat(llm: LLMSettings) -> Model:
    from runic_anthropic.chat import build_chat_model

    return build_chat_model(llm)


CHAT = ChatPlugin(model="claude-haiku-5-5", build=_chat)
