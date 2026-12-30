"""The content layer: what a document consists of, without any ontology or model.

Every ingested document gets the same nodes: the document, its sections, its
elements, which are the paragraphs, tables and figures, its pages when it has any,
and its chunks.  Sections, elements and chunks lead to the next one in reading
order, so a search can walk from a chunk to the text around it.  The functions here
only compute the rows; :class:`runic.rag.content_store.ContentWrites` writes them.
"""

from __future__ import annotations

import hashlib
import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import accumulate
from typing import TYPE_CHECKING, Any, Literal

from runic.rag.cross_references import add_cross_references
from runic.rag.domain import LeftOut
from runic.rag.references import caption_number, heading_number
from runic.rag.text import flat

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from runic.rag.domain import (
        Block,
        Chunk,
        DocumentName,
        ParsedDocument,
        Subject,
    )

__all__ = [
    "HEADING_NUMBER",
    "SECTION_SEPARATOR",
    "STRUCTURE_VERSION",
    "ContentLayer",
    "EmbeddingContext",
    "build_content",
    "document_id",
    "embedding_text",
    "full_headings",
    "heading_paths",
    "locate_chunks",
    "section_path",
    "text_hash",
]

SECTION_SEPARATOR = " > "

HEADING_NUMBER = re.compile(r"(\d+(?:\.\d+)*)\.?\s+\S")

STRUCTURE_VERSION = "2"
"""Raise this if the same document leads to other nodes, edges or chunk texts.

It is part of the hash of a document, so its next ingestion replaces the old graph.
"""

type EmbeddingContext = Literal["title_and_section", "section", "none"]
"""What is embedded together with the text of a chunk."""

type Row = dict[str, Any]
# The label and the id of a node.
type Ref = tuple[str, str]


@dataclass
class ContentLayer:
    """The rows of one document.

    ``edges`` maps ``(source label, edge type, target label)`` to rows with the
    ids of both ends and the properties of the edge.

    ``names`` holds the names of other documents in the text, and ``left_out`` the
    references that lead to no part of this one.
    """

    document: Row
    chunks: list[Chunk]
    sections: list[Row] = field(default_factory=list)
    elements: list[Row] = field(default_factory=list)
    pages: list[Row] = field(default_factory=list)
    edges: dict[tuple[str, str, str], list[Row]] = field(default_factory=dict)
    names: list[DocumentName] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)

    def link(self, source: Ref, edge: str, target: Ref, **properties: Any) -> None:
        """Add an edge between two nodes, each given as ``(label, id)``.

        All edges of one kind have the same *properties*.
        """
        rows = self.edges.setdefault((source[0], edge, target[0]), [])
        rows.append({"a": source[1], "b": target[1], **properties})


def document_id(source: str) -> str:
    """Return the id of the document that was read from *source*."""
    return "d" + hashlib.sha256(source.encode()).hexdigest()[:12]


def text_hash(*parts: str) -> str:
    """Return a short hash of *parts*."""
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]


def section_path(headings: tuple[str, ...]) -> str:
    """Return the headings above a chunk as one line."""
    return SECTION_SEPARATOR.join(headings)


def embedding_text(
    chunk: Chunk, context: EmbeddingContext = "title_and_section"
) -> str:
    """Return the text of *chunk* below its place in the document.

    A chunk often says only "the pump", so its embedding needs the name of the
    document and of the chapter.  The stored text of the chunk stays as it is.
    """
    title, headings = chunk.title, chunk.headings
    if context == "none":
        return chunk.text
    if context == "section":
        title = ""
    elif headings and flat(headings[0]) == flat(title):
        headings = headings[1:]
    return "\n".join(filter(None, [title, section_path(headings), chunk.text]))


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


def heading_paths(blocks: Sequence[Block]) -> list[tuple[str, ...]]:
    """Return all headings above each of *blocks*, from the chapter down."""
    seen: dict[str, tuple[str, ...]] = {}
    return [full_headings(block.headings, seen) for block in blocks]


