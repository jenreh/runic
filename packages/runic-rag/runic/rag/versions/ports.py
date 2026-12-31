"""What the relations between documents need from the graph."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from runic.rag.core.domain import (
        DocumentName,
        DocumentRelation,
        DocumentStatement,
        RetrievalContext,
        StoredDocument,
    )

__all__ = [
    "DocumentStore",
    "DocumentWriter",
]


@runtime_checkable
class DocumentStore(Protocol):
    """Knows the documents, so that a question can leave out those that are not valid."""

    def documents(self, fields: Sequence[str] = ...) -> list[StoredDocument]:
        """Return every document with its relations and the metadata *fields*.

        By default these are the version and the dates.
        """
        ...

    def document_names(self) -> dict[str, list[DocumentName]]:
        """Return how the text of each document names other ones."""
        ...

    def leave_out(
        self, context: RetrievalContext, without: Collection[str]
    ) -> RetrievalContext:
        """Return *context* without what only the documents in *without* state."""
        ...


@runtime_checkable
class DocumentWriter(Protocol):
    """Stores what a document is for others, e.g. that it replaces one."""

    def documents(self, fields: Sequence[str] = ...) -> list[StoredDocument]:
        """Return every document as this unit of work sees it."""
        ...

    def document_relations(self, source: str) -> list[DocumentRelation]:
        """Return the stored relations of a document, also the rejected ones."""
        ...

    def set_document_relations(
        self, source: str, relations: Sequence[DocumentRelation]
    ) -> None:
        """Store the *relations* of a document in place of the old ones."""
        ...

    def document_names(self) -> dict[str, list[DocumentName]]:
        """Return how the text of each document names other ones."""
        ...

    def set_document_names(self, source: str, names: Sequence[DocumentName]) -> None:
        """Store the *names* in the text of a document in place of the old ones."""
        ...

    def chunks_like(self, title: str) -> dict[str, dict[str, str]]:
        """Return the text of each chunk that can hold *title*, by source and id."""
        ...

    def document_statements(self, kinds: Mapping[str, str]) -> list[DocumentStatement]:
        """Return what the relations between things say about documents.

        *kinds* has the kind of relation between documents for each type of relation.
        """
        ...

    def link_documents(self, links: Mapping[str, Sequence[DocumentRelation]]) -> None:
        """Make the relations of each source in *links* the only edges of documents."""
        ...
