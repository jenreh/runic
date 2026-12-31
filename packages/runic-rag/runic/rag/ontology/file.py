"""The ontology file: types, relations, attributes and metadata of one project.

A YAML file describes what a graph holds.  From this one file runic builds the
text that a model reads, the output format that a model must follow, the OGM
classes, and the rules by which an extraction is checked before it is written.

All names are checked strictly, because labels, relation types and property
names cannot be passed as query parameters.
"""

from __future__ import annotations

import hashlib
import re
from itertools import pairwise
from keyword import iskeyword
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from runic.rag.core.exceptions import OntologyError

OTHER_TYPE = "Other"
"""The answer of the model for a thing that no type fits."""

__all__ = [
    "OTHER_TYPE",
    "Attribute",
    "ContentRules",
    "EntityType",
    "MetadataField",
    "OntologyFile",
    "Question",
    "RelationType",
    "attribute_names",
    "load_ontology",
]

_TYPE_NAME = re.compile(r"[A-Z][A-Za-z0-9]{1,47}")
_RELATION_NAME = re.compile(r"[A-Z][A-Z0-9_]{1,47}")
_FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,47}")

# Fields that runic sets itself on things, chunks, documents and relations.
_RUNIC_FIELDS = frozenset(
    [
        "aliases",
        "alias_text",
        "canonical_key",
        "chunks",
        "confidence",
        "corrections",
        "created_at",
        "described_by",
        "description",
        "document_names",
        "document_relations",
        "documents",
        "elements",
        "embedding",
        "embedding_model",
        "extraction_status",
        "extraction_subject",
        "id",
        "kind",
        "labels",
        "language",
        "many_things",
        "media_type",
        "mentions",
        "method",
        "model",
        "name",
        "ontology_version",
        "own_text",
        "page",
        "pages",
        "passages",
        "previous",
        "following",
        "quotes",
        "referenced_elements",
        "referenced_sections",
        "rel_type",
        "related",
        "related_documents",
        "review",
        "section_path",
        "sections",
        "seq",
        "source",
        "source_chunk",
        "source_chunk_ids",
        "sources",
        "text",
        "text_hash",
        "title",
        "type",
        "updated_at",
        "value_sources",
    ]
)
_RUNIC_TYPES = frozenset(
    [
        "Entity",
        "Chunk",
        "ContentDocument",
        "ContentSection",
        "ContentElement",
        "ContentPage",
        "EntityCommunity",
    ]
)
_RUNIC_RELATIONS = frozenset(
    [
        "HAS_SECTION",
        "HAS_ELEMENT",
        "HAS_PAGE",
        "HAS_CHUNK",
        "NEXT_SECTION",
        "NEXT_ELEMENT",
        "NEXT_CHUNK",
        "CROSS_REFERENCES",
        "RELATED_DOCUMENT",
        "MENTIONS",
        "RELATES_TO",
        "HAS_SUBCOMMUNITY",
        "HAS_COMMUNITY_MEMBER",
    ]
)
# The languages that RediSearch, the word index of FalkorDB, has word endings for.
_WORD_LANGUAGES = {
    "ar": "arabic",
    "da": "danish",
    "de": "german",
    "en": "english",
    "es": "spanish",
    "fi": "finnish",
    "fr": "french",
    "hu": "hungarian",
    "it": "italian",
    "nl": "dutch",
    "no": "norwegian",
    "pt": "portuguese",
    "ro": "romanian",
    "ru": "russian",
    "sv": "swedish",
    "tr": "turkish",
}
# runic compares these with a day, to leave out documents that are not valid.
_VALIDITY = frozenset(["valid_from", "valid_to"])
_REJECTED = "rejected"
_VALUE = "value"

type Status = Literal["proposed", "agreed", "rejected"]
type AttributeType = Literal["text", "number", "date", "yes_no"]
type _Place = Literal["document", "chunk", "thing", "relation"]


def _current_word(place: object) -> object:
    """Return ``chunk`` for ``passage``, its name in older files."""
    return "chunk" if place == "passage" else place


class _Strict(BaseModel):
    """Refuses unknown keys, so a typing mistake in the file is an error."""

    model_config = ConfigDict(extra="forbid")


class Attribute(_Strict):
    """A value that belongs to a thing or a relation, e.g. a pressure in bar."""

    name: str
    type: AttributeType
    unit: str | None = None


class MetadataField(Attribute):
    """A field of the project that no document states, e.g. the customer.

    A document field that also applies to chunks is copied to them, so that a
    search can filter by it.
    """

    applies_to: list[Annotated[_Place, BeforeValidator(_current_word)]] = Field(
        min_length=1
    )


class ContentRules(_Strict):
    """How chunks are cut and how much text is shown around a hit.

    ``language`` is the language of the word index.
    """

    chunk_size: int = Field(default=1200, ge=200)
    before: int = Field(default=1, ge=0, le=5)
    after: int = Field(default=1, ge=0, le=5)
    language: str | None = None