def locate_chunks(document: ParsedDocument, chunks: list[Chunk]) -> list[Chunk]:
    """Give the chunks of a plain text chunker their place in *document*.

    Such a chunker sees only the joined text of the blocks.  A chunk gets the page and
    the headings of the block in which it begins.  Chunks are in reading order, so
    the search for one goes on from the place where the chunk before it began.
    """
    paths = heading_paths(document.blocks)
    # The chunker may have changed the spaces, so they do not count.
    texts = [_without_spaces(block.full_text) for block in document.blocks]
    starts = list(accumulate(map(len, texts), initial=0))[:-1]
    whole = "".join(texts)
    located: list[Chunk] = []
    begin = end = 0
    for chunk in chunks:
        begin, end = _find(chunk.text, whole, begin, end)
        first = max(0, bisect_right(starts, begin) - 1)
        last = max(first + 1, bisect_left(starts, end))
        blocks = tuple(n for n in range(len(texts))[first:last] if texts[n])
        place: dict[str, Any] = {
            "title": document.title,
            "language": document.language,
            "blocks": blocks,
        }
        if blocks:
            kinds = [document.blocks[n].kind for n in blocks]
            place |= {
                "headings": paths[blocks[0]],
                "page": document.blocks[blocks[0]].page,
                "kind": next((kind for kind in kinds if kind != "heading"), "text"),
            }
        located.append(chunk.model_copy(update=place))
    return located


def _without_spaces(text: str) -> str:
    return "".join(text.split())


def _find(text: str, whole: str, begin: int, end: int) -> tuple[int, int]:
    """Return where *text* stands in *whole*, from *begin* on.

    *end* is the end of the chunk before it, where most chunks begin.
    """
    piece = _without_spaces(text)
    start = end if whole.startswith(piece, end) else whole.find(piece, begin)
    if start >= 0:
        return start, start + len(piece)
    # The chunker changed the text, so only some of its lines can be found.
    lines = filter(None, map(_without_spaces, text.splitlines()))
    found = [
        (start, start + len(line))
        for line in lines
        if (start := whole.find(line, begin)) >= 0
    ]
    if not found:
        return begin, begin + 1
    first = min(found)
    return first[0], max(first[1], found[-1][1])


def build_content(
    document: ParsedDocument,
    chunks: list[Chunk],
    *,
    version: str = "",
    metadata: Row | None = None,
    rules: str = "",
    subject: Subject | None = None,
) -> ContentLayer:
    """Compute all content nodes of *document* and the edges between them.

    *version* is part of the hash of the document, so a changed ontology leads
    to a new ingestion.  So are the *rules* by which the facts were read, which are
    the model and its prompt, or the mapping of a table.  *metadata* are checked
    fields of the project.  The *subject* is stored, so that chunks can be read again
    without the file.
    """
    many = subject.many if subject else False
    root = document_id(document.source)
    layer = ContentLayer(
        document={
            "id": root,
            "title": document.title,
            "source": document.source,
            "language": document.language,
            "media_type": document.media_type,
            "text_hash": text_hash(
                STRUCTURE_VERSION,
                version,
                rules,
                document.title,
                str(many),
                repr(metadata or {}),
                *map(_block_mark, document.blocks),
                *(f"{c.text}\x1e{c.page}\x1e{c.headings}" for c in chunks),
            ),
            "many_things": many,
            "ontology_version": version,
            "extraction_subject": subject.model_dump_json() if subject else None,
            "created_at": datetime.now(UTC).isoformat(),
            **(metadata or {}),
        },
        chunks=chunks,
    )
    outline = _Outline(layer)
    places = _add_elements(layer, outline, document.blocks)
    _add_chunks(layer, outline, document.blocks, places)
    layer.left_out += silent_figures(document, chunks)
    _add_chapters(layer)
    add_cross_references(layer)
    return layer


def silent_figures(document: ParsedDocument, chunks: Iterable[Chunk]) -> list[LeftOut]:
    """Return the figures that no chunk holds, so that no search can find them."""
    held = {position for chunk in chunks for position in chunk.blocks}
    return [
        LeftOut(reason="figure without a searchable text", item=figure_name(block))
        for position, block in enumerate(document.blocks)
        if block.kind == "figure" and position not in held
    ]


def figure_name(block: Block) -> str:
    """Return how a report names a figure: by its caption or else its section."""
    page = f"page {block.page}" if block.page is not None else ""
    name = block.caption or section_path(block.headings)
    return ", ".join(filter(None, [name, page])) or "figure"


def _block_mark(block: Block) -> str:
    """Return everything of *block* that decides which nodes it leads to."""
    parts = [block.kind, block.text, block.caption, block.page, block.headings]
    if block.description:
        parts += [block.description, block.described_by]
    return "\x1e".join(map(str, parts))


@dataclass
class _Section:
    """The document or a section, with the newest section of each title in it."""

    node: Ref
    inside: dict[str, _Section] = field(default_factory=dict)
    last: _Section | None = None


