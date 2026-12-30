"""How a model reads one chunk, and what happens when it fails.

Both extractors ask the same way.  They differ only in the task, in the format of the
answer and in the question for what is missing.  Each kind of failure gets its own
answer:

* A temporary error is tried again with growing waits.
* A wrong format goes back to the model with the reason.
* If the chunk or the answer is too long, the chunk is read in two halves.
* If a person must change the settings, a :class:`~runic.rag.core.exceptions.ConfigError`
  stops the ingestion.
* If the quota of the provider is used up, a
  :class:`~runic.rag.core.exceptions.BudgetExceededError` stops further questions.
* Everything else is an :class:`~runic.rag.core.exceptions.ExtractionError` for this chunk.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic_ai.exceptions import (
    ModelContextWindowExceededError,
    OutputTokenLimitExceeded,
)
from pydantic_ai.usage import RunUsage

from runic.rag.core.domain import Extraction
from runic.rag.core.exceptions import ExtractionError
from runic.rag.core.llm import output_form
from runic.rag.core.model_errors import reason_of, retry_later, translated_errors
from runic.rag.core.text import DATA_RULE, fenced, plain_name
from runic.rag.documents.content import section_path
from runic.rag.extraction.quotes import SECTION_LABEL

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from pydantic_ai import Agent

    from runic.rag.core.config import RagSettings
    from runic.rag.core.domain import Chunk

log = logging.getLogger(__name__)

__all__ = ["ENDS_PROMPT", "ChunkReader", "chunk_prompt", "listed"]

ENDS_PROMPT = (
    "Your relations name the things in the <names> tags, but your entities do not "
    "contain them. Return each of them as an entity if the chunk names it. Return no "
    "relations." + DATA_RULE
)
"""The question for the ends of relations that the model forgot."""

# How often the model may correct an answer in the wrong format.
_CORRECTIONS = 3
# A text with fewer characters is not cut, because its answer cannot be too long.
_SHORTEST_CUT = 200
# Where a text may be cut, the best place first.
_BORDERS = (r"\n\n", r"\n", r"(?<=[.!?]) ", r" ")


class _TooLongError(Exception):
    """The chunk or the answer is too long for the model."""


def chunk_prompt(section: str, text: str) -> str:
    """Return a chunk below its headings. Neither can close its frame."""
    head = f"{fenced('section', SECTION_LABEL + section)}\n" if section else ""
    return head + fenced("chunk", text)


def listed(names: Iterable[str]) -> str:
    """Return *names* as data. They come from the document."""
    return fenced("names", ", ".join(f'"{name}"' for name in names))


@dataclass(frozen=True, kw_only=True)
class ChunkReader:
    """Asks a model for everything that one chunk says.

    ``convert`` turns an answer into an extraction, and ``ask_again`` returns the
    question for each further reading.  ``known`` are names that a relation may use
    although no entity has them.
    """

    agent: Agent[None, Any]
    settings: RagSettings
    output_type: Any
    convert: Callable[[Any], Extraction]
    ask_again: Callable[[Extraction], str]
    readings: int
    known: tuple[str, ...] = ()
    instructions: str | None = None

    def read(self, chunk: Chunk) -> Extraction:
        """Return what the model found, with the number of its answers."""
        usage = RunUsage()
        try:
            found = self._read(chunk, usage)
        except ExtractionError as exc:
            exc.requests = usage.requests
            raise
        log.debug(
            "Read %d entities and %d relations in chunk %s",
            len(found.entities),
            len(found.relations),
            chunk.id,
        )
        return found.model_copy(update={"requests": usage.requests})

    def _read(self, chunk: Chunk, usage: RunUsage) -> Extraction:
        """Read *chunk*, in two halves if it is too long."""
        try:
            return self._read_whole(chunk, usage)
        except _TooLongError as exc:
            halves = _halves(chunk.text, table=chunk.kind == "table")
            if not halves:
                raise ExtractionError(f"too long for the model: {exc}") from exc
            log.info("Chunk %s is too long for the model, reading halves", chunk.id)
            parts = [chunk.model_copy(update={"text": half}) for half in halves]
            return _joined(*(self._read(part, usage) for part in parts))

    def _read_whole(self, chunk: Chunk, usage: RunUsage) -> Extraction:
        """Ask for everything, then for what was missed, then for missing entities."""
        found = Extraction()
        prompt = chunk_prompt(section_path(chunk.headings), chunk.text)
        history: list[Any] = []
        for _ in range(self.readings):
            new, history = self._ask(prompt, history, usage)
            found = _joined(found, new)
            prompt = self.ask_again(found)
        if missing := _missing_ends(found, self.known):
            question = f"{ENDS_PROMPT}\n{listed(missing)}"
            new, _ = self._ask(question, history, usage)
            found = _joined(found, Extraction(entities=new.entities))
        return found

    def _ask(
        self, prompt: str, history: list[Any], usage: RunUsage
    ) -> tuple[Extraction, list[Any]]:
        """Ask once and return the answer with the conversation so far."""
        task = "answer in the format of the extraction"
        with translated_errors(self.settings, task=task):
            try:
                run = self.agent.run_sync(
                    prompt,
                    output_type=output_form(self.settings, self.output_type),
                    instructions=self.instructions,
                    message_history=history or None,
                    usage=usage,
                    retries={"output": _CORRECTIONS},
                    capabilities=[retry_later(self.settings)],
                )
            except (OutputTokenLimitExceeded, ModelContextWindowExceededError) as exc:
                raise _TooLongError(reason_of(exc)) from exc
        return self.convert(run.output), run.all_messages()


def _joined(*parts: Extraction) -> Extraction:
    return Extraction(
        entities=[entity for part in parts for entity in part.entities],
        relations=[relation for part in parts for relation in part.relations],
    )


def _missing_ends(found: Extraction, known: Iterable[str]) -> list[str]:
    """Return the ends of the relations that no entity has, in any spelling."""
    names = {plain_name(name) for name in (*known, *(e.name for e in found.entities))}
    ends = (end for r in found.relations for end in (r.source, r.target))
    return list({plain_name(e): e for e in ends if plain_name(e) not in names}.values())


def _halves(text: str, *, table: bool) -> tuple[str, str] | None:
    """Cut *text* near its middle, or return None if it is short.

    The second half of a table gets the lines above its first row too, because a cell
    without its header says nothing.
    """
    head = _table_head(text) if table else ""
    body = text[len(head) :]
    if len(body) < _SHORTEST_CUT:
        return None
    middle = len(body) // 2
    for border in _BORDERS:
        places = [match.end() for match in re.finditer(border, body)]
        place = min(places, key=lambda p: abs(p - middle), default=0)
        # A cut near an end would leave a half that is as long as before.
        if abs(place - middle) <= middle // 2:
            middle = place
            break
    return head + body[:middle].strip(), head + body[middle:].strip()


def _table_head(text: str) -> str:
    """Return the caption and the header, which end with the first line of cells."""
    match = re.match(r"(?:[^\n|]*\n)*[^\n]*\|[^\n]*\n", text)
    return match.group() if match else ""
