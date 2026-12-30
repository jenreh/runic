"""Ontology — the single source of the entity-type vocabulary and OGM models.

An :class:`Ontology` bundles the set of entity-type names with their backing
OGM :class:`~runic.rag.ontology.models.Entity` subclasses. Subtypes may be supplied as
ready-made classes or built dynamically from type-name strings via the OGM
``Node`` metaclass (``labels=["Entity", T]``, ``primary_label="Entity"``).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from runic.ogm import Field, Node
from runic.rag.ontology.models import (
    Chunk,
    Concept,
    ContentDocument,
    ContentElement,
    ContentPage,
    ContentSection,
    Entity,
    Event,
    Location,
    Organization,
    Person,
    Product,
    RelationEdge,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from runic.rag.ontology.file import Attribute, OntologyFile

log = logging.getLogger(__name__)

__all__ = ["Ontology"]

_DEFAULT_SUBTYPES: tuple[type[Entity], ...] = (
    Person,
    Organization,
    Location,
    Concept,
    Product,
    Event,
)


# Dynamically-built subtypes are memoised by name: each Entity subclass
# registers itself permanently in the global OGM metadata at creation, so
# repeated Ontology.from_types([...]) calls must reuse one class per name
# rather than minting (and leaking) a new registration every time.
_DYNAMIC_SUBTYPES: dict[str, type[Entity]] = {}


def _build_entity_subtype(type_name: str) -> type[Entity]:
    """Dynamically create (and memoise) an :class:`Entity` subclass for *type_name*.

    Uses the OGM ``Node`` metaclass machinery: passing ``labels`` and
    ``primary_label`` as class keywords routes through
    ``Node.__init_subclass__``, registering the new class in the OGM metadata.
    The result is cached by name so a given type yields exactly one class object.
    """
    cached = _DYNAMIC_SUBTYPES.get(type_name)
    if cached is not None:
        return cached
    subtype = type(
        type_name,
        (Entity,),
        {"__module__": __name__, "__doc__": f"Dynamic entity subtype: {type_name}."},
        labels=["Entity", type_name],
        primary_label="Entity",
    )
    _DYNAMIC_SUBTYPES[type_name] = subtype
    return subtype


_PYTHON_TYPES: dict[str, type] = {
    "text": str,
    "number": float,
    "date": str,
    "yes_no": bool,
}

# Classes of an ontology file, by the hash of the file, for the same reason.
_FILE_MODELS: dict[str, tuple[list[type[Entity]], list[type[Node]]]] = {}


def _build_file_models(
    spec: OntologyFile,
) -> tuple[list[type[Entity]], list[type[Node]]]:
    """Create (and memoise) the classes for the things and for the content layer.

    The classes of one file share a module name of their own, so a second file
    with a type of the same name does not get them.
    """
    digest = spec.digest()
    if digest not in _FILE_MODELS:
        module = f"{__name__}.{spec.id}.{digest[:12]}"
        shared = spec.metadata_for("thing")
        things = [
            _with_fields(
                Entity,
                t.name,
                [*spec.attributes_of(t.name), *shared],
                labels=spec.labels_of(t.name),
                indexed={t.key} if t.key else set(),
                module=module,
                doc=t.definition,
            )
            for t in spec.usable_types()
        ]
        content: list[type[Node]] = [
            _with_fields(
                base,
                base.__name__,
                fields,
                labels=[base.__name__],
                indexed={field.name for field in fields},
                module=module,
                doc=f"{base.__name__} with the metadata of {spec.id}.",
            )
            for base, place in ((ContentDocument, "document"), (Chunk, "chunk"))
            if (fields := spec.metadata_for(place))
        ]
        _FILE_MODELS[digest] = (things, content)
    return _FILE_MODELS[digest]


def _with_fields(
    base: type[Any],
    name: str,
    fields: Sequence[Attribute],
    *,
    labels: list[str],
    indexed: set[str],
    module: str,
    doc: str,
) -> type[Any]:
    """Create a subclass of *base* with an optional field for each attribute."""
    body: dict[str, Any] = {
        "__module__": module,
        "__doc__": doc,
        "__annotations__": {f.name: _PYTHON_TYPES[f.type] | None for f in fields},
        **{f.name: Field(default=None, index=f.name in indexed) for f in fields},
    }
    return type(name, (base,), body, labels=labels, primary_label=labels[0])


# The content layer, which is the same for every ontology except for metadata.
_CONTENT_MODELS: tuple[type[Node], ...] = (
    Chunk,
    ContentDocument,
    ContentSection,
    ContentElement,
    ContentPage,
)


class Ontology:
    """The entity-type vocabulary plus its OGM model classes.

    Construct directly with explicit subclasses, or use :meth:`default`,
    :meth:`from_types` or :meth:`from_file`. The ontology never duplicates a type
    name; the first model registered for a given subtype label wins.

    ``spec`` is the content of the ontology file.  With it the ingestion writes
    typed things and relations and checks them against the file.
    """

    def __init__(
        self,
        entity_models: list[type[Entity]] | None = None,
        *,
        spec: OntologyFile | None = None,
        content_models: Sequence[type[Node]] = (),
    ) -> None:
        self.spec = spec
        own = {model.__name__: model for model in content_models}
        self._content_models = [own.get(m.__name__, m) for m in _CONTENT_MODELS]
        self._subtypes: dict[str, type[Entity]] = {}
        for model in entity_models or []:
            self._register(model)

    # ── Construction helpers ────────────────────────────────────────────────

    @classmethod
    def default(cls) -> Ontology:
        """Return an ontology with the generic built-in entity subtypes."""
        return cls(entity_models=list(_DEFAULT_SUBTYPES))

    @classmethod
    def from_types(cls, type_names: list[str]) -> Ontology:
        """Build an ontology by dynamically creating subtypes for *type_names*.

        Existing built-in subtypes (Person, Organization, ...) are reused when
        their name matches; otherwise a new subclass is generated.
        """
        builtin = {m.__name__: m for m in _DEFAULT_SUBTYPES}
        models: list[type[Entity]] = []
        for name in type_names:
            model = builtin.get(name) or _build_entity_subtype(name)
            models.append(model)
        return cls(entity_models=models)

    @classmethod
    def from_file(cls, path: str | Path) -> Ontology:
        """Build an ontology from the YAML file at *path*."""
        from runic.rag.ontology.file import load_ontology

        return cls.from_spec(load_ontology(path))

    @classmethod
    def from_spec(
        cls,
        spec: OntologyFile,
        models: list[type[Entity]] | None = None,
        *,
        content_models: Sequence[type[Node]] = (),
    ) -> Ontology:
        """Build an ontology from a checked file.

        *models* are the generated classes of the project, and *content_models*
        its classes for documents and chunks with their metadata.  Without
        *models* all these classes are created here.
        """
        if models is None:
            models, content_models = _build_file_models(spec)
        return cls(entity_models=models, spec=spec, content_models=content_models)

    # ── Introspection ───────────────────────────────────────────────────────

    def entity_types(self) -> list[str]:
        """Return the ordered list of entity-type names in this ontology."""
        return list(self._subtypes.keys())

    def subtype_for(self, type: str) -> type[Entity]:  # noqa: A002
        """Return the :class:`Entity` subclass for *type*.

        Falls back to the base :class:`Entity` class for unknown type names so
        extraction of an unmodelled type still persists as a generic entity.
        """
        return self._subtypes.get(type, Entity)

    def schema_models(self) -> list[type]:
        """Return all OGM model classes required to bootstrap this ontology.

        Includes the base :class:`Entity`, every subtype, the nodes of the
        content layer, and the :class:`RelationEdge` — deduplicated, base-first.
        """
        models: list[type] = [Entity]
        models.extend(self._subtypes.values())
        models += [*self._content_models, RelationEdge]
        # Dedupe while preserving order.
        seen: set[type] = set()
        result: list[type] = []
        for model in models:
            if model not in seen:
                seen.add(model)
                result.append(model)
        return result

    # ── Internals ───────────────────────────────────────────────────────────

    def _register(self, model: type[Entity]) -> None:
        subtype_label = self._subtype_label(model)
        if subtype_label in self._subtypes:
            log.debug("Subtype %s already registered; keeping first.", subtype_label)
            return
        self._subtypes[subtype_label] = model

    @staticmethod
    def _subtype_label(model: type[Entity]) -> str:
        """Derive the subtype name (the most special label, else the class name)."""
        labels: list[str] = getattr(model, "_labels", [model.__name__])
        return next((la for la in reversed(labels) if la != "Entity"), model.__name__)

    def __repr__(self) -> str:
        return f"Ontology(types={self.entity_types()!r})"
