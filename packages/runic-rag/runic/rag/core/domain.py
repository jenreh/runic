"""Frozen value objects for the runic.rag Graph-RAG SDK.

These are immutable pydantic v2 models passed between ports/services. They are
deliberately decoupled from the OGM node models in :mod:`runic.rag.ontology.models`
(e.g. the domain :class:`Chunk` is distinct from the OGM ``Chunk`` node).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "ITEM_LENGTH",
    "Answer",
    "Block",
    "Chunk",
    "ChunkHit",
    "Citation",
    "CommunityHit",
    "DocumentLayout",
    "DocumentName",
    "DocumentRelation",
    "EmbeddingContext",
    "EntityHit",
    "ExtractedEntity",
    "ExtractedRelation",
    "Extraction",
    "ExtractionStatus",
    "FailedChunk",
    "GraphEdge",
    "GraphNode",
    "ItemGroup",
    "LayoutItem",
    "LayoutRole",
    "LeftOut",
    "ListItem",
    "ListedThing",
    "ParsedDocument",
    "PromptGraphs",
    "QuestionPlan",
    "ReadFact",
    "RelationHit",
    "RetrievalContext",
    "ScoredKey",
    "SmallGraph",
    "StoredDocument",
    "Subject",
    "ThingPlace",
    "UnreadDocument",
    "Widen",
]


ITEM_LENGTH = 120
"""How much of a text a report shows for something that was left out."""

type EmbeddingContext = Literal["title_and_section", "section", "none"]
"""What is embedded together with the text of a chunk."""


class _Frozen(BaseModel):
    """Base for all frozen RAG value objects."""

    model_config = ConfigDict(frozen=True)


# ── What a reader finds in a file ──────────────────────────────────────────

type LayoutRole = Literal[
    "title",
    "heading",
    "paragraph",
    "list",
    "table",
    "figure",
    "caption",
    "page_header",
    "page_footer",
]
type _Share = Annotated[float, Field(ge=0, le=1)]
# The left, top, right and bottom edge as shares of the page.
type Box = tuple[_Share, _Share, _Share, _Share]


class _Layout(_Frozen):
    """Base for the layout types, which can hold pictures and are cached as JSON."""

    model_config = ConfigDict(ser_json_bytes="base64", val_json_bytes="base64")


class LayoutItem(_Layout):
    """One thing on a page, as a reader found it, e.g. a paragraph or a table.

    A field stays empty if the source does not provide it, because a reader never
    guesses.  ``level`` is the level of a heading below the title, from 1 down.
    ``bbox`` holds the left, top, right and bottom edge as shares of the page,
    counted from its top left corner.  An item of a list includes its sign or
    number in ``text``.  The first ``header_rows`` of the ``rows`` of a table are
    its header.  ``description`` is a text that a model wrote about a picture, and
    ``described_by`` names the model.
    """

    role: LayoutRole
    text: str = ""
    level: int | None = Field(default=None, ge=1)
    page: int | None = None
    bbox: Box | None = None
    caption: str = ""
    rows: tuple[tuple[str, ...], ...] = ()
    header_rows: int = Field(default=0, ge=0)
    image: bytes | None = None
    image_type: str | None = None
    description: str = ""
    described_by: str | None = None


class DocumentLayout(_Layout):
    """What a :class:`~runic.rag.documents.ports.DocumentReader` found, in reading order."""

    items: list[LayoutItem] = Field(default_factory=list)
    language: str | None = None
    media_type: str | None = None


# ── Ingestion-side value objects ───────────────────────────────────────────


class Block(_Frozen):
    """A part of a document as the author wrote it, e.g. a paragraph or a table.

    ``kind`` is ``text``, ``heading``, ``table`` or ``figure``.  ``headings`` are the
    headings above it, from the chapter down.  A ``heading`` block begins a new
    section and is the last of its own ``headings``.  ``page`` stays ``None`` for a
    document without pages, and ``bbox`` is the place on the page.

    The first ``header_lines`` of a table are repeated in each of its chunks.
    ``description`` is what a model saw in a picture, and ``described_by`` names the
    model.  The picture itself is never written anywhere.
    """

    text: str
    headings: tuple[str, ...] = ()
    page: int | None = None
    kind: str = "text"
    caption: str = ""
    header_lines: int = Field(default=1, ge=0)
    bbox: Box | None = None
    description: str = ""
    described_by: str | None = None
    image: bytes | None = Field(default=None, exclude=True, repr=False)
    image_type: str | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.kind == "heading" and not self.headings:
            raise ValueError("a heading is the last of its own headings")
        return self

    @property
    def full_text(self) -> str:
        """The text with the caption above it."""
        return "\n".join(filter(None, [self.caption, self.text]))


class DocumentRelation(_Frozen):
    """What a document is for another one.

    ``target`` is the source of the other document.  runic knows these kinds:

    * ``replaces``: this document is the new version of the other one.
    * ``annex_of``: this document belongs to the other one, e.g. to a contract.
    * ``amends``: this document changes a part of the other one, and both stay valid.
    * ``drops``: this document no longer uses an annex of its own or of the one that it
      replaces.  If it amends a contract, the contract does not use the annex either.
    * ``references``: this document only mentions the other one.

    An application can use other kinds.  They do not change which documents are valid.

    ``method`` says who has found the relation: the application (``stated``), the title of
    the document (``title``), a rule that finds the names of documents in a text
    (``text``) or the model that has read a text (``model``).  An ``open``
    relation is only a suggestion of the model, and it has no effect until it is
    confirmed.  A ``rejected`` one has no effect either, and it is not suggested again.

    ``quotes`` holds the places in the text that say it, and ``sources`` the ids of their
    chunks.

    An application that passes a relation states it, so ``method`` becomes ``stated``.
    """

    kind: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    target: str
    method: Literal["stated", "title", "text", "model"] = "stated"
    review: Literal["confirmed", "open", "rejected"] = "confirmed"
    quotes: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class DocumentStatement(_Frozen):
    """What a model has read about two documents, which are only known by their names.

    ``said_by`` is the source of the document with the statement.  Each place in its text
    has a quote and the id of its chunk.
    """

    kind: str
    source_names: list[str]
    target_names: list[str]
    said_by: str
    quotes: list[str]
    chunks: list[str]


class DocumentName(_Frozen):
    """How the text of a document names another one.

    ``kind`` says how it was found.  A ``name`` stands after a word such as "see", e.g.
    "see Annex A".  A ``title`` is that of a document in the graph.  A ``standard`` such
    as "ISO 9001" is mostly not in the graph, so nobody waits for it.

    ``places`` holds a quote for each chunk with the name.
    """

    name: str
    kind: Literal["name", "title", "standard"]
    places: dict[str, str]


class Annex(_Frozen):
    """An annex of a document, and the older version that it was taken over from."""

    source: str
    taken_over_from: str | None = None


class ParsedDocument(_Frozen):
    """A document that was read, before it is cut into chunks.

    ``title`` says what the document is about.  ``metadata`` holds values that
    are not in the text, e.g. the customer, and ``relations`` what the application
    knows about other documents.
    """

    source: str
    title: str = ""
    blocks: list[Block] = Field(default_factory=list)
    language: str | None = None
    media_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    relations: list[DocumentRelation] = Field(default_factory=list)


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
    ``blocks`` holds the positions of its blocks in ``ParsedDocument.blocks``.

    ``own_text`` is what the document itself says, if ``text`` also has words of a model,
    e.g. the description of a picture.  Without such words it is ``None``.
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
    blocks: tuple[int, ...] = ()
    own_text: str | None = None

    @property
    def document_text(self) -> str:
        """The text without the words of a model, which prove nothing."""
        return self.text if self.own_text is None else self.own_text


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


class FailedChunk(_Frozen):
    """A chunk that the model could not read, and the reason."""

    chunk_id: str
    source: str
    reason: str


# How far a hit is widened.  Each step has all of the one before.
type Widen = Literal["none", "section", "chapter", "document"]
type ExtractionStatus = Literal["done", "failed", "off"]
"""Whether the entities of a chunk are in the graph.

