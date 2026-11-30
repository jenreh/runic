from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RangeIndex:
    label: str
    prop: str
    rel: bool = False


@dataclass(frozen=True)
class FulltextIndex:
    label: str
    props: tuple[str, ...]
    language: str | None = None
    stopwords: tuple[str, ...] | None = None
    rel: bool = False

    def __init__(
        self,
        label: str,
        props: list[str] | tuple[str, ...],
        language: str | None = None,
        stopwords: list[str] | tuple[str, ...] | None = None,
        *,
        rel: bool = False,
    ) -> None:
        object.__setattr__(self, "label", label)
        object.__setattr__(self, "props", tuple(props))
        object.__setattr__(self, "language", language)
        object.__setattr__(
            self, "stopwords", tuple(stopwords) if stopwords is not None else None
        )
        object.__setattr__(self, "rel", rel)


@dataclass(frozen=True)
class VectorIndex:
    label: str
    prop: str
    dimension: int
    similarity: str
    m: int = 16
    ef_construction: int = 200
    ef_runtime: int = 10
    rel: bool = False
    filter_props: tuple[str, ...] = ()

    # Positional as the generated dataclass signature was, so manifests keep working.
    def __init__(  # noqa: PLR0917
        self,
        label: str,
        prop: str,
        dimension: int,
        similarity: str,
        m: int = 16,
        ef_construction: int = 200,
        ef_runtime: int = 10,
        *,
        rel: bool = False,
        filter_props: list[str] | tuple[str, ...] = (),
    ) -> None:
        object.__setattr__(self, "label", label)
        object.__setattr__(self, "prop", prop)
        object.__setattr__(self, "dimension", dimension)
        object.__setattr__(self, "similarity", similarity)
        object.__setattr__(self, "m", m)
        object.__setattr__(self, "ef_construction", ef_construction)
        object.__setattr__(self, "ef_runtime", ef_runtime)
        object.__setattr__(self, "rel", rel)
        object.__setattr__(self, "filter_props", tuple(filter_props))


@dataclass(frozen=True)
class UniqueConstraint:
    entity: str  # "NODE" | "RELATIONSHIP"
    label: str
    props: tuple[str, ...]

    def __init__(
        self, entity: str, label: str, props: list[str] | tuple[str, ...]
    ) -> None:
        object.__setattr__(self, "entity", entity)
        object.__setattr__(self, "label", label)
        object.__setattr__(self, "props", tuple(props))


@dataclass(frozen=True)
class MandatoryConstraint:
    entity: str  # "NODE" | "RELATIONSHIP"
    label: str
    props: tuple[str, ...]

    def __init__(
        self, entity: str, label: str, props: list[str] | tuple[str, ...]
    ) -> None:
        object.__setattr__(self, "entity", entity)
        object.__setattr__(self, "label", label)
        object.__setattr__(self, "props", tuple(props))


@dataclass(frozen=True)
class KeyConstraint:
    """Properties that exist and are unique together (RelateDB)."""

    entity: str  # "NODE" | "RELATIONSHIP"
    label: str
    props: tuple[str, ...]

    def __init__(
        self, entity: str, label: str, props: list[str] | tuple[str, ...]
    ) -> None:
        object.__setattr__(self, "entity", entity)
        object.__setattr__(self, "label", label)
        object.__setattr__(self, "props", tuple(props))


@dataclass(frozen=True)
class TypeConstraint:
    """A property restricted to a type such as ``STRING`` (RelateDB)."""

    entity: str  # "NODE" | "RELATIONSHIP"
    label: str
    props: tuple[str, ...]
    property_type: str

    def __init__(
        self,
        entity: str,
        label: str,
        props: list[str] | tuple[str, ...],
        property_type: str,
    ) -> None:
        object.__setattr__(self, "entity", entity)
        object.__setattr__(self, "label", label)
        object.__setattr__(self, "props", tuple(props))
        object.__setattr__(self, "property_type", property_type)


Constraint = UniqueConstraint | MandatoryConstraint | KeyConstraint | TypeConstraint

CONSTRAINT_KINDS: dict[str, type[Constraint]] = {
    "UNIQUE": UniqueConstraint,
    "MANDATORY": MandatoryConstraint,
    "KEY": KeyConstraint,
    "TYPE": TypeConstraint,
}


def constraint_kind(constraint: Constraint) -> str:
    """Return the ``create_constraint`` kind that declares *constraint*."""
    return next(k for k, cls in CONSTRAINT_KINDS.items() if type(constraint) is cls)


@dataclass
class SchemaManifest:
    range_indexes: list[RangeIndex] = field(default_factory=list)
    fulltext_indexes: list[FulltextIndex] = field(default_factory=list)
    vector_indexes: list[VectorIndex] = field(default_factory=list)
    constraints: list[Constraint] = field(default_factory=list)
