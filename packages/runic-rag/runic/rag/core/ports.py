"""Protocols that several features depend on."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

    from runic.rag.core.domain import ChunkHit, EntityHit, RelationHit, ScoredKey

__all__ = [
    "Embedder",
    "GraphStore",
    "VectorSearcher",
    "Writer",
]


@runtime_checkable
class Embedder(Protocol):
    """Turns text into dense vectors."""

    @property
    def dimension(self) -> int:
        """The dimensionality of vectors produced by this embedder."""
        ...

    def embed(self, text: str) -> list[float]:
        """Embed a single string."""
        ...

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Embed many strings; result order matches *texts*."""
        ...


@runtime_checkable
class VectorSearcher(Protocol):
    """The narrow vector-search capability the resolver needs (ISP).

    A full :class:`GraphStore` satisfies this, but so does any object exposing
    just ``vector_search`` — keeping :meth:`EntityResolver.find_duplicate`
    decoupled from the rest of the store surface (and trivially fakeable).
    """

    def vector_search(
        self,
        *,
        label: str,
        prop: str,
        query_vec: list[float],
        k: int,
        type_filter: str | None = None,
    ) -> list[ScoredKey]:
        """KNN search returning scored canonical keys (normalised [0, 1])."""
        ...


@runtime_checkable
class Writer(Protocol):
    """A single graph unit-of-work yielded by :meth:`GraphStore.writer`.

    All methods stage changes against one underlying OGM session; the changes
    are committed when the surrounding context manager exits cleanly.
    """

    def add_chunk(self, chunk_node: Any) -> None:
        """Add (or merge) an OGM Chunk node to the graph."""
        ...

    def upsert_entity(
        self,
        key: str,
        name: str,
        type: str,  # noqa: A002 - mirrors domain vocabulary
        description: str,
        embedding: list[float] | None,
        *,
        source: str = "",
    ) -> None:
        """Insert or update an entity identified by its canonical *key*.

        *source* names the document that states the description.
        """
        ...

    def relate(
        self,
        src_key: str,
        rel_type: str,
        dst_key: str,
        description: str,
        confidence: float,
        *,
        source_chunk: str,
        source: str = "",
    ) -> None:
        """Create a typed relation edge between two entities.

        *source* names the document of the chunk.
        """
        ...

    def mention(self, chunk_id: str, entity_key: str) -> None:
        """Link a chunk to an entity it mentions."""
        ...


@runtime_checkable
class GraphStore(Protocol):
    """The backend-isolating graph port (concept §9.1).

    One adapter wraps a :class:`runic.ogm.Session` and hides backend dialect
    differences (FalkorDB vs Neo4j vector/fulltext procs, vector index dim).
    """

    def bootstrap_schema(self) -> None:
        """Create entity types and indexes (vector index uses the REAL dim)."""
        ...

    def writer(self) -> AbstractContextManager[Writer]:
        """Return a context manager yielding a :class:`Writer` (one UoW)."""
        ...

    def vector_search(
        self,
        *,
        label: str,
        prop: str,
        query_vec: list[float],
        k: int,
        type_filter: str | None = None,
    ) -> list[ScoredKey]:
        """KNN search; returns canonical keys with normalized similarity."""
        ...

    def fulltext_search(
        self, *, label: str, prop: str, query: str, k: int
    ) -> list[ScoredKey]:
        """Fulltext search; returns canonical keys with scores."""
        ...

    def get_entities(self, keys: list[str]) -> list[EntityHit]:
        """Hydrate entities for the given canonical keys."""
        ...

    def expand(
        self, keys: list[str], *, max_hops: int
    ) -> tuple[list[EntityHit], list[RelationHit]]:
        """Expand the neighbourhood up to *max_hops* around *keys*."""
        ...

    def chunks_for_entities(self, keys: list[str], *, limit: int) -> list[ChunkHit]:
        """Return chunks mentioning any of the given entity keys."""
        ...
