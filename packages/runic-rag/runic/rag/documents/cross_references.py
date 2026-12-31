"""Links the chunks of a document to the sections, tables and figures that they name.

A link is only added if exactly one part of the document fits.  Everything else is
reported in ``ContentLayer.left_out``.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from runic.rag.core.domain import ITEM_LENGTH, LeftOut
from runic.rag.documents.references import (
    Reference,
    find_names,
    find_references,
    heading_number,
    names_in,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from runic.rag.documents.content import ContentLayer, Ref
    from runic.rag.documents.references import Part

__all__ = ["add_cross_references"]

_NO_PART = "this document has no such part"
_SEVERAL = "several parts of this document have this number"
_ELSEWHERE = "the part belongs to another document"


def add_cross_references(layer: ContentLayer) -> None:
    """Add the references inside the document, and the names of other ones."""
    parts = _parts_of(layer)
    own = _parts_of_chunks(layer)
    layer.names = names_in(
        {chunk.id: chunk.document_text for chunk in layer.chunks},
        without={part for part in parts if part[0] == "annex"},
    )
    for chunk in layer.chunks:
        # A chunk does not lead to its own place, and only once to another one.
        known = own[chunk.id]
        for reference in _references_in(chunk.document_text, parts):
            part = (reference.kind, reference.number)
            if part in known and not reference.elsewhere:
                continue
            targets = parts.get(part, [])
            if reason := _reason_against(reference, targets):
                item = reference.quote[:ITEM_LENGTH]
                layer.left_out.append(
                    LeftOut(reason=reason, item=item, chunk_id=chunk.id)
                )
            else:
                known.add(part)
                node = ("Chunk", chunk.id)
                layer.link(node, "CROSS_REFERENCES", targets[0], quote=reference.quote)


def _references_in(text: str, parts: dict[Part, list[Ref]]) -> Iterator[Reference]:
    """Yield the references in *text*, except those that name another document.

    Such a reference leads to this document, see :mod:`runic.rag.versions.relations`.
    """
    names = find_names(text)
    quotes = {name.quote for name in names}
    for reference in find_references(text):
        if not (reference.elsewhere and reference.quote in quotes):
            yield reference
    for name in names:
        if name.part in parts:
            yield Reference(*name.part, quote=name.quote)


def _reason_against(reference: Reference, targets: list[Ref]) -> str:
    if reference.elsewhere:
        return _ELSEWHERE
    if len(targets) == 1:
        return ""
    return _SEVERAL if targets else _NO_PART


def _parts_of(layer: ContentLayer) -> dict[Part, list[Ref]]:
    """Return the numbered parts of the document."""
    parts: dict[Part, list[Ref]] = defaultdict(list)
    for row in layer.sections:
        if part := heading_number(row["title"]):
            parts[part].append(("ContentSection", row["id"]))
    captions: set[tuple[str, str]] = set()
    for row in layer.elements:
        # A table that goes on on the next page has the caption of its first part.
        if row["number"] and (row["kind"], row["caption"]) not in captions:
            captions.add((row["kind"], row["caption"]))
            parts[row["kind"], row["number"]].append(("ContentElement", row["id"]))
    return dict(parts)


def _parts_of_chunks(layer: ContentLayer) -> dict[str, set[Part]]:
    """Return the numbered parts in which each chunk stands."""
    numbers: dict[str, Part | None] = {
        row["id"]: heading_number(row["title"]) for row in layer.sections
    }
    numbers |= {
        row["id"]: (row["kind"], row["number"]) if row["number"] else None
        for row in layer.elements
    }
    own: dict[str, set[Part]] = defaultdict(set)
    for (_, edge, _), rows in layer.edges.items():
        if edge == "HAS_CHUNK":
            for row in rows:
                if part := numbers.get(row["a"]):
                    own[row["b"]].add(part)
    return own
