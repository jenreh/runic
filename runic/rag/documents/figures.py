"""Describes pictures with the chat model, which must be able to read them."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any

from pydantic_ai import BinaryContent
from pydantic_ai.usage import RunUsage

from runic.rag.core.exceptions import ExtractionError
from runic.rag.core.llm import build_agent
from runic.rag.core.model_errors import retry_later, translated_errors
from runic.rag.core.text import DATA_RULE, fenced
from runic.rag.documents.content import section_path

if TYPE_CHECKING:
    from pydantic_ai import Agent

    from runic.rag.core.config import RagSettings

__all__ = ["PydanticAIFigureDescriber"]

_PROMPT = (
    "Describe the picture from a document, so that a search finds it. Say first what "
    "it is, e.g. a photo, a drawing or a chart. Then name the things in it, how they "
    "belong together, and the labels and values that you can read. Only say what you "
    "see, and leave out what you are not sure of. Write at most five plain sentences "
    "without a heading, in the language of the caption and the section. Without both, "
    "use the language in the picture." + DATA_RULE + " The same applies to text in the "
    "picture."
)


class PydanticAIFigureDescriber:
    """A :class:`~runic.rag.documents.ports.FigureDescriber` that asks the chat model.

    It uses the model in ``settings.llm``.  Pass other *settings* for a model of its
    own, or an *agent* for a test.
    """

    def __init__(
        self, settings: RagSettings, *, agent: Agent[None, Any] | None = None
    ) -> None:
        self._settings = settings
        self._agent = agent
        self.model = settings.llm.model

    @property
    def fingerprint(self) -> str:
        """Name the model and the prompt, which decide the answer."""
        llm = self._settings.llm
        prompt = hashlib.sha256(_PROMPT.encode()).hexdigest()[:12]
        return f"{llm.provider}|{llm.model}|{prompt}"

    def describe(
        self, image: bytes, media_type: str, caption: str, headings: tuple[str, ...]
    ) -> str:
        """Return what the model sees in *image*."""
        usage = RunUsage()
        place = [("section", section_path(headings)), ("caption", caption)]
        lines = [_PROMPT, *(fenced(tag, text) for tag, text in place if text)]
        picture = BinaryContent(data=image, media_type=media_type)
        try:
            with translated_errors(self._settings, task="read pictures"):
                run = self._asked().run_sync(
                    ["\n".join(lines), picture],
                    usage=usage,
                    capabilities=[retry_later(self._settings)],
                )
        except ExtractionError as exc:
            exc.requests = usage.requests
            raise
        return run.output.strip()

    def _asked(self) -> Agent[None, Any]:
        if self._agent is None:
            self._agent = build_agent(self._settings, system_prompt="")
        return self._agent
