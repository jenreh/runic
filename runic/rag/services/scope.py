"""Which documents a question may use, and what they are called.

A question leaves out every document that is not valid on its day.  All searches and
lists get the same :class:`Scope`, so that no part of an answer comes from a document
that another part leaves out.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from runic.rag.validity import on_day

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from runic.rag.domain import Answer, RetrievalContext, StoredDocument

__all__ = ["Scope", "as_day"]


def as_day(value: date | str | None) -> date:
    """Return *value* as a day; without it, today."""
    if value is None:
        value = datetime.now().astimezone()
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(value) if isinstance(value, str) else value


@dataclass(frozen=True)
class Scope:
    """What one question may use.

    ``documents`` holds every document of the graph by its source, and ``without`` the
    sources of those that the question leaves out.  ``names`` holds a different name for
    each of the others, because a list compares documents by their names.  ``only``
    limits the chunks to those with these values.
    """

    documents: Mapping[str, StoredDocument] = field(default_factory=dict)
    only: Mapping[str, Any] | None = None
    without: frozenset[str] = frozenset()
    names: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def on(
        cls,
        day: date,
        documents: Iterable[StoredDocument],
        *,
        only: Mapping[str, Any] | None = None,
        include_outdated: bool = False,
    ) -> Scope:
        """Return the scope of a question that is asked for *day*.

        A document that *only* names by its source is never left out.
        """
        known = {document.source: document for document in on_day(documents, day)}
        named = (only or {}).get("source")
        used = {
            source: document.name
            for source, document in known.items()
            if document.valid or include_outdated or source == named
        }
        often = Counter(used.values())
        return cls(
            documents=known,
            only=only,
            without=frozenset(known) - frozenset(used),
            names={
                source: name if often[name] == 1 else f"{name} ({source})"
                for source, name in used.items()
            },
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
