"""Protocol definitions (ports) for the runic.rag Graph-RAG SDK.

Every collaborator the services depend on is described here as a
:class:`typing.Protocol`, enabling constructor injection (DIP) and trivial
fakes in tests. No implementations live in this module.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from runic.rag.domain import (
    Answer,
    Chunk,
    ChunkHit,
    DocumentLayout,
    DocumentName,
    DocumentRelation,
    DocumentStatement,
    EntityHit,
    ExtractedEntity,
    Extraction,
    ItemGroup,
    ParsedDocument,
    QuestionPlan,
    RelationHit,
    RetrievalContext,
    ScoredKey,
    StoredDocument,
    Subject,
    UnreadDocument,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from pathlib import Path
    from typing import Any

    from runic.rag.content import ContentLayer
    from runic.rag.facts import GraphFacts
    from runic.rag.list_store import ListedThing

__all__ = [
    "BlockSplitter",
    "ChunkSearch",
    "ChunkStore",
    "Chunker",
    "ContentWriter",
    "DocumentReader",
    "DocumentStore",
    "DocumentWriter",
    "Embedder",
    "EntityResolver",
    "ExtractionStore",
    "Extractor",
    "FigureDescriber",
    "GraphStore",
    "QuestionReader",
    "Reranker",
    "Retriever",
    "SubjectExtractor",
    "Synthesizer",
    "ThingStore",
    "VectorSearcher",
    "Writer",
]


@runtime_checkable
class Chunker(Protocol):
    """Splits raw text into ordered :class:`~runic.rag.domain.Chunk` objects."""

    def split(self, text: str, *, source: str) -> list[Chunk]:
        """Return ordered chunks for *text* tagged with *source*."""
        ...


@runtime_checkable
class DocumentReader(Protocol):
    """Finds headings, paragraphs, tables and figures in a file.

    It only says what it found.  :mod:`runic.rag.layout` decides what becomes a
    section or a block, and that is the same for every reader.
    """

    @property
    def fingerprint(self) -> str:
        """Name the version and the options, because a change of them reads again."""
        ...

    def supports(self, source: str) -> bool:
        """Return whether this reader reads files with the suffix of *source*."""
        ...

    def read(self, path: str | Path) -> DocumentLayout:
        """Return the complete layout of the file at *path*.

        A service with jobs waits for the result in here.  Every failure is a
        :class:`~runic.rag.exceptions.ReadingError`, also if a page is missing.
        """
        ...


@runtime_checkable
class FigureDescriber(Protocol):
    """Says what a picture shows, so that a search finds it.

    ``model`` is stored as the author of the description.  ``fingerprint`` changes with
    everything that changes the answers, e.g. the model or the prompt, because it is a
    part of the cache key.

    The errors have the same meaning as those of an :class:`Extractor`.  After an
    :class:`~runic.rag.exceptions.ExtractionError` only this description is missing.
    """

    model: str

    @property
    def fingerprint(self) -> str:
        """Name the model and the prompt."""
        ...

    def describe(
        self, image: bytes, media_type: str, caption: str, headings: tuple[str, ...]
    ) -> str:
        """Return what *image* shows.  *headings* are those above it."""
        ...


@runtime_checkable
class Extractor(Protocol):
    """Extracts entities and relations from a single chunk.

    Three errors have a meaning, and every other one stops the ingestion:

    * :class:`~runic.rag.exceptions.ExtractionError`: this chunk cannot be read.  The
      other chunks go on, and the document is stored without its facts.
    * :class:`~runic.rag.exceptions.BudgetExceededError`: no more calls are possible,
      so the remaining chunks count as failed.
    * :class:`~runic.rag.exceptions.ConfigError`: a person must change a setting, so
      nothing is stored.
    """

    def extract(self, chunk: Chunk, *, entity_types: list[str]) -> Extraction:
        """Return the :class:`~runic.rag.domain.Extraction` for *chunk*."""
        ...


@runtime_checkable
class SubjectExtractor(Protocol):
    """An extractor that knows what the document of a chunk is about.

    It raises the same errors as an :class:`Extractor`.

    ``fingerprint`` changes with everything that changes its answers, e.g. the
    model, the prompt or the ontology.  It is a part of the cache key.
    """

    fingerprint: str

    def extract_about(self, chunk: Chunk, subject: Subject) -> Extraction:
        """Return the entities and relations of *chunk*."""
        ...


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
class EntityResolver(Protocol):
    """Decides the canonical identity for an extracted entity."""

    def canonical_key(self, entity: ExtractedEntity) -> str:
        """Return the deterministic canonical key for *entity*."""
        ...

    def find_duplicate(
        self, entity: ExtractedEntity, embedding: list[float], store: VectorSearcher
    ) -> str | None:
        """Return the canonical key of an existing duplicate, or None."""
        ...


@runtime_checkable
class Retriever(Protocol):
    """Builds a :class:`~runic.rag.domain.RetrievalContext` for a query."""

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
    """Produces a cited :class:`~runic.rag.domain.Answer` from context."""

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        """Return the synthesized answer for *query* given *context*."""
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
class BlockSplitter(Protocol):
    """A chunker that cuts the blocks of a parsed document.

    ``Chunk.blocks`` names the blocks of each chunk.  Without it, and for a plain
    :class:`Chunker`, which only sees the joined text, runic finds the place of the
    chunks afterwards.
    """

    def split_document(self, document: ParsedDocument) -> list[Chunk]:
        """Return the chunks of *document* in reading order."""
        ...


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
    """The reads of the content layer (see :mod:`runic.rag.chunks`).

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


@runtime_checkable
class ThingStore(Protocol):
    """The reads of whole groups of things (see :mod:`runic.rag.list_store`).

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
