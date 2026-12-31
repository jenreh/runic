"""Tests for reading an ontology file and for the classes built from it."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Any

import pytest
import yaml

from runic.rag.core.exceptions import OntologyError
from runic.rag.extraction.ontology_extractor import attribute_names
from runic.rag.ontology.file import (
    _RUNIC_FIELDS,
    Attribute,
    OntologyFile,
    load_ontology,
)
from runic.rag.ontology.models import Chunk, ContentDocument, Entity, FactEdge
from runic.rag.ontology.ontology import Ontology
from runic.rag.versions.metadata import BUILT_IN

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"


def _changed(change: Any) -> dict[str, Any]:
    data = yaml.safe_load(FILE.read_text(encoding="utf-8"))
    change(data)
    return data


def test_the_example_is_valid_and_leaves_out_what_was_rejected() -> None:
    spec = load_ontology(FILE)
    assert [t.name for t in spec.usable_types()] == [
        "Equipment",
        "Component",
        "Material",
        "Room",
    ]
    assert [r.name for r in spec.usable_relations()] == [
        "PART_OF",
        "LOCATED_IN",
        "MADE_OF",
    ]
    assert spec.main_type() == "Equipment"
    assert spec.labels_of("Room") == ["Entity", "Place", "Room"]


def test_a_file_of_runewright_is_accepted_too() -> None:
    data = _changed(lambda d: d.update(format="runewright/1"))
    assert OntologyFile.model_validate(data).id == "pump-station"


def test_the_card_names_types_relations_and_attributes() -> None:
    card = load_ontology(FILE).card()
    assert "- Equipment: A machine with its own tag number." in card
    assert "- MADE_OF: Component -> Material; Equipment -> Material." in card
    assert "Equipment.max_pressure [bar]" in card
    assert "OWNED_BY" not in card
    assert "Person" not in card


def test_passage_is_an_older_word_for_chunk_in_a_file() -> None:
    old = OntologyFile.model_validate(
        _changed(lambda d: d["metadata"][0].update(applies_to=["document", "passage"]))
    )
    assert [field.name for field in old.metadata_for("chunk")] == ["customer"]
    assert old.digest() == load_ontology(FILE).digest()


def test_a_relation_can_be_one_between_documents() -> None:
    spec = OntologyFile.model_validate(
        _changed(lambda d: d["relations"][0].update(document_relation="annex_of"))
    )
    first, rejected = spec.relations[0], spec.relations[-1]
    assert spec.document_relations() == {first.name: "annex_of"}
    assert load_ontology(FILE).document_relations() == {}
    # A relation that somebody rejected is never read.
    spec = OntologyFile.model_validate(
        _changed(
            lambda d: d["relations"][-1].update(
                document_relation="annex_of", status="rejected"
            )
        )
    )
    assert rejected.name not in spec.document_relations()


def test_the_new_field_does_not_change_the_hash_of_older_files() -> None:
    """A generated package stores this hash, and its database an index for it."""
    old = "bffec39c30efa09c1cf00dd65b60eeed977d29e13b74e88718ac6daa1cd4a91d"
    assert load_ontology(FILE).digest() == old
    new = _changed(lambda d: d["relations"][0].update(document_relation="drops"))
    assert OntologyFile.model_validate(new).digest() != old


def _name_attribute(data: dict[str, Any], name: str) -> None:
    data["types"][0]["attributes"][1].update(name=name)


def _name_relation(data: dict[str, Any], name: str) -> None:
    data["relations"][0].update(name=name)


def test_the_hash_ignores_comments_but_not_content() -> None:
    spec = load_ontology(FILE)
    same = OntologyFile.model_validate(yaml.safe_load(FILE.read_text()))
    other = OntologyFile.model_validate(_changed(lambda d: d.update(version="0.2.0")))
    assert spec.digest() == same.digest() != other.digest()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["types"][0].update(name="Equip) DETACH DELETE"), "Equip"),
        (lambda d: d["relations"][0].update(name="PART OF"), "PART OF"),
        (
            lambda d: d["relations"][0].update(document_relation="ends"),
            "document_relation",
        ),
        (
            lambda d: d["types"][0]["attributes"][1].update(name="embedding"),
            "embedding",
        ),
        (lambda d: d["types"][0]["attributes"][1].update(name="sources"), "sources"),
        (lambda d: d["types"][0]["attributes"][1].update(name="chunks"), "chunks"),
        *(
            (partial(_name_attribute, name=name), name)
            for name in (
                "passages",
                "elements",
                "described_by",
                "document_relations",
                "document_names",
                "referenced_sections",
                "extraction_status",
                "extraction_subject",
            )
        ),
        (lambda d: d["types"][0].update(key="missing"), "missing"),
        (lambda d: d["types"][2].update(name="Chunk"), "Chunk"),
        (lambda d: d["types"][2].update(name="ContentElement"), "ContentElement"),
        (lambda d: d["relations"][0].update(name="HAS_CHUNK"), "HAS_CHUNK"),
        *(
            (partial(_name_relation, name=name), name)
            for name in (
                "HAS_ELEMENT",
                "NEXT_ELEMENT",
                "NEXT_SECTION",
                "CROSS_REFERENCES",
                "RELATED_DOCUMENT",
            )
        ),
        (lambda d: d["relations"][0]["pairs"].append(["Equipment", "Pipe"]), "Pipe"),
        (lambda d: d["questions"][0].update(paths=[["Room", "MADE_OF", "Room"]]), "q1"),
        (lambda d: d["types"].append(dict(d["types"][0], id="t99")), "Equipment"),
        (lambda d: d.update(main="Pipe"), "Pipe"),
        (lambda d: d["types"][1].update(within="Pipe"), "Pipe"),
        (lambda d: d["types"][4].update(parent="Pipe"), "Pipe"),
        (lambda d: d["types"][0].update(pattern="("), "pattern"),
        (lambda d: d["metadata"][0].update(name="class"), "class"),
    ],
)
def test_a_wrong_file_is_refused_with_a_clear_message(
    change: Any, message: str, tmp_path: Path
) -> None:
    path = tmp_path / "wrong.yaml"
    path.write_text(yaml.safe_dump(_changed(change), sort_keys=False))
    with pytest.raises(OntologyError, match=message):
        load_ontology(path)


@pytest.mark.parametrize("model", [Chunk, ContentDocument, Entity, FactEdge])
def test_no_attribute_can_replace_a_field_of_runic(model: type) -> None:
    # A file may declare the metadata that every document can have.
    metadata = {field.name for field in BUILT_IN}
    assert set(model.__annotations__) <= _RUNIC_FIELDS | metadata


def test_a_file_that_is_not_an_ontology_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "list.yaml"
    path.write_text("- one\n- two\n")
    with pytest.raises(OntologyError):
        load_ontology(path)


def test_an_ontology_from_a_file_has_typed_classes() -> None:
    ontology = Ontology.from_file(FILE)
    assert ontology.entity_types() == ["Equipment", "Component", "Material", "Room"]
    assert ontology.spec is not None
    equipment = ontology.subtype_for("Equipment")
    machine: Any = equipment(canonical_key="k", name="GB-7", type="Equipment")
    machine.max_pressure = 16.0
    assert machine.max_pressure == 16.0
    names = {model.__name__ for model in ontology.schema_models()}
    content = {"ContentDocument", "ContentSection", "ContentElement", "ContentPage"}
    assert {"Entity", "Chunk", "Room", *content} <= names


def test_an_ontology_without_a_file_has_no_spec() -> None:
    assert Ontology.default().spec is None
    assert Ontology.from_types(["Person"]).spec is None


def test_two_files_with_the_same_type_name_keep_their_own_classes() -> None:
    first = Ontology.from_file(FILE)
    second = Ontology.from_spec(
        OntologyFile.model_validate(_changed(lambda d: d.update(id="other")))
    )
    assert first.subtype_for("Room") is not second.subtype_for("Room")
    assert Ontology.from_file(FILE).subtype_for("Room") is first.subtype_for("Room")


def test_the_word_index_gets_the_name_of_a_language() -> None:
    spec = load_ontology(FILE)
    assert spec.word_language() == "english"
    content = spec.content.model_copy(update={"language": None})
    german = spec.model_copy(update={"languages": ["de-DE"], "content": content})
    assert german.word_language() == "german"
    unknown = spec.model_copy(update={"languages": ["xx"], "content": content})
    assert unknown.word_language() is None


def test_a_type_has_the_attributes_of_the_types_above_it() -> None:
    """Also of an abstract type, which no thing ever has itself."""
    spec = load_ontology(FILE)
    area = Attribute(name="area", type="number", unit="m2")
    spec.types[3].attributes.append(area)
    assert spec.attributes_of("Room") == [area]
    assert "Room.area [m2]" in spec.card()
    assert "area" in attribute_names(spec)
    room: Any = Ontology.from_spec(spec).subtype_for("Room")
    assert room(canonical_key="k", name="hall 7", type="Room", area=80.0).area == 80.0


def test_a_path_may_use_a_subtype() -> None:
    data = load_ontology(FILE).model_dump(by_alias=True)
    pump = data["types"][0] | {"id": "t11", "name": "Pump", "parent": "Equipment"}
    data["types"].append(pump)
    data["questions"][0]["paths"] = [["Pump", "LOCATED_IN", "Room"]]
    assert OntologyFile.model_validate(data)
