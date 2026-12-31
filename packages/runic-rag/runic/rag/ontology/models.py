"""OGM node and edge models for the runic.rag knowledge graph.

These map directly onto graph nodes/edges via :mod:`runic.ogm`. Embedding
fields are typed ``Vector | None`` (DE-RISKED FACT 1): on FalkorDB this drives
``vecf32()`` so the KNN index works; other backends store a raw list.

The labels here (``Entity``, ``Chunk``) and edge types (``RELATES_TO``,
``MENTIONS``) form the canonical RAG schema that :mod:`runic.rag.ontology.ontology`
extends with dynamic subtypes.

``ContentDocument``, ``ContentSection``, ``ContentElement`` and ``ContentPage`` are
the content layer.  It is the same for every ontology: each entity leads through
``MENTIONS`` to the chunks about it, and each chunk leads to its neighbours, page,
section and elements.
"""

from __future__ import annotations

from runic.ogm import Edge, Field, Node, Relation, Vector

__all__ = [
    "Chunk",
    "Concept",
    "ContentDocument",
    "ContentElement",
    "ContentPage",
    "ContentSection",
    "CrossReference",
    "Entity",
    "EntityCommunity",
    "Event",
    "FactEdge",
    "Location",
    "Mention",
    "Organization",
    "Person",
    "Product",
    "RelatedDocument",
    "RelationEdge",
]


class RelationEdge(Edge, type="RELATES_TO"):
    """Property model for a typed relation between two entities.

    ``sources`` holds the ids of all chunks in which the relation was read;
    ``source_chunk`` is the last of them. ``documents`` holds the sources of these
    chunks, and ``value_sources`` which document states which description.
    """

    rel_type: str = Field(index=True)
    description: str = Field(default="")
    confidence: float = Field(default=1.0)
    source_chunk: str = Field(default="")
    sources: list[str] | None = None
    documents: list[str] | None = None
    value_sources: list[str] | None = None


class FactEdge(Edge, type="FACT"):
    """Base class of the relations of an ontology file, each with its own type.

    ``sources`` holds the ids of the chunks in which the relation was read, with
    the text of each in ``quotes``. ``documents`` holds the sources of these
    chunks. A generated package has one subclass for each relation of its file.
    """

    rel_type: str | None = None
    description: str | None = None
    confidence: float | None = None
    sources: list[str] | None = None
    quotes: list[str] | None = None
    documents: list[str] | None = None
    method: str | None = None
    model: str | None = None
    review: str | None = None
    corrections: list[str] | None = None
    value_sources: list[str] | None = None
    ontology_version: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class RelatedDocument(Edge, type="RELATED_DOCUMENT"):
    """What a document is for another one, e.g. ``replaces`` for its new version.

    ``method`` says who has found it (stated, title, text or model) and ``review`` whether it
    counts (confirmed) or is only suggested (open).  ``quotes`` holds the places in the
    text and ``sources`` the ids of their chunks.
    """

    kind: str = Field(default="")
    method: str | None = None
    review: str | None = None
    quotes: list[str] | None = None
    sources: list[str] | None = None


class CrossReference(Edge, type="CROSS_REFERENCES"):
    """Leads from a chunk to a part of the same document that its text names.

    ``quote`` is the sentence, e.g. "For the pressures see section 4.2."
    """

    quote: str | None = None


class Mention(Edge, type="MENTIONS"):
    """Leads from a chunk to an entity, and back from the entity to its text."""

    quote: str | None = None
    method: str | None = None


class Entity(Node, labels=["Entity"], primary_label="Entity"):
    """A canonical knowledge-graph entity.

    ``canonical_key`` is the primary key; ``name`` and ``description`` are
    fulltext-indexed; ``embedding`` backs the vector index.
    """

    canonical_key: str = Field(primary_key=True, index=True)
    name: str = Field(index_type="FULLTEXT")
    type: str = Field(index=True)
    description: str = Field(default="", index_type="FULLTEXT")
    embedding: Vector | None = Field(default=None, index_type="VECTOR")

    # Metadata.  ``method`` says who found the entity (model, table or person) and
    # ``review`` whether a person has checked it (open or confirmed).
    # ``corrections`` holds the ids of the entries in the file of corrections, and
    # ``value_sources`` which document or correction states which value.
    aliases: list[str] | None = None
    method: str | None = None
    model: str | None = None
    review: str | None = None
    corrections: list[str] | None = None
    value_sources: list[str] | None = None
    ontology_version: str | None = None
    created_at: str | None = None
    updated_at: str | None = None

    chunks: list[Chunk] = Relation(
        relationship="MENTIONS",
        direction="INCOMING",
        target="Chunk",
        edge_model=Mention,
    )
    related: list[Entity] = Relation(
        relationship="RELATES_TO",
        direction="OUTGOING",
        target="Entity",
        edge_model=RelationEdge,
    )


