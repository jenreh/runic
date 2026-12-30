"""What the corrections need from the unit of work of the graph store."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from runic.rag.core.stored import StoredCorrection, StoredRelation, StoredThing

__all__ = ["CorrectionWriter"]


@runtime_checkable
class CorrectionWriter(Protocol):
    """Statements for single things and relations."""

    def chunks_of(self, document: str) -> list[tuple[str, str, str, str]]:
        """Return id, text, source and time of reading for each chunk.

        *document* is the source, the title or the file name, also without its
        ending."""
        ...

    def thing(self, key: str) -> StoredThing | None:
        """Return the thing with this key."""
        ...

    def things_in(self, chunks: list[str]) -> list[StoredThing]:
        """Return the things that these chunks mention."""
        ...

    def relations(
        self, *, keys: Iterable[str] = (), chunks: Iterable[str] = ()
    ) -> list[StoredRelation]:
        """Return the relations of these things and those read in these chunks."""
        ...

    def documents_of(self, key: str) -> list[str]:
        """Return the sources of all documents that mention a thing."""
        ...

    def put_thing(
        self,
        key: str,
        labels: Sequence[str],
        fields: dict[str, Any],
        *,
        vector: list[float] | None = None,
        no_longer: Sequence[str] = (),
    ) -> None:
        """Create or update one thing. A field with ``None`` is removed.

        *no_longer* names the labels of the type that the thing had before."""
        ...

    def link_chunks(self, chunks: list[str], key: str, quote: str) -> None:
        """Link chunks with a thing that a person found in them."""
        ...

    def move_mentions(self, old: str, new: str) -> None:
        """Let all chunks about one thing lead to another."""
        ...

    def put_relation(
        self, start: str, relation: str, end: str, fields: dict[str, Any]
    ) -> None:
        """Create a relation or add *fields* to it; lists are joined."""
        ...

    def delete_thing(self, key: str) -> None:
        """Delete a thing with all its relations."""
        ...

    def delete_relation(self, start: str, relation: str, end: str) -> None:
        """Delete one relation."""
        ...

    def delete_relations_of(self, correction: str) -> list[str]:
        """Delete the relations that an entry wrote, and return their documents."""
        ...

    def retract(self, correction: str) -> None:
        """Remove an entry as a source, and what only this entry supported.

        A chunk that only a person linked with a fact does not support it."""
        ...

    def read_again(self, sources: list[str]) -> None:
        """Let the next ingestion replace these documents even if nothing changed."""
        ...

    def applied_corrections(self) -> dict[str, StoredCorrection]:
        """Return what each applied entry did, by its id."""
        ...

    def remember(self, applied: StoredCorrection) -> None:
        """Store what an entry did."""
        ...

    def forget(self, correction: str) -> None:
        """Remove what is stored about an entry."""
        ...
