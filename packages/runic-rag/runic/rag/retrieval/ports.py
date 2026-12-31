"""What the answering of questions needs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from runic.rag.core.domain import (
        Answer,
        ChunkHit,
        CommunityHit,
        ItemGroup,
        ListedThing,
        QuestionPlan,
        RelationHit,
        RetrievalContext,
        SmallGraph,
    )

__all__ = [
    "ChunkSearch",
    "ChunkStore",
    "PromptStore",
    "QuestionReader",
    "ReferenceStore",
    "Reranker",
    "Retriever",
    "Synthesizer",
    "ThingStore",
]


@runtime_checkable
class Retriever(Protocol):
    """Builds a :class:`~runic.rag.core.domain.RetrievalContext` for a query."""

    def retrieve(self, query: str, *, top_k: int) -> RetrievalContext:
        """Return the retrieval context for *query*."""
        ...


@runtime_checkable
class Reranker(Protocol):
    """Reorders / prunes retrieval contexts by relevance to a query."""

    def rerank(
        self, query: str, contexts: list[RetrievalContext], *, top_k: int
    ) -> RetrievalContext:
        """Return a single reranked, trimmed context."""
        ...


@runtime_checkable
class Synthesizer(Protocol):
    """Produces a cited :class:`~runic.rag.core.domain.Answer` from context."""

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        """Return the synthesized answer for *query* given *context*."""
        ...


@runtime_checkable
class ChunkSearch(Protocol):
    """Finds chunks for a question, optionally only those with given fields."""

    def retrieve(
        self,
        query: str,
        *,
        top_k: int,
        only: Mapping[str, Any] | None = None,
        without: Collection[str] = (),
    ) -> RetrievalContext:
        """Return the *top_k* chunks for *query* as a context without entities.

        No chunk comes from a document whose source is in *without*.
        """
        ...


@runtime_checkable
class ChunkStore(Protocol):
    """The reads of the content layer (see :mod:`runic.rag.graph.chunks`).

    Separate from :class:`GraphStore`, so a store without a content layer still
    satisfies that port.  *without* holds the sources of the documents that a question
    leaves out.
    """

    def chunks_by_words(
        self,
        words: Sequence[str],
        *,
        k: int,
        only: Mapping[str, Any] | None = None,
        without: Collection[str] = (),
    ) -> dict[str, str]:
        """Return the *k* chunks with the rarest *words*, as id → text."""
        ...

    def chunks_by_vector(
        self,
        query_vec: Sequence[float],
        *,
        k: int,
        only: Mapping[str, Any] | None = None,
        without: Collection[str] = (),
    ) -> list[str]:
        """Return the ids of the *k* closest chunks, best first."""
        ...

    def get_chunks(self, ids: Sequence[str]) -> list[ChunkHit]:
        """Read chunks by id, in the order of *ids*."""
        ...

    def document_titles(self) -> list[str]:
        """Return the titles of all documents."""
        ...

    def chunks_around(
        self,
        ids: Sequence[str],
        *,
        before: int = 0,
        after: int = 0,
        page: bool = False,
        section: bool = False,
        chapter: bool = False,
        document: bool = False,
    ) -> dict[str, list[str]]:
        """Return each chunk with its neighbours, in reading order.

        *chapter* and *document* are only passed if a question is widened that far.
        """
        ...

    def facts_of_chunks(
        self,
        ids: Sequence[str],
        *,
        limit: int,
        only_here: bool = False,
        relations: Sequence[str] = (),
        without: Collection[str] = (),
    ) -> list[RelationHit]:
        """Return relations of the things that the chunks mention."""
        ...


@runtime_checkable
class ReferenceStore(Protocol):
    """Follows the references in a text, for the setting ``context_references``."""

    def referenced_chunks(
        self, ids: Sequence[str], *, without: Collection[str] = ()
    ) -> dict[str, list[str]]:
        """Return the chunks that each of *ids* refers to, by the id of the chunk.

        For another document this is its first chunk, except if it is in *without*.
        """
        ...


@runtime_checkable
class ThingStore(Protocol):
    """The reads of whole groups of things (see :mod:`runic.rag.graph.lists`).

    What only the documents in *without* state is left out.
    """

    def documents_with(self, only: Mapping[str, Any]) -> list[str]:
        """Return the source of every document with a chunk that *only* allows."""
        ...

    def describes_one_thing_each(self) -> bool:
        """Whether every document is about one certain thing."""
        ...

    def document_texts(
        self,
        only: Mapping[str, Any] | None = None,
        *,
        without: Collection[str] = (),
    ) -> dict[str, str]:
        """Return the text of every document, from the chunks that *only* allows."""
        ...

    def get_chunks(self, ids: Sequence[str]) -> list[ChunkHit]:
        """Read chunks by id, in the order of *ids*."""
        ...

    def things_of_types(
        self,
        types: Sequence[str],
        *,
        fields: Sequence[str] = (),
        only: Mapping[str, Any] | None = None,
        without: Collection[str] = (),
    ) -> list[ListedThing]:
        """Return every thing with one of *types*."""
        ...

    def things_named_in(
        self,
        question: str,
        *,
        fields: Sequence[str] = (),
        without: Collection[str] = (),
    ) -> list[ListedThing]:
        """Return the things that *question* names."""
        ...

    def relations_along(
        self,
        keys: Sequence[str],
        relations: Sequence[str],
        *,
        max_hops: int,
        without: Collection[str] = (),
    ) -> list[RelationHit]:
        """Follow only *relations* from *keys*; an empty list allows all."""
        ...

    def links_to(
        self, keys: Sequence[str], *, without: Collection[str] = ()
    ) -> list[tuple[str, str, str]]:
        """Return (thing, relation, linked thing) for the things in *keys*."""
        ...

    def values_of_types(
        self, types: Sequence[str], *, without: Collection[str] = ()
    ) -> list[tuple[str, str, str]]:
        """Return (thing, name, value) for the linked things that have a value."""
        ...


@runtime_checkable
class PromptStore(Protocol):
    """The reads for the graphs of an answer (see :mod:`runic.rag.graph.prompt`)."""

    def structure_graph(self, ids: Sequence[str]) -> SmallGraph:
        """Return the structure around the chunks *ids*."""
        ...

    def thing_graph(
        self,
        keys: Sequence[str],
        relations: Sequence[RelationHit],
        communities: Sequence[CommunityHit],
        *,
        chunks: Sequence[str],
        sources: Collection[str],
        parents: Callable[[str], list[str]],
    ) -> SmallGraph:
        """Return the things of an answer with their types and supporting chunks."""
        ...


@runtime_checkable
class QuestionReader(Protocol):
    """The model behind question plans and lists. It only makes closed choices."""

    def plan(
        self, question: str, *, documents: Sequence[str], main_type: str = ""
    ) -> QuestionPlan:
        """Return the kind of *question* and what the graph has to look for.

        *main_type* is the type of the things that the documents describe, if each
        of them describes one.
        """
        ...

    def fitting(self, question: str, documents: Sequence[str]) -> list[int]:
        """Return the positions of the *documents* that fit *question*."""
        ...

    def choose(self, question: str, lines: Sequence[str]) -> list[int]:
        """Return the positions of the *lines* that fit *question*."""
        ...

    def group(self, question: str, lines: Sequence[str]) -> list[ItemGroup]:
        """Join lines about the same thing. An empty name leaves its lines out."""
        ...

    def missing(
        self, question: str, found: Sequence[str], chunks: Sequence[str]
    ) -> list[str]:
        """Return the things in *chunks* that belong to the list *found*."""
        ...

    def misfits(self, question: str, items: Sequence[str]) -> list[int]:
        """Return the positions of the *items* that do not belong to the list."""
        ...
