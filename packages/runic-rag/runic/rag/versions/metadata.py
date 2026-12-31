"""Values about a document that are not in its text, e.g. its version.

Every graph knows the fields in :data:`BUILT_IN`.  An ontology file can declare further
ones, and it can declare one of these names itself, e.g. with a number as the version.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from runic.rag.core.domain import LeftOut
from runic.rag.extraction.facts import convert
from runic.rag.ontology.file import MetadataField

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from runic.rag.ontology.file import AttributeType, OntologyFile

__all__ = ["BUILT_IN", "checked_metadata", "metadata_fields"]

type _Place = Literal["document", "chunk"]


def _field(name: str, kind: AttributeType = "text") -> MetadataField:
    return MetadataField(name=name, type=kind, applies_to=["document", "chunk"])


BUILT_IN = (
    _field("product"),
    _field("version"),
    _field("language"),
    _field("valid_from", "date"),
    _field("valid_to", "date"),
)
"""The fields that a document can have without an ontology file.

``valid_from`` is the first day on which the document is valid, and ``valid_to`` the
last one.
"""


def metadata_fields(spec: OntologyFile | None, place: _Place) -> list[MetadataField]:
    """Return the metadata fields of a document or of its chunks.

    A field of :data:`BUILT_IN` that *spec* declares for documents or chunks is used as
    it stands there, also if it then applies to only one of both.
    """
    if spec is None:
        return list(BUILT_IN)
    here = spec.metadata_for(place)
    declared = {f.name for f in [*spec.metadata_for("document"), *here]}
    return [*here, *(field for field in BUILT_IN if field.name not in declared)]


def checked_metadata(
    raw: Mapping[str, Any], fields: Iterable[MetadataField]
) -> tuple[dict[str, Any], list[LeftOut]]:
    """Return the values of *raw* in the types of *fields*, and what does not fit."""
    known = {field.name: field for field in fields}
    checked: dict[str, Any] = {}
    left_out: list[LeftOut] = []

    def leave_out(name: str, reason: str) -> None:
        left_out.append(LeftOut(reason=reason, item=f"{name} = {raw[name]}"))

    for name, value in raw.items():
        if (field := known.get(name)) is None:
            leave_out(name, "metadata that neither runic nor the ontology file knows")
        elif (fitting := convert(value, field.type, field.unit)) is None:
            leave_out(name, "metadata of a wrong type")
        else:
            checked[name] = fitting
    first, last = checked.get("valid_from"), checked.get("valid_to")
    if first and last and last < first:
        del checked["valid_to"]
        leave_out("valid_to", "valid_to is before valid_from")
    return checked, left_out
