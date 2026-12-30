"""Which documents are valid on a certain day.

A document stops being valid on two ways: its dates say so, or a newer document replaces
it.  Nothing is guessed, e.g. from a version number, because a wrong guess would hide a
valid document.  Nothing is stored either, so removing the new document is enough to make
the old one valid again.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from datetime import date

    from runic.rag.domain import StoredDocument

__all__ = ["REPLACES", "check_replaced", "not_valid", "on_day"]

REPLACES = "replaces"
"""The kind of relation from a new version of a document to the old one."""


def not_valid(documents: Iterable[StoredDocument], day: date) -> dict[str, str | None]:
    """Return the documents that are not valid on *day*, each with its successor.

    ``valid_from`` and ``valid_to`` are the first and the last valid day, and a document
    without dates is always valid.  A successor counts from its own ``valid_from``, also
    after its last day.  The successor is the newest one.  It is None if only the dates
    say that the document is not valid.
    """
    today = day.isoformat()
    documents = list(documents)
    known = {document.source for document in documents}
    started = [d for d in documents if _first_day(d) <= today]
    successors = {
        target: document.source
        for document in sorted(started, key=lambda d: (_first_day(d), d.source))
        for target in _replaced(document)
        if target in known
    }
    valid = {
        d.source for d in started if str(d.metadata.get("valid_to") or today) >= today
    }
    return {
        source: _newest(source, successors)
        for source in sorted(known)
        if source in successors or source not in valid
    }


def on_day(documents: Iterable[StoredDocument], day: date) -> list[StoredDocument]:
    """Return *documents* with ``valid`` and ``replaced_by`` as they are on *day*."""
    documents = list(documents)
    left_out = not_valid(documents, day)
    return [
        document.model_copy(
            update={
                "valid": document.source not in left_out,
                "replaced_by": left_out.get(document.source),
            }
        )
        for document in documents
    ]


def check_replaced(
    source: str, targets: Sequence[str], documents: Iterable[StoredDocument]
) -> None:
    """Raise a :class:`ValueError` if *source* replaces itself through *targets*.

    *documents* are those in the graph, whose relations can lead back to *source*.
    """
    replaced = {document.source: _replaced(document) for document in documents}
    seen: set[str] = set()
    ahead = list(targets)
    while ahead:
        current = ahead.pop()
        if current == source:
            raise ValueError(
                f"{source} would replace itself. A new version needs a source of its own."
            )
        if current not in seen:
            seen.add(current)
            ahead += replaced.get(current, [])


def _first_day(document: StoredDocument) -> str:
    return str(document.metadata.get("valid_from") or "")


def _replaced(document: StoredDocument) -> list[str]:
    return [r.target for r in document.relations if r.kind == REPLACES]


def _newest(source: str, successors: Mapping[str, str]) -> str | None:
    """Follow *successors* to the last one, or stop where a circle closes."""
    seen = {source}
    newest: str | None = None
    current = source
    while (following := successors.get(current)) is not None and following not in seen:
        seen.add(following)
        newest = current = following
    return newest
