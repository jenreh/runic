"""The content layer: what a document consists of, without any ontology or model.

Every ingested document gets the same nodes: the document, its sections, its
pages when it has any, and its chunks in reading order.  A search can then
walk from a chunk to the text around it.  The functions here only compute the
rows; :class:`runic.rag.content_store.ContentWrites` writes them.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from runic.rag.domain import Chunk, ParsedDocument

__all__ = [
    "HEADING_NUMBER",
    "SECTION_SEPARATOR",
    "ContentLayer",
    "build_content",
    "document_id",
    "full_headings",
    "locate_chunks",
    "section_path",
    "text_hash",
]

SECTION_SEPARATOR = " > "

HEADING_NUMBER = re.compile(r"(\d+(?:\.\d+)*)\.?\s+\S")

type Row = dict[str, Any]


@dataclass
class ContentLayer:
    """The rows of one document.

    ``edges`` maps ``(source label, edge type, target label)`` to rows with the
    ids of both ends.
    """

    document: Row
    chunks: list[Chunk]
    sections: list[Row] = field(default_factory=list)
    pages: list[Row] = field(default_factory=list)
    edges: dict[tuple[str, str, str], list[Row]] = field(default_factory=dict)

    def link(self, source: tuple[str, str], edge: str, target: tuple[str, str]) -> None:
        """Add an edge between two nodes, each given as ``(label, id)``."""
        rows = self.edges.setdefault((source[0], edge, target[0]), [])
        rows.append({"a": source[1], "b": target[1]})


def document_id(source: str) -> str:
    """Return the id of the document that was read from *source*."""
    return "d" + hashlib.sha256(source.encode()).hexdigest()[:12]


def text_hash(*parts: str) -> str:
    """Return a short hash of *parts*."""
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]


def section_path(headings: tuple[str, ...]) -> str:
    """Return the headings above a chunk as one line."""
    return SECTION_SEPARATOR.join(headings)


def full_headings(
    headings: tuple[str, ...], seen: dict[str, tuple[str, ...]]
) -> tuple[str, ...]:
    """Complete a single numbered heading with the chapters above it.

    Many PDF files only give the last heading.  Its number shows the chapters
    above, e.g. ``2.3.1`` belongs to ``2.3`` and ``2``.  *seen* collects the
    headings of the document so far.
    """
    headings = tuple(heading for heading in headings if heading)
    match = HEADING_NUMBER.match(headings[0]) if len(headings) == 1 else None
    if match is None:
        return headings
    number = match[1].split(".")
    above: tuple[str, ...] = ()
    for length in range(len(number) - 1, 0, -1):
        if parent := seen.get(".".join(number[:length])):
            above = parent
            break
    seen[match[1]] = (*above, headings[0])
    return seen[match[1]]


def locate_chunks(document: ParsedDocument, chunks: list[Chunk]) -> list[Chunk]:
    """Give chunks of a plain text chunker the place in *document* where they begin.

    Such a chunker sees only the joined text.  Chunks are in reading order, so
    the search for the first line of a chunk goes on from the block in which the
    chunk before it began.
    """
    seen: dict[str, tuple[str, ...]] = {}
    paths = [full_headings(block.headings, seen) for block in document.blocks]
    located: list[Chunk] = []
    current = 0
    for chunk in chunks:
        first_line = chunk.text.split("\n", 1)[0].strip()
        for index in range(current, len(document.blocks)):
            if first_line in document.blocks[index].text:
                current = index
                break
        place: dict[str, Any] = {"title": document.title, "language": document.language}
        if document.blocks:
            block = document.blocks[current]
            place |= {
                "headings": paths[current],
                "page": block.page,
                "kind": block.kind,
            }
        located.append(chunk.model_copy(update=place))
    return located


def build_content(
    document: ParsedDocument,
    chunks: list[Chunk],
    *,
    version: str = "",
    metadata: Row | None = None,
    rules: str = "",
    many: bool = False,
) -> ContentLayer:
    """Compute all content nodes of *document* and the edges between them.

    *version* is part of the hash of the document, so a changed ontology leads
    to a new ingestion.  So are the *rules* by which the facts were read, which are
    the model and its prompt, or the mapping of a table.  *metadata* are checked
    fields of the project.  With *many* the document describes more than one thing.
    """
    root = document_id(document.source)
    body = [f"{chunk.text}\x1e{chunk.page}\x1e{chunk.headings}" for chunk in chunks]
    layer = ContentLayer(
        document={
            "id": root,
            "title": document.title,
            "source": document.source,
            "language": document.language,
            "media_type": document.media_type,
            "text_hash": text_hash(
                version, rules, document.title, str(many), repr(metadata or {}), *body
            ),
            "many_things": many,
            "ontology_version": version,
            "created_at": datetime.now(UTC).isoformat(),
            **(metadata or {}),
        },
        chunks=chunks,
    )
    sections: dict[tuple[str, ...], str] = {}
    pages: dict[int, str] = {}
    for previous, chunk in zip([None, *chunks], chunks, strict=False):
        above = _section_of(layer, chunk, root, sections)
        layer.link(above, "HAS_CHUNK", ("Chunk", chunk.id))
        if chunk.page is not None:
            if chunk.page not in pages:
                pages[chunk.page] = f"{root}-p{chunk.page}"
                layer.pages.append(
                    {
                        "id": pages[chunk.page],
                        "number": chunk.page,
                        "source": document.source,
                    }
                )
                layer.link(
                    ("ContentDocument", root),
                    "HAS_PAGE",
                    ("ContentPage", pages[chunk.page]),
                )
            layer.link(
                ("ContentPage", pages[chunk.page]), "HAS_CHUNK", ("Chunk", chunk.id)
            )
        if previous is not None:
            layer.link(("Chunk", previous.id), "NEXT_CHUNK", ("Chunk", chunk.id))
    return layer


def _section_of(
    layer: ContentLayer, chunk: Chunk, root: str, sections: dict[tuple[str, ...], str]
) -> tuple[str, str]:
    """Return the innermost section of *chunk*, creating missing ones."""
    above = ("ContentDocument", root)
    for level in range(1, len(chunk.headings) + 1):
        path = chunk.headings[:level]
        if path not in sections:
            sections[path] = f"{root}-s{len(sections)}"
            layer.sections.append(
                {
                    "id": sections[path],
                    "title": path[-1],
                    "path": section_path(path),
                    "level": level,
                    "seq": len(sections) - 1,
                    "source": chunk.source,
                }
            )
            layer.link(above, "HAS_SECTION", ("ContentSection", sections[path]))
        above = ("ContentSection", sections[path])
    return above