class EntityType(_Strict):
    """A type of thing.

    ``within`` names the type inside which a name is unique, e.g. the output Q1 of
    one device.  ``pattern`` is a regular expression for names that code can find
    without a model, e.g. the numbers of standards.
    """

    id: str
    name: str
    label: dict[str, str]
    definition: str
    not_: str | None = Field(default=None, alias="not")
    examples: list[str] = Field(default_factory=list)
    parent: str | None = None
    abstract: bool = False
    key: str | None = None
    within: str | None = None
    pattern: str | None = None
    attributes: list[Attribute] = Field(default_factory=list)
    status: Status


class RelationType(_Strict):
    """A type of relation and the pairs of types that it may connect.

    ``document_relation`` says that the relation is also one between the documents with
    the names of its two ends, e.g. ``annex_of`` if its source is an annex of its target.
    """

    id: str
    name: str
    label: dict[str, str]
    pairs: list[tuple[str, str]] = Field(min_length=1)
    definition: str
    attributes: list[Attribute] = Field(default_factory=list)
    # An empty field is not part of the hash, so the hash of an older file stays.
    document_relation: (
        Literal["replaces", "annex_of", "amends", "drops", "references"] | None
    ) = Field(default=None, exclude_if=lambda kind: kind is None)
    status: Status


class Question(_Strict):
    """A question that the graph must answer, and the ways to its answer."""

    id: str
    text: str
    priority: Literal["must", "should"]
    paths: list[list[str]] = Field(default_factory=list)


def _require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