class Chunk(Node, labels=["Chunk"], primary_label="Chunk"):
    """A persisted part of a document and the entities it mentions.

    ``title`` is what the document is about, because a chunk alone often says
    only "the device".  ``section_path`` holds the headings above the chunk and
    ``page`` is empty for a document without pages.  ``extraction_status`` says whether
    its entities are in the graph: ``done``, ``failed`` or ``off``.  ``own_text`` is what
    the document itself says, if ``text`` also has the description of a picture by a
    model.  The metadata from ``product`` on is that of the document.
    """

    id: str = Field(primary_key=True, index=True)
    text: str = Field(index_type="FULLTEXT")
    source: str = Field(index=True)
    seq: int = Field(default=0)
    embedding: Vector | None = Field(default=None, index_type="VECTOR")
    title: str = Field(default="")
    section_path: str = Field(default="", index_type="FULLTEXT")
    page: int | None = Field(default=None, index=True)
    kind: str = Field(default="text", index=True)
    language: str | None = None
    embedding_model: str | None = None
    extraction_status: str | None = None
    own_text: str | None = None
    product: str | None = Field(default=None, index=True)
    version: str | None = Field(default=None, index=True)
    valid_from: str | None = Field(default=None, index=True)
    valid_to: str | None = Field(default=None, index=True)

    mentions: list[Entity] = Relation(
        relationship="MENTIONS",
        direction="OUTGOING",
        target="Entity",
        edge_model=Mention,
    )
    following: Chunk | None = Relation(
        relationship="NEXT_CHUNK", direction="OUTGOING", target="Chunk"
    )
    previous: Chunk | None = Relation(
        relationship="NEXT_CHUNK", direction="INCOMING", target="Chunk"
    )
    referenced_sections: list[ContentSection] = Relation(
        relationship="CROSS_REFERENCES",
        direction="OUTGOING",
        target="ContentSection",
        edge_model=CrossReference,
    )
    referenced_elements: list[ContentElement] = Relation(
        relationship="CROSS_REFERENCES",
        direction="OUTGOING",
        target="ContentElement",
        edge_model=CrossReference,
    )


class ContentDocument(
    Node, labels=["ContentDocument"], primary_label="ContentDocument"
):
    """One ingested document.

    ``text_hash`` covers the text and the version of the ontology, so a changed
    document can be told from an unchanged one.  ``many_things`` is true if the
    document does not describe one certain thing, e.g. a table of all products.
    ``extraction_subject`` is what the model was told about it, as JSON.

    ``valid_from`` and ``valid_to`` are the first and the last day on which the document
    is valid, as ``YYYY-MM-DD``.  ``document_relations`` holds what the document is for
    others as JSON, also for those that are not in the graph yet.  ``document_names``
    holds how its text names other documents, as JSON too.
    """

    id: str = Field(primary_key=True, index=True)
    title: str
    source: str = Field(index=True)
    language: str | None = None
    media_type: str | None = None
    text_hash: str = Field(default="")
    many_things: bool = Field(default=False)
    ontology_version: str | None = None
    extraction_subject: str | None = None
    created_at: str | None = None
    product: str | None = Field(default=None, index=True)
    version: str | None = Field(default=None, index=True)
    valid_from: str | None = Field(default=None, index=True)
    valid_to: str | None = Field(default=None, index=True)
    document_relations: list[str] | None = None
    document_names: list[str] | None = None

    sections: list[ContentSection] = Relation(
        relationship="HAS_SECTION", direction="OUTGOING", target="ContentSection"
    )
    elements: list[ContentElement] = Relation(
        relationship="HAS_ELEMENT", direction="OUTGOING", target="ContentElement"
    )
    pages: list[ContentPage] = Relation(
        relationship="HAS_PAGE", direction="OUTGOING", target="ContentPage"
    )
    chunks: list[Chunk] = Relation(
        relationship="HAS_CHUNK", direction="OUTGOING", target="Chunk"
    )
    related_documents: list[ContentDocument] = Relation(
        relationship="RELATED_DOCUMENT",
        direction="OUTGOING",
        target="ContentDocument",
        edge_model=RelatedDocument,
    )


