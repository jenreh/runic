"""Frozen value objects for the runic.rag Graph-RAG SDK.

These are immutable pydantic v2 models passed between ports/services. They are
deliberately decoupled from the OGM node models in :mod:`runic.rag.models`
(e.g. the domain :class:`Chunk` is distinct from the OGM ``Chunk`` node).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "Answer",
    "Block",
    "Chunk",
    "ChunkHit",
    "Citation",
    "EntityHit",
    "ExtractedEntity",
    "ExtractedRelation",
    "Extraction",
    "ItemGroup",
    "LeftOut",
    "ListItem",
    "ParsedDocument",
    "QuestionPlan",
    "ReadFact",
    "RelationHit",
    "RetrievalContext",
    "ScoredKey",
    "Subject",
]


class _Frozen(BaseModel):
    """Base for all frozen RAG value objects."""

    model_config = ConfigDict(frozen=True)


# ── Ingestion-side value objects ───────────────────────────────────────────


class Block(_Frozen):
    """A part of a document as the reader found it, e.g. a section or a table.

    ``headings`` are the headings above it, from the chapter down.  ``page`` stays
    ``None`` for a document without pages.
    """

    text: str
    headings: tuple[str, ...] = ()
    page: int | None = None
    kind: str = "text"


class ParsedDocument(_Frozen):
    """A document that was read, before it is cut into chunks.

    ``title`` says what the document is about.  ``metadata`` holds values that
    are not in the text, e.g. the customer.
    """

    source: str
    title: str = ""
    blocks: list[Block] = Field(default_factory=list)
    language: str | None = None
    media_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class Subject(_Frozen):
    """What a document describes, e.g. one product.

    ``aliases`` are other names for it in the text, e.g. "the device".  ``many``
    is true for a document about many products, so that no fact is given to the
    document as a whole.
    """

    name: str
    aliases: tuple[str, ...] = ()
    many: bool = False


class Chunk(_Frozen):
    """A contiguous slice of source text produced by a chunker.

    The fields after ``source`` say where the chunk stands in its document.
    """

    id: str
    text: str
    seq: int
    source: str
    title: str = ""
    headings: tuple[str, ...] = ()
    page: int | None = None
    kind: str = "text"
    language: str | None = None


class ExtractedEntity(_Frozen):
    """An entity surfaced by the extractor from a chunk.

    ``quote`` is the place in the text and ``attributes`` holds values by the
    attribute names of the ontology.  ``method`` says who found it, e.g. "model"
    or "table".
    """

    name: str
    type: str
    description: str = ""
    quote: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict)
    method: str = "model"


class ExtractedRelation(_Frozen):
    """A directed relation between two extracted entities (by name).

    The types of both ends are only needed when the same name occurs with
    several types.
    """

    source: str
    target: str
    rel_type: str
    description: str = ""
    confidence: float = 1.0
    source_type: str = ""
    target_type: str = ""
    quote: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict)
    method: str = "model"


class LeftOut(_Frozen):
    """Something that was read but not written, and the reason."""

    reason: str
    item: str
    chunk_id: str = ""


class ReadFact(_Frozen):
    """A value or a relation that was written, with its place in the document."""

    statement: str
    document: str
    page: int | None = None
    quote: str = ""

    def __str__(self) -> str:
        page = f", page {self.page}" if self.page else ""
        return f"{self.statement} ({self.document}{page}): {self.quote}"


class Extraction(_Frozen):
    """The full set of entities and relations extracted from one chunk."""

    entities: list[ExtractedEntity] = Field(default_factory=list)
    relations: list[ExtractedRelation] = Field(default_factory=list)


# ── Retrieval-side value objects ───────────────────────────────────────────


class ScoredKey(_Frozen):
    """A canonical key paired with a normalized similarity score in [0, 1]."""

    key: str
    score: float


class EntityHit(_Frozen):
    """An entity returned by retrieval, with its relevance score."""

    canonical_key: str
    name: str
    type: str
    description: str
    score: float
    attributes: dict[str, str] = Field(default_factory=dict)


class ChunkHit(_Frozen):
    """A source chunk returned by retrieval, with its relevance score.

    ``title`` is what the document is about, ``section`` holds the headings above
    the passage, and ``page`` is ``None`` for a document without pages.
    """

    id: str
    text: str
    source: str
    score: float
    seq: int = 0
    title: str = ""
    section: str = ""
    page: int | None = None


class RelationHit(_Frozen):
    """A relation edge discovered while expanding the entity neighbourhood.

    ``documents`` lists the documents in which the relation was read.
    """

    source_key: str
    target_key: str
    rel_type: str
    description: str
    source_name: str = ""
    source_type: str = ""
    target_name: str = ""
    target_type: str = ""
    target_value: str = ""
    documents: list[str] = Field(default_factory=list)


class RetrievalContext(_Frozen):
    """The assembled evidence for a query: entities, chunks, and relations."""

    query: str
    entities: list[EntityHit] = Field(default_factory=list)
    chunks: list[ChunkHit] = Field(default_factory=list)
    relations: list[RelationHit] = Field(default_factory=list)


class QuestionPlan(_Frozen):
    """How a question is answered; a model chooses it from closed lists.

    ``relations`` are the only relations to follow, and an empty list allows all.
    The other fields are for lists and counts.  ``about`` holds the titles of the
    documents that the question is limited to, ``value`` an exact value that the
    things must have, and ``at_least`` the number of documents that must name a
    thing.
    """

    kind: Literal["fact", "list", "count"] = "fact"
    types: list[str] = Field(default_factory=list)
    relations: list[str] = Field(default_factory=list)
    about: list[str] = Field(default_factory=list)
    words: list[str] = Field(default_factory=list)
    value: str = ""
    at_least: int = 1
    wants_documents: bool = False


class ItemGroup(_Frozen):
    """Lines that name the same thing. An empty name leaves the lines out."""

    name: str
    lines: list[int]


# ── Answer-side value objects ──────────────────────────────────────────────


class Citation(_Frozen):
    """A reference to a source chunk supporting an answer."""

    chunk_id: str
    source: str
    text: str


class ListItem(_Frozen):
    """An entry of a complete list.

    ``documents`` holds the titles of the documents that name it, ``values`` its
    attributes in the graph with their units, and ``quote`` the words from which it
    was read.
    """

    name: str
    documents: list[str] = Field(default_factory=list)
    values: dict[str, str] = Field(default_factory=dict)
    quote: str = ""


class Answer(_Frozen):
    """A synthesized answer with its supporting citations and context.

    ``items`` is only set for a complete list or a count.  ``doubtful`` holds what was
    found for this list but probably does not belong there, e.g. a general term.
    """

    text: str
    citations: list[Citation] = Field(default_factory=list)
    context: RetrievalContext | None = None
    items: list[ListItem] | None = None
    doubtful: list[ListItem] = Field(default_factory=list)