``failed`` means that the model could not read it, and ``off`` that the extraction was
turned off.
"""


class UnreadDocument(_Frozen):
    """A document in the graph with chunks whose entities are missing.

    ``started`` is true if the entities of some of its chunks are there.
    """

    id: str
    source: str
    subject: Subject
    ontology_version: str = ""
    started: bool = False


class StoredDocument(_Frozen):
    """A document in the graph.

    ``valid`` says whether it is valid on the day in question, and ``replaced_by`` is
    the source of the newest document that has replaced it by then.  ``outdated_with``
    holds the sources of its contracts if it is only outdated because none of them is
    valid, and ``dropped_by`` holds them if all of them have dropped it.  ``links`` says
    in words what the document is for others on this day.

    ``relations`` are the confirmed ones, ``suggestions`` those that a person has to
    confirm, and ``rejected`` those that a person has taken back.  ``annexes`` and
    ``missing`` are only filled in the list of all documents.  ``missing`` holds the
    documents that this one names and that are not in the graph.
    """

    source: str
    title: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    relations: list[DocumentRelation] = Field(default_factory=list)
    suggestions: list[DocumentRelation] = Field(default_factory=list)
    rejected: list[DocumentRelation] = Field(default_factory=list)
    annexes: list[Annex] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    valid: bool = True
    replaced_by: str | None = None
    outdated_with: list[str] = Field(default_factory=list)
    dropped_by: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)

    @property
    def name(self) -> str:
        """The title with the version, because two versions often have one title."""
        version = self.metadata.get("version")
        if isinstance(version, float) and version.is_integer():
            version = int(version)
        title = self.title or self.source
        return title if version is None else f"{title}, version {version}"

    @property
    def note(self) -> str:
        """Why the document is not valid, or an empty text."""
        if self.valid:
            return ""
        if self.replaced_by:
            return f"replaced by {self.replaced_by}"
        if self.outdated_with:
            are = "is" if len(self.outdated_with) == 1 else "are"
            contracts = " and ".join(self.outdated_with)
            return f"belongs to {contracts}, which {are} not valid"
        if self.dropped_by:
            return f"no longer used by {' and '.join(self.dropped_by)}"
        dates = {"from": "valid_from", "until": "valid_to"}
        limits = [
            f"{w} {self.metadata[n]}" for w, n in dates.items() if n in self.metadata
        ]
        return " ".join(["only valid", *limits])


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
    """The full set of entities and relations extracted from one chunk.

    ``requests`` is how often the model has answered for it.  An extractor that does
    not count its requests leaves it at 0.
    """

    entities: list[ExtractedEntity] = Field(default_factory=list)
    relations: list[ExtractedRelation] = Field(default_factory=list)
    requests: int = Field(default=0, exclude=True)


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
    the chunk, and ``page`` is ``None`` for a document without pages.  ``own_text`` is what
    the document itself says, if ``text`` also has words of a model, e.g. the description
    of a picture.
    """

    id: str
    text: str
    source: str
    score: float
    seq: int = 0
    title: str = ""
    section: str = ""
    page: int | None = None
    own_text: str | None = None

    @property
    def document_text(self) -> str:
        """The text without the words of a model. Only this text proves something."""
        return self.text if self.own_text is None else self.own_text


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


