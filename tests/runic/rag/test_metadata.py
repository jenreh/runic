"""Metadata of a document, with and without an ontology file."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from runic.ogm.schema.index_manager import extract_declared_specs
from runic.rag.core.exceptions import OntologyError
from runic.rag.ontology.file import OntologyFile, load_ontology
from runic.rag.ontology.models import Chunk, ContentDocument
from runic.rag.ontology.ontology import Ontology
from runic.rag.versions.metadata import checked_metadata, metadata_fields

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"
BUILT_IN = {"product", "version", "language", "valid_from", "valid_to"}


def _spec(*declared: dict[str, Any]) -> OntologyFile:
    data = yaml.safe_load(FILE.read_text(encoding="utf-8"))
    data["metadata"] = list(declared)
    return OntologyFile.model_validate(data)


def _names(spec: OntologyFile | None, place: Any) -> set[str]:
    return {field.name for field in metadata_fields(spec, place)}


@pytest.mark.parametrize("place", ["document", "chunk"])
def test_every_document_can_have_a_version_and_dates(place: str) -> None:
    assert _names(None, place) == BUILT_IN
    customer = {"name": "customer", "type": "text", "applies_to": ["document"]}
    assert _names(_spec(customer), "document") == {*BUILT_IN, "customer"}
    assert _names(_spec(customer), "chunk") == BUILT_IN


def test_the_declaration_in_the_ontology_file_wins() -> None:
    spec = _spec({"name": "version", "type": "number", "applies_to": ["document"]})
    (version,) = [f for f in metadata_fields(spec, "document") if f.name == "version"]
    assert version.type == "number"
    # The file wants it on the document only.
    assert _names(spec, "chunk") == BUILT_IN - {"version"}


def test_a_field_of_things_says_nothing_about_documents() -> None:
    spec = _spec({"name": "version", "type": "number", "applies_to": ["thing"]})
    (version,) = [f for f in metadata_fields(spec, "document") if f.name == "version"]
    assert version.type == "text"


@pytest.mark.parametrize("name", ["valid_from", "valid_to"])
def test_a_date_of_validity_must_be_a_date(tmp_path: Path, name: str) -> None:
    data = yaml.safe_load(FILE.read_text(encoding="utf-8"))
    data["metadata"] = [{"name": name, "type": "text", "applies_to": ["document"]}]
    path = tmp_path / "ontology.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(OntologyError, match=f"{name} needs the type date"):
        load_ontology(path)


def test_values_are_converted_to_their_type() -> None:
    raw = {"version": 2, "valid_from": date(2026, 5, 1), "valid_to": "2027-04-30"}
    checked, left_out = checked_metadata(raw, metadata_fields(None, "document"))
    assert checked == {
        "version": "2",
        "valid_from": "2026-05-01",
        "valid_to": "2027-04-30",
    }
    assert left_out == []


def test_unknown_metadata_and_a_wrong_type_are_reported() -> None:
    raw = {"colour": "red", "valid_from": "next year"}
    checked, left_out = checked_metadata(raw, metadata_fields(None, "document"))
    assert checked == {}
    assert [(item.item, item.reason) for item in left_out] == [
        ("colour = red", "metadata that neither runic nor the ontology file knows"),
        ("valid_from = next year", "metadata of a wrong type"),
    ]


def test_a_last_day_before_the_first_one_is_left_out() -> None:
    raw = {"valid_from": "2026-05-01", "valid_to": "2026-04-30"}
    checked, left_out = checked_metadata(raw, metadata_fields(None, "document"))
    # Otherwise no question would ever find the document.
    assert checked == {"valid_from": "2026-05-01"}
    assert [item.reason for item in left_out] == ["valid_to is before valid_from"]


def test_a_declared_field_replaces_the_one_of_the_graph_class() -> None:
    spec = _spec(
        {"name": "version", "type": "number", "applies_to": ["document", "chunk"]}
    )
    models: dict[str, Any] = {
        model.__name__: model for model in Ontology.from_spec(spec).schema_models()
    }
    for name in ("ContentDocument", "Chunk"):
        assert models[name].__annotations__ == {"version": float | None}
    chunk = models["Chunk"](id="c", text="t", source="s", version=2.0, product="PS-7")
    assert (chunk.version, chunk.product) == (2.0, "PS-7")


@pytest.mark.parametrize("model", [Chunk, ContentDocument])
def test_a_search_can_use_an_index_for_the_built_in_fields(model: type) -> None:
    """Every field of the ontology file has one, and the file can declare these too."""
    indexed = {spec.property for spec in extract_declared_specs(model)}
    assert indexed >= {"product", "version", "valid_from", "valid_to"}
