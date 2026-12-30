"""Frozen value objects for the runic.rag Graph-RAG SDK.

These are immutable pydantic v2 models passed between ports/services. They are
deliberately decoupled from the OGM node models in :mod:`runic.rag.models`
(e.g. the domain :class:`Chunk` is distinct from the OGM ``Chunk`` node).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "Answer",
    "Block",
    "Chunk",
    "ChunkHit",
    "Citation",
    "DocumentLayout",
    "DocumentRelation",
    "EntityHit",
    "ExtractedEntity",
    "ExtractedRelation",
    "Extraction",
    "ExtractionStatus",
    "FailedChunk",
    "ItemGroup",
    "LayoutItem",
    "LayoutRole",
    "LeftOut",
    "ListItem",
    "ParsedDocument",
    "QuestionPlan",
    "ReadFact",
    "RelationHit",
    "RetrievalContext",
    "ScoredKey",
    "StoredDocument",
    "Subject",
    "UnreadDocument",
]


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
    its header.  ``description`` is a text that a model wrote about a picture.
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


class DocumentLayout(_Layout):
    """What a :class:`~runic.rag.ports.DocumentReader` found, in reading order."""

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

    ``target`` is the source of the other document.  With the kind ``replaces`` this
    document is the new version of the other one.
    """

    kind: str
    target: str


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
    the source of the newest document that has replaced it by then.
    """

    source: str
    title: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    relations: list[DocumentRelation] = Field(default_factory=list)
    valid: bool = True
    replaced_by: str | None = None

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
    the chunk, and ``page`` is ``None`` for a document without pages.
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
    """The assembled evidence for a query: entities, chunks, and relations.

    ``documents`` holds the documents of the chunks and relations with their versions,
    and the documents that have replaced them.
    """

    query: str
    entities: list[EntityHit] = Field(default_factory=list)
    chunks: list[ChunkHit] = Field(default_factory=list)
    relations: list[RelationHit] = Field(default_factory=list)
    documents: list[StoredDocument] = Field(default_factory=list)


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