class CommunityHit(_Frozen):
    """A community whose summary fits a question.

    A model wrote ``title`` and ``summary``, so they prove nothing.  ``sources`` holds
    the documents that the summary uses, and ``outdated`` says that the graph has
    changed since the communities were built.
    """

    id: str
    level: int
    title: str
    summary: str
    sources: list[str] = Field(default_factory=list)
    outdated: bool = False


class RetrievalContext(_Frozen):
    """The assembled evidence for a query: entities, chunks, and relations.

    ``documents`` holds the documents of the chunks and relations with their versions,
    and the documents that have replaced them.
    """

    query: str
    entities: list[EntityHit] = Field(default_factory=list)
    chunks: list[ChunkHit] = Field(default_factory=list)
    relations: list[RelationHit] = Field(default_factory=list)
    documents: list[StoredDocument] = Field(default_factory=list)
    communities: list[CommunityHit] = Field(default_factory=list)


# ── The graphs behind an answer ────────────────────────────────────────────


class GraphNode(_Frozen):
    """A node of a small graph.  ``kind`` is its label, e.g. ``Chunk``."""

    id: str
    kind: str
    name: str = ""
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(_Frozen):
    """An edge of a small graph between the ids of two of its nodes."""

    source: str
    target: str
    type: str
    properties: dict[str, Any] = Field(default_factory=dict)


class SmallGraph(_Frozen):
    """Nodes and edges, ready to draw."""

    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


class PromptGraphs(_Frozen):
    """What stands behind an answer.

    ``structure`` goes from the chunks up to their documents.  ``ontology`` has the
    things and relations with their types and supporting chunks.  ``missing`` holds
    the ids of the chunks that are not in the graph any more.
    """

    structure: SmallGraph = Field(default_factory=SmallGraph)
    ontology: SmallGraph = Field(default_factory=SmallGraph)
    missing: list[str] = Field(default_factory=list)


class QuestionPlan(_Frozen):
    """How a question is answered; a model chooses it from closed lists.

    ``relations`` are the only relations to follow, and an empty list allows all.
    The other fields are for lists and counts.  ``about`` holds the names of the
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
    """A reference to a source chunk supporting an answer.

    ``document`` is the title of its document with the version.
    """

    chunk_id: str
    source: str
    text: str
    document: str = ""


class ListItem(_Frozen):
    """An entry of a complete list.

    ``documents`` holds the names of the documents that name it: the title with the
    version, or with the source if two of them have the same name.  ``values`` are its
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


# ── Whole groups of things ─────────────────────────────────────────────────


@dataclass(frozen=True)
class ThingPlace:
    """A chunk that names a thing."""

    chunk: str
    source: str
    seq: int
    quote: str


@dataclass(frozen=True)
class ListedThing:
    """A thing with its values and all places that name it, in reading order."""

    key: str
    name: str
    type: str
    values: dict[str, Any]
    places: list[ThingPlace] = field(default_factory=list)
