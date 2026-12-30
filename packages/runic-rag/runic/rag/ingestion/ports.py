"""What the ingestion needs from the graph store."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Sequence

    from runic.rag.core.domain import Chunk, UnreadDocument
    from runic.rag.documents.content import ContentLayer
    from runic.rag.extraction.facts import GraphFacts

__all__ = [
    "ContentWriter",
    "ExtractionStore",
]


@runtime_checkable
class ExtractionStore(Protocol):
    """Knows which chunks were read, so the missing ones can be read later."""

    def has_complete_document(self, source: str) -> bool:
        """Return whether a document is stored and all its chunks were read."""
        ...

    def unread_documents(self) -> list[UnreadDocument]:
        """Return the documents with chunks that are ``failed`` or ``off``."""
        ...

    def unread_chunks(self, source: str) -> list[Chunk]:
        """Return these chunks of one document in reading order."""
        ...


@runtime_checkable
class ContentWriter(Protocol):
    """Writes the content layer and the typed facts of a document.

    Separate from :class:`Writer`, so a writer without a content layer still
    satisfies that port.
    """

    def write_content(self, layer: ContentLayer) -> None:
        """Write the document, its sections, elements and pages, and link its chunks."""
        ...

    def write_facts(
        self,
        facts: GraphFacts,
        vectors: dict[str, list[float]],
        *,
        source: str,
        version: str,
        model: str,
    ) -> None:
        """Write typed things and relations with their metadata and sources."""
        ...

    def set_chunk_fields(self, ids: Sequence[str], fields: dict[str, Any]) -> None:
        """Set the same *fields* on several chunks."""
        ...

    def document_hash(self, source: str) -> str | None:
        """Return the stored hash of a document, or None if it is not known."""
        ...

    def remove_document(self, source: str) -> int:
        """Remove a document and everything that only this document supports."""
        ...