class _Outline:
    """Adds the sections and pages of a document, each when it is needed."""

    def __init__(self, layer: ContentLayer) -> None:
        self._layer = layer
        self._root = _Section(("ContentDocument", layer.document["id"]))
        self._pages: dict[int, Ref] = {}

    def at(self, path: tuple[str, ...]) -> _Section:
        """Return the section with the headings *path*, or the document without any."""
        section = self._root
        for level, title in enumerate(path, 1):
            section = section.inside.get(title) or self._add(section, path[:level])
        return section

    def enter(self, path: tuple[str, ...]) -> _Section:
        """Begin a new section, also if there is one with the same headings."""
        return self._add(self.at(path[:-1]), path)

    def page(self, number: int) -> Ref:
        """Return the page with this *number*."""
        if number not in self._pages:
            document = self._layer.document
            page = ("ContentPage", f"{document['id']}-p{number}")
            self._layer.pages.append(
                {"id": page[1], "number": number, "source": document["source"]}
            )
            self._layer.link(self._root.node, "HAS_PAGE", page)
            self._pages[number] = page
        return self._pages[number]

    def _add(self, parent: _Section, path: tuple[str, ...]) -> _Section:
        document, sections = self._layer.document, self._layer.sections
        section = _Section(("ContentSection", f"{document['id']}-s{len(sections)}"))
        part = heading_number(path[-1])
        sections.append(
            {
                "id": section.node[1],
                "title": path[-1],
                "number": part[1] if part else None,
                "path": section_path(path),
                "level": len(path),
                "seq": len(sections),
                "source": document["source"],
            }
        )
        self._layer.link(parent.node, "HAS_SECTION", section.node)
        if parent.last is not None:
            self._layer.link(parent.last.node, "NEXT_SECTION", section.node)
        parent.inside[path[-1]] = parent.last = section
        return section


@dataclass(frozen=True)
class _Place:
    """Where a block stands. A heading and an empty block have no element."""

    section: Ref
    element: Ref | None = None


def _add_elements(
    layer: ContentLayer, outline: _Outline, blocks: Sequence[Block]
) -> list[_Place]:
    """Add the sections and the elements, and return the place of each block."""
    places: list[_Place] = []
    last: Ref | None = None
    for block, path in zip(blocks, heading_paths(blocks), strict=True):
        if block.kind == "heading":
            places.append(_Place(outline.enter(path).node))
            continue
        section = outline.at(path).node
        if block.kind != "figure" and not block.full_text.strip():
            places.append(_Place(section))
            continue
        number = len(layer.elements)
        element = ("ContentElement", f"{layer.document['id']}-e{number}")
        layer.elements.append(
            {
                "id": element[1],
                "kind": block.kind,
                "text": block.text,
                "caption": block.caption,
                "number": caption_number(block.kind, block.caption),
                "page": block.page,
                "bbox": list(block.bbox) if block.bbox else None,
                "description": block.description,
                "described_by": block.described_by,
                "seq": number,
                "source": layer.document["source"],
            }
        )
        layer.link(section, "HAS_ELEMENT", element)
        if last is not None:
            layer.link(last, "NEXT_ELEMENT", element)
        places.append(_Place(section, element))
        last = element
    return places


def _add_chunks(
    layer: ContentLayer,
    outline: _Outline,
    blocks: Sequence[Block],
    places: Sequence[_Place],
) -> None:
    """Link each chunk with its elements, sections and pages, and with the next one."""
    for previous, chunk in zip([None, *layer.chunks], layer.chunks, strict=False):
        node = ("Chunk", chunk.id)
        # A heading at the end of a chunk belongs to the text of the next one.
        held = [n for n in chunk.blocks if places[n].element] or chunk.blocks[:1]
        sections = [places[n].section for n in held]
        elements = [e for n in held if (e := places[n].element) is not None]
        numbers = [blocks[n].page for n in held] or [chunk.page]
        pages = [outline.page(number) for number in numbers if number is not None]
        sections = sections or [outline.at(chunk.headings).node]
        for place in dict.fromkeys([*sections, *elements, *pages]):
            layer.link(place, "HAS_CHUNK", node)
        if previous is not None:
            layer.link(("Chunk", previous.id), "NEXT_CHUNK", node)


def _add_chapters(layer: ContentLayer) -> None:
    """Store on each section which chapter it belongs to.

    A single top heading with the whole document below it is no chapter, but its
    children are.
    """
    top = [row for row in layer.sections if row["level"] == 1]
    level = 2 if len(top) == 1 else 1
    edge = ("ContentSection", "HAS_SECTION", "ContentSection")
    above = {row["b"]: row["a"] for row in layer.edges.get(edge, [])}
    chapters: dict[str, str] = {}
    for row in layer.sections:
        # A section comes after the one above it.
        is_inside = row["level"] > level
        chapters[row["id"]] = chapters[above[row["id"]]] if is_inside else row["id"]
        row["chapter_id"] = chapters[row["id"]]