class OntologyFile(_Strict):
    """The checked content of an ontology file.

    ``main`` is the type of the thing that one document describes, e.g. the device
    of a manual.
    """

    format: Literal["runic-ontology/1", "runewright/1"]
    id: str
    version: str = Field(pattern=r"^[\w.+-]{1,40}$")
    main: str | None = None
    languages: list[str] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    types: list[EntityType] = Field(min_length=1)
    relations: list[RelationType] = Field(default_factory=list)
    metadata: list[MetadataField] = Field(default_factory=list)
    content: ContentRules = Field(default_factory=ContentRules)

    # ── Checks ──────────────────────────────────────────────────────────────

    @model_validator(mode="after")
    def _check(self) -> Self:
        _require(re.fullmatch(r"[a-z][a-z0-9-]*", self.id), f"id {self.id!r}")
        self._check_types()
        self._check_relations()
        self._check_fields()
        self._check_questions()
        return self

    def _check_types(self) -> None:
        names = [t.name for t in self.types]
        doubled = sorted({name for name in names if names.count(name) > 1})
        _require(not doubled, f"types that exist twice: {', '.join(doubled)}")
        _require(
            self.main is None or self.main in names,
            f"the main type {self.main} does not exist",
        )
        for t in self.types:
            _require(_TYPE_NAME.fullmatch(t.name), f"{t.name!r} is no valid type name")
            _require(
                t.name not in _RUNIC_TYPES, f"{t.name} belongs to the content layer"
            )
            _require(
                t.parent is None or t.parent in names,
                f"{t.name}: the parent {t.parent} does not exist",
            )
            _require(
                t.within is None or (t.within in names and t.within != t.name),
                f"{t.name}: the owner {t.within} does not exist",
            )
            _require(
                t.key is None or t.key in {a.name for a in t.attributes},
                f"{t.name}: the key {t.key} is not one of its attributes",
            )
            if t.pattern is not None:
                try:
                    re.compile(t.pattern)
                except re.error as exc:
                    raise ValueError(f"{t.name}: wrong pattern: {exc}") from exc

    def _check_relations(self) -> None:
        known = {t.name for t in self.types}
        names = [r.name for r in self.relations]
        doubled = sorted({name for name in names if names.count(name) > 1})
        _require(not doubled, f"relations that exist twice: {', '.join(doubled)}")
        for r in self.relations:
            _require(
                _RELATION_NAME.fullmatch(r.name),
                f"{r.name!r} is no valid relation name",
            )
            _require(
                r.name not in _RUNIC_RELATIONS, f"{r.name} belongs to the content layer"
            )
            unknown = sorted({end for pair in r.pairs for end in pair} - known)
            _require(not unknown, f"{r.name}: unknown types {', '.join(unknown)}")

    def _check_fields(self) -> None:
        owners: list[tuple[str, list[Attribute]]] = [
            *((t.name, t.attributes) for t in self.types),
            *((r.name, r.attributes) for r in self.relations),
            ("metadata", list(self.metadata)),
        ]
        for owner, fields in owners:
            for field in fields:
                _require(
                    _FIELD_NAME.fullmatch(field.name) and not iskeyword(field.name),
                    f"{owner}: {field.name!r} is no valid field name",
                )
                _require(
                    field.name not in _RUNIC_FIELDS,
                    f"{owner}: runic sets the field {field.name} itself",
                )
        for field in self.metadata:
            _require(
                field.name not in _VALIDITY or field.type == "date",
                f"metadata: {field.name} needs the type date",
            )

    def _check_questions(self) -> None:
        """Every step of a path must exist, in either direction."""
        pairs = {r.name: r.pairs for r in self.relations}
        labels = {t.name: self.labels_of(t.name) for t in self.types}
        for question in self.questions:
            for path in question.paths:
                ends, steps = path[::2], path[1::2]
                _require(len(ends) == len(steps) + 1, f"{question.id}: incomplete path")
                for (a, b), rel in zip(pairwise(ends), steps, strict=True):
                    ends = labels.get(a, []), labels.get(b, [])
                    _require(
                        any(
                            (x in ends[0] and y in ends[1])
                            or (y in ends[0] and x in ends[1])
                            for x, y in pairs.get(rel, [])
                        ),
                        f"{question.id}: there is no {a} {rel} {b}",
                    )

    # ── What the rest of runic asks ─────────────────────────────────────────

    def usable_types(self) -> list[EntityType]:
        """Return the types that a thing can have."""
        return [t for t in self.types if not t.abstract and t.status != _REJECTED]

    def usable_relations(self) -> list[RelationType]:
        """Return the relations that nobody rejected."""
        return [r for r in self.relations if r.status != _REJECTED]

    def document_relations(self) -> dict[str, str]:
        """Return the relations that are also ones between documents, with their kinds."""
        return {
            r.name: r.document_relation
            for r in self.usable_relations()
            if r.document_relation
        }

    def main_type(self) -> str:
        """Return the type of the thing that one document describes.

        Without ``main`` it is the type inside which most other types are named.
        """
        owners = [t.within for t in self.usable_types() if t.within]
        most = max(dict.fromkeys(owners), key=owners.count) if owners else ""
        return self.main or most

    def labels_of(self, type_name: str) -> list[str]:
        """Return all labels of a thing, from the general to the special one."""
        parents = {t.name: t.parent for t in self.types}
        chain: list[str] = []
        current: str | None = type_name
        while current is not None and current not in chain:
            chain.insert(0, current)
            current = parents.get(current)
        return ["Entity", *chain]

    def attributes_of(self, type_name: str) -> list[Attribute]:
        """Return the attributes of a type and of all types above it."""
        by_name = {t.name: t for t in self.types}
        found = {
            a.name: a
            for label in self.labels_of(type_name)[1:]
            for a in by_name[label].attributes
        }
        return list(found.values())

    def owner_of(self, type_name: str) -> str | None:
        """Return the type inside which a name is unique, also from a type above."""
        by_name = {t.name: t for t in self.types}
        owners = [by_name[label].within for label in self.labels_of(type_name)[1:]]
        return next((owner for owner in reversed(owners) if owner), None)

    def metadata_for(self, place: str) -> list[MetadataField]:
        """Return the metadata fields that apply to *place*, e.g. ``chunk``."""
        return [field for field in self.metadata if place in field.applies_to]

    def word_language(self) -> str | None:
        """Return the language of the word index by its name, e.g. ``german``."""
        code = self.content.language or next(iter(self.languages), "")
        return _WORD_LANGUAGES.get(code.partition("-")[0].lower())

    def digest(self) -> str:
        """Return a hash of the content.  Comments and layout do not change it."""
        return hashlib.sha256(self.model_dump_json(by_alias=True).encode()).hexdigest()

    def only_values(self) -> bool:
        """Whether ``value`` is the only attribute that any thing has."""
        names = {
            a.name for t in self.usable_types() for a in self.attributes_of(t.name)
        }
        return names == {_VALUE}

    def card(self) -> str:
        """Return the text about the ontology that the model reads."""
        lines = ["Entity types:"]
        for t in self.usable_types():
            limits = f" {t.not_}" if t.not_ else ""
            example = f" Example: {t.examples[0]}." if t.examples else ""
            lines.append(f"- {t.name}: {t.definition}{limits}{example}")
        lines += [
            "- Other: use this when no type fits.",
            "",
            "Allowed relations (source -> target). Use no others:",
        ]
        for r in self.usable_relations():
            pairs = "; ".join(f"{a} -> {b}" for a, b in r.pairs)
            lines.append(f"- {r.name}: {pairs}. {r.definition}")
        attributes = [
            f"{t.name}.{a.name}" + (f" [{a.unit}]" if a.unit else "")
            for t in self.usable_types()
            for a in self.attributes_of(t.name)
        ]
        if attributes:
            lines += [
                "",
                "These are attributes, never entities: " + ", ".join(attributes),
            ]
        return "\n".join(lines)


def load_ontology(path: str | Path) -> OntologyFile:
    """Read and check the ontology file at *path*."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return OntologyFile.model_validate(data)
    except yaml.YAMLError as exc:
        raise OntologyError(f"{path} is not valid YAML: {exc}") from exc
    except ValidationError as exc:
        problems = [
            f"{'.'.join(map(str, error['loc'])) or 'file'}: {error['msg']}"
            for error in exc.errors()
        ]
        raise OntologyError(f"{path}: " + "; ".join(problems)) from exc


def attribute_names(spec: OntologyFile) -> list[str]:
    """Return the names of all attributes that a model may fill, sorted."""
    of_types = [spec.attributes_of(t.name) for t in spec.usable_types()]
    of_relations = [r.attributes for r in spec.usable_relations()]
    return sorted({a.name for found in [*of_types, *of_relations] for a in found})
