"""Which documents a question may use, and what they are called.

A question leaves out every document that is not valid on its day.  All searches and
lists get the same :class:`Scope`, so that no part of an answer comes from a document
that another part leaves out.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from runic.rag.versions.validity import AMENDS, ANNEX_OF, DocumentsOnDay, unique_names

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from runic.rag.core.domain import Answer, RetrievalContext, StoredDocument

__all__ = ["Scope", "as_day"]


def as_day(value: date | str | None) -> date:
    """Return *value* as a day; without it, today."""
    if value is None:
        value = datetime.now().astimezone()
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(value) if isinstance(value, str) else value


def _kinds(include_related: bool | Collection[str]) -> Collection[str]:
    """Return the kinds of relations that a question follows."""
    if isinstance(include_related, bool):
        return (ANNEX_OF, AMENDS)
    return [include_related] if isinstance(include_related, str) else include_related


@dataclass(frozen=True)
class Scope:
    """What one question may use.

    ``documents`` holds every document of the graph by its source, and ``without`` the
    sources of those that the question leaves out.  ``names`` holds a different name for
    each of the others, because a list compares documents by their names.  ``only``
    limits the chunks to those with these values.

    ``is_filtered`` says that the question chooses its documents.  Then no fact of
    another document may get into the answer, also if ``only`` is empty.
    """

    documents: Mapping[str, StoredDocument] = field(default_factory=dict)
    only: Mapping[str, Any] | None = None
    without: frozenset[str] = frozenset()
    names: Mapping[str, str] = field(default_factory=dict)
    is_filtered: bool = False

    @classmethod
    def on(
        cls,
        day: date,
        documents: Iterable[StoredDocument],
        *,
        only: Mapping[str, Any] | None = None,
        include_outdated: bool = False,
        include_related: bool | Collection[str] = False,
    ) -> Scope:
        """Return the scope of a question that is asked for *day*.

        A document that *only* names by its source is never left out.  With
        *include_related* the question also covers the documents that belong to it.
        """
        there = DocumentsOnDay(documents, day)
        known = {document.source: document for document in there.described()}
        only = dict(only or {})
        is_filtered = bool(only)
        named = only.get("source")
        if include_related:
            if named is None:
                raise ValueError(
                    "include_related needs the source of a document, "
                    "e.g. only={'source': 'b.pdf'}"
                )
            # The sources are chosen here, so the filter only has the other fields.
            del only["source"]
            chosen = {named} | there.related_to(
                named, _kinds(include_related), include_outdated=include_outdated
            )
        else:
            chosen = {
                source
                for source, document in known.items()
                if document.valid or include_outdated or source == named
            }
        used = {source: d for source, d in known.items() if source in chosen}
        return cls(
            documents=known,
            only=only or None,
            without=frozenset(known) - frozenset(used),
            names=unique_names(used),
            is_filtered=is_filtered,
        )

    def limited_to(self, sources: Iterable[str]) -> Scope:
        """Return this scope without all other documents. The names stay the same."""
        names = {s: self.names[s] for s in sources if s in self.names}
        return replace(
            self, names=names, without=frozenset(self.documents) - frozenset(names)
        )

    def with_documents(self, context: RetrievalContext) -> RetrievalContext:
        """Add the documents behind *context*, and those that have replaced them."""
        sources = {chunk.source for chunk in context.chunks}
        sources |= {source for hit in context.relations for source in hit.documents}
        found = [d for s, d in self.documents.items() if s in sources]
        sources |= {d.replaced_by for d in found if d.replaced_by}
        shown = [d for s, d in self.documents.items() if s in sources]
        return context.model_copy(update={"documents": shown})

    def labelled(self, answer: Answer) -> Answer:
        """Add the title and the version of its document to each citation."""
        context = answer.context and self.with_documents(answer.context)
        citations = [
            citation.model_copy(update={"document": document.name})
            if (document := self.documents.get(citation.source))
            else citation
            for citation in answer.citations
        ]
        return answer.model_copy(update={"citations": citations, "context": context})