class ContentSection(Node, labels=["ContentSection"], primary_label="ContentSection"):
    """A section of a document; ``path`` holds all headings from the chapter down.

    ``number`` is the one in its heading, e.g. "4.2".  ``chapter_id`` is the id of the
    chapter that the section belongs to, which can be the section itself.
    ``following`` and ``previous`` stand under the same heading.
    """

    id: str = Field(primary_key=True, index=True)
    title: str
    path: str
    level: int
    seq: int
    number: str | None = None
    chapter_id: str | None = Field(default=None, index=True)
    source: str = Field(index=True)

    sections: list[ContentSection] = Relation(
        relationship="HAS_SECTION", direction="OUTGOING", target="ContentSection"
    )
    elements: list[ContentElement] = Relation(
        relationship="HAS_ELEMENT", direction="OUTGOING", target="ContentElement"
    )
    chunks: list[Chunk] = Relation(
        relationship="HAS_CHUNK", direction="OUTGOING", target="Chunk"
    )
    following: ContentSection | None = Relation(
        relationship="NEXT_SECTION", direction="OUTGOING", target="ContentSection"
    )
    previous: ContentSection | None = Relation(
        relationship="NEXT_SECTION", direction="INCOMING", target="ContentSection"
    )


class ContentElement(Node, labels=["ContentElement"], primary_label="ContentElement"):
    """What the author wrote: a paragraph, a list, a table or a figure.

    ``kind`` is ``text``, ``table`` or ``figure``, and ``number`` is the one in the
    caption of a table or a figure.  ``bbox`` holds the left, top, right
    and bottom edge as shares of the page.  Short paragraphs share a chunk, and a long
    table has several.  A figure without a text has none.  ``description`` is what a model
    saw in a figure, and ``described_by`` names the model.
    """

    id: str = Field(primary_key=True, index=True)
    kind: str
    text: str = Field(default="")
    caption: str = Field(default="")
    number: str | None = None
    page: int | None = None
    bbox: list[float] | None = None
    description: str = Field(default="")
    described_by: str | None = None
    seq: int
    source: str = Field(index=True)

    chunks: list[Chunk] = Relation(
        relationship="HAS_CHUNK", direction="OUTGOING", target="Chunk"
    )
    following: ContentElement | None = Relation(
        relationship="NEXT_ELEMENT", direction="OUTGOING", target="ContentElement"
    )
    previous: ContentElement | None = Relation(
        relationship="NEXT_ELEMENT", direction="INCOMING", target="ContentElement"
    )


class ContentPage(Node, labels=["ContentPage"], primary_label="ContentPage"):
    """A page.  Documents without pages have none of these."""

    id: str = Field(primary_key=True, index=True)
    number: int
    source: str = Field(index=True)

    chunks: list[Chunk] = Relation(
        relationship="HAS_CHUNK", direction="OUTGOING", target="Chunk"
    )


class EntityCommunity(
    Node, labels=["EntityCommunity"], primary_label="EntityCommunity"
):
    """A group of things with many relations, and what a model says about it.

    ``community_id`` is the same for the same things.  A question only reads those
    that are ``ready``, and ``stale`` says that the graph has changed since the
    build.  ``chunk_ids`` support the summary, and ``sources`` are the documents
    that it uses.
    """

    id: str = Field(primary_key=True, index=True)
    community_id: str
    level: int
    title: str
    summary: str
    embedding: Vector | None = None
    chunk_ids: list[str] | None = None
    sources: list[str] | None = None
    build: str | None = None
    ready: bool = False
    stale: bool = False

    members: list[Entity] = Relation(
        relationship="HAS_COMMUNITY_MEMBER", direction="OUTGOING", target="Entity"
    )
    subcommunities: list[EntityCommunity] = Relation(
        relationship="HAS_SUBCOMMUNITY",
        direction="OUTGOING",
        target="EntityCommunity",
    )


class Person(Entity, labels=["Entity", "Person"], primary_label="Entity"):
    """A person entity subtype."""


class Organization(Entity, labels=["Entity", "Organization"], primary_label="Entity"):
    """An organization entity subtype."""


class Location(Entity, labels=["Entity", "Location"], primary_label="Entity"):
    """A location entity subtype."""


class Concept(Entity, labels=["Entity", "Concept"], primary_label="Entity"):
    """A concept entity subtype."""


class Product(Entity, labels=["Entity", "Product"], primary_label="Entity"):
    """A product entity subtype."""


class Event(Entity, labels=["Entity", "Event"], primary_label="Entity"):
    """An event entity subtype."""
