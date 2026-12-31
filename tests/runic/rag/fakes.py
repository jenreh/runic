"""Deterministic, network-free fakes implementing the runic.rag ports."""

from __future__ import annotations

import hashlib
import json
import math
import threading
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from runic.rag.core.domain import (
    Chunk,
    DocumentLayout,
    Extraction,
    LayoutItem,
    LayoutRole,
    RetrievalContext,
)
from runic.rag.core.exceptions import ReadingError

if TYPE_CHECKING:
    from pydantic_ai.messages import ModelMessage

__all__ = [
    "CUT_OFF",
    "CloudReader",
    "FakeEmbedder",
    "FakeExtractor",
    "FakeReranker",
    "ScriptedModel",
]

CUT_OFF = "cut off"
"""An answer that ends in the middle, because it reached the limit of the model."""

type Step = dict[str, Any] | str | Exception


class FakeEmbedder:
    """Deterministic embedder: identical text → identical unit vector.

    Similar text need NOT map to similar vectors — only determinism and a
    stable dimension are guaranteed, which is all unit tests rely on.
    """

    def __init__(self, dim: int) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        self._dim = dim

    @property
    def dimension(self) -> int:
        """The fixed embedding dimension."""
        return self._dim

    def embed(self, text: str) -> list[float]:
        """Return a deterministic unit vector for *text*."""
        raw: list[float] = []
        counter = 0
        # Expand a sha256 stream until we have `dim` floats.
        while len(raw) < self._dim:
            digest = hashlib.sha256(f"{text}|{counter}".encode()).digest()
            for byte in digest:
                raw.append((byte / 255.0) * 2.0 - 1.0)
                if len(raw) >= self._dim:
                    break
            counter += 1
        norm = math.sqrt(sum(component * component for component in raw))
        if norm == 0.0:
            # Degenerate; return a canonical basis vector.
            vec = [0.0] * self._dim
            vec[0] = 1.0
            return vec
        return [component / norm for component in raw]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Embed each string; order matches *texts*."""
        return [self.embed(text) for text in texts]


class FakeExtractor:
    """Extractor returning canned :class:`Extraction` results.

    *canned* may be a mapping from chunk text to an :class:`Extraction`, or a
    callable taking the chunk and returning one. Unknown text yields an empty
    extraction when a mapping is used.
    """

    def __init__(
        self,
        canned: dict[str, Extraction] | Callable[[Chunk], Extraction],
    ) -> None:
        self._canned = canned

    def extract(self, chunk: Chunk, *, entity_types: list[str]) -> Extraction:  # noqa: ARG002
        """Return the canned extraction for *chunk*."""
        # isinstance narrows the union cleanly for the type checker (callable()
        # leaves the dict branch ambiguous); the value is re-narrowed because
        # isinstance(_, dict) loses the dict's value-type generic.
        if isinstance(self._canned, dict):
            match = self._canned.get(chunk.text)
            return match if isinstance(match, Extraction) else Extraction()
        return self._canned(chunk)


class FakeReranker:
    """Passthrough reranker: trims the first context to *top_k* entities/chunks."""

    def rerank(
        self, query: str, contexts: list[RetrievalContext], *, top_k: int
    ) -> RetrievalContext:
        """Return the first context, truncated to *top_k* entities and chunks."""
        if not contexts:
            return RetrievalContext(query=query)
        first = contexts[0]
        return RetrievalContext(
            query=first.query,
            entities=list(first.entities[:top_k]),
            chunks=list(first.chunks[:top_k]),
            relations=list(first.relations),
        )


class ScriptedModel:
    """A chat model that gives one step after the other, or lets a function choose.

    A step is an answer, an error of the provider or :data:`CUT_OFF`.  A function gets
    the first message, which holds the chunk, and the last one, e.g. a further
    question.  ``asked`` keeps the last message of each request.
    """

    def __init__(self, *steps: Step, choose: Callable[[str, str], Step] | None = None):
        self._steps = list(steps)
        self._choose = choose
        self._lock = threading.Lock()
        self.asked: list[str] = []

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        """Return or raise the next step."""
        first, last = (
            str(getattr(m.parts[-1], "content", ""))
            for m in (messages[0], messages[-1])
        )
        with self._lock:
            self.asked.append(last)
            step = self._choose(first, last) if self._choose else self._steps.pop(0)
        if isinstance(step, Exception):
            raise step
        text = '{"entities": [{"na' if step == CUT_OFF else json.dumps(step)
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, text)],
            finish_reason="length" if step == CUT_OFF else "stop",
        )

    def agent(self) -> Agent[None, Any]:
        """Return an agent that asks this model."""
        return Agent(FunctionModel(self))


class CloudReader:
    """A :class:`~runic.rag.documents.ports.DocumentReader` that is like a cloud service.

    It reads simple HTML files.  Like such a service it finds headings without a
    level, puts a caption into the text and returns no pictures.  Everything stands
    on page 1.
    """

    def __init__(
        self,
        *,
        suffixes: tuple[str, ...] = (".html",),
        version: str = "1",
        fails: bool = False,
    ) -> None:
        self._fails = fails
        self._suffixes = suffixes
        self.fingerprint = f"cloud|{version}"
        self.calls = 0

    def supports(self, source: str) -> bool:
        """Return whether *source* has one of the suffixes."""
        return source.lower().endswith(self._suffixes)

    def read(self, path: str | Path) -> DocumentLayout:
        """Return what is on the page at *path*."""
        self.calls += 1
        if self._fails or not self.supports(str(path)):
            raise ReadingError(path, "the service cannot read it")
        page = _HtmlPage()
        page.feed(Path(path).read_text(encoding="utf-8"))
        return DocumentLayout(items=page.items, media_type="text/html")


class _HtmlPage(HTMLParser):
    """Collects one item for each element of a page."""

    _ROLES: dict[str, LayoutRole] = {
        "h1": "title",
        "h2": "heading",
        "h3": "heading",
        "p": "paragraph",
        "caption": "paragraph",
        "li": "list",
        "title": "page_header",
    }

    def __init__(self) -> None:
        super().__init__()
        self.items: list[LayoutItem] = []
        self._text = ""
        self._rows: list[tuple[str, ...]] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],  # noqa: ARG002
    ) -> None:
        """Begin the text of *tag*; a tag such as ``b`` belongs to the text."""
        if tag in self._ROLES or tag in {"th", "td"}:
            self._text = ""
        if tag == "tr":
            self._rows.append(())

    def handle_data(self, data: str) -> None:
        """Add *data* to the text of the open element."""
        self._text += data

    def handle_endtag(self, tag: str) -> None:
        """Add the item of *tag*."""
        if tag in {"th", "td"}:
            self._rows[-1] = (*self._rows[-1], self._text)
        elif tag == "table":
            rows = tuple(self._rows)
            self.items.append(
                LayoutItem(role="table", rows=rows, header_rows=1, page=1)
            )
            self._rows = []
        elif role := self._ROLES.get(tag):
            text = f"- {self._text}" if tag == "li" else self._text
            self.items.append(LayoutItem(role=role, text=text, page=1))
