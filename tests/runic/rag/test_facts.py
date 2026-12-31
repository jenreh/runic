"""Tests for the pure step from an extraction to the rows of the graph."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from runic.rag.core.domain import (
    Chunk,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    Subject,
)
from runic.rag.extraction.facts import FactBuilder, GraphFacts, convert
from runic.rag.ontology.file import Attribute, OntologyFile, load_ontology

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"
_TEXT = (
    "The machine GB-7 stands in hall 7. The shaft of GB-7 is made of S235JR. "
    "GB-7 has a maximum pressure of 16,5 bar."
)


def _chunk(text: str = _TEXT, number: int = 0) -> Chunk:
    return Chunk(id=f"c{number}", text=text, seq=number, source="gb7.pdf")


def _entity(name: str, typ: str, quote: str = "", **attributes: str) -> ExtractedEntity:
    return ExtractedEntity(
        name=name, type=typ, quote=quote or name, attributes=attributes
    )


def _relation(source: str, rel: str, target: str, quote: str) -> ExtractedRelation:
    return ExtractedRelation(source=source, target=target, rel_type=rel, quote=quote)


def _build(
    *parts: tuple[Chunk, Extraction], subject: Subject | None = None
) -> GraphFacts:
    builder = FactBuilder(load_ontology(FILE))
    return builder.build(list(parts), subject or Subject(name="GB-7"))


def _reasons(facts: GraphFacts) -> list[str]:
    return [item.reason for item in facts.left_out]


@pytest.mark.parametrize(
    ("value", "kind", "expected"),
    [
        ("16,5 bar", "number", 16.5),
        ("about -3 degrees", "number", -3.0),
        ("none", "number", None),
        ("\u221220 \u00b0C", "number", -20.0),
        ("\u201320 \u00b0C", "number", -20.0),
        ("10\u201316 bar", "number", 10.0),
        ("1 200 kg", "number", 1200.0),
        ("1\u00a0234\u202f567,5", "number", 1234567.5),
        ("1'200", "number", 1200.0),
        ("1e-05", "number", 0.00001),
        ("1,5E+3 V", "number", 1500.0),
        ("2 x 10^-3 m", "number", 0.002),
        ("2 \u00b7 10\u207b\u00b3 m", "number", 0.002),
        ("1 2000", "number", None),
        ("1.2.3", "number", None),
        ("3/4 inch", "number", None),
        ("2026-05-01", "date", "2026-05-01"),
        (date(2026, 5, 1), "date", "2026-05-01"),
        ("May", "date", None),
        ("ja", "yes_no", True),
        ("no", "yes_no", False),
        ("maybe", "yes_no", None),
        ("S235JR", "text", "S235JR"),
    ],
)
def test_convert_follows_the_type_of_the_attribute(
    value: object, kind: str, expected: object
) -> None:
    assert convert(value, kind) == expected


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        ("16 bar", "bar", 16.0),
        ("16", "bar", 16.0),
        ("16 bar(g)", "bar", 16.0),
        ("16 bar at 20 \u00b0C", "bar", 16.0),
        ("100 kPa", "bar", 1.0),
        ("10-16 kPa", "bar", 0.1),
        ("100 KPA", "bar", 1.0),
        ("5 kW", "bar", None),
        ("5 kW", "W", 5000.0),
        ("5 kVA", "kW", None),
        ("68 \u00b0F", "\u00b0C", 20.0),
        ("20 \u00b0 C", "\u00b0C", 20.0),
        ("5 K", "\u00b0C", None),
        ("400 V AC", "V", 400.0),
        ("24 VDC", "V", 24.0),
        ("3 x 400 V", "V", None),
        ("36 m\u00b3/h", "l/s", 10.0),
        ("36 m3/h", "m\u00b3/h", 36.0),
        ("1200 1/min", "rpm", 1200.0),
        ("1200 min\u207b\u00b9", "1/min", 1200.0),
        ("12 N\u00b7m", "Nm", 12.0),
        ("58 dB(A)", "dB(A)", 58.0),
        ("3 crates", "pallets", None),
        ("3 crates", "crates", 3.0),
        ("5 kW", None, 5.0),
    ],
)
def test_a_number_gets_the_unit_of_its_attribute(
    value: str, unit: str | None, expected: float | None
) -> None:
    assert convert(value, "number", unit) == expected


def test_facts_have_typed_things_with_attributes_and_sources() -> None:
    facts = _build(
        (
            _chunk(),
            Extraction(
                entities=[
                    _entity("GB-7", "Equipment", max_pressure="16,5 bar"),
                    _entity("hall 7", "Room"),
                ],
                relations=[
                    _relation("GB-7", "LOCATED_IN", "hall 7", "GB-7 stands in hall 7")
                ],
            ),
        )
    )
    things = {thing.key: thing for thing in facts.things}
    assert things["Equipment:gb 7"].fields == {"max_pressure": 16.5}
    assert things["Equipment:gb 7"].labels == ("Equipment",)
    assert things["Place:hall 7"].labels == ("Place", "Room")
    (relation,) = facts.relations
    assert (relation.source, relation.rel_type, relation.target) == (
        "Equipment:gb 7",
        "LOCATED_IN",
        "Place:hall 7",
    )
    assert relation.sources == ["c0"]
    assert relation.quotes == ["GB-7 stands in hall 7"]
    assert {(m.chunk_id, m.key) for m in facts.mentions} == {
        ("c0", "Equipment:gb 7"),
        ("c0", "Place:hall 7"),
    }
    assert facts.left_out == []


def test_a_reversed_relation_is_turned_around() -> None:
    facts = _build(
        (
            _chunk(),
            Extraction(
                entities=[_entity("GB-7", "Equipment"), _entity("hall 7", "Room")],
                relations=[_relation("hall 7", "LOCATED_IN", "GB-7", "hall 7")],
            ),
        )
    )
    assert facts.relations[0].source == "Equipment:gb 7"


def test_a_part_belongs_to_its_machine() -> None:
    text = "The shaft of GB-7 and the shaft of GB-8."
    facts = _build(
        (
            _chunk(text),
            Extraction(
                entities=[
                    _entity("GB-8", "Equipment"),
                    _entity("shaft", "Component"),
                ],
                relations=[_relation("shaft", "PART_OF", "GB-8", "the shaft of GB-8")],
            ),
        ),
        (
            _chunk("The shaft is new.", 1),
            Extraction(entities=[_entity("shaft", "Component")]),
        ),
    )
    keys = {thing.key for thing in facts.things if thing.type == "Component"}
    assert keys == {"Component:gb 8/shaft", "Component:gb 7/shaft"}


def test_another_name_of_the_subject_leads_to_the_subject() -> None:
    facts = _build(
        (
            _chunk("The device stands in hall 7."),
            Extraction(
                entities=[_entity("hall 7", "Room")],
                relations=[
                    _relation("The device", "LOCATED_IN", "hall 7", "stands in hall 7")
                ],
            ),
        ),
        subject=Subject(name="GB-7", aliases=("the device",)),
    )
    assert facts.relations[0].source == "Equipment:gb 7"
    machine = next(t for t in facts.things if t.type == "Equipment")
    assert machine.name == "GB-7"


def test_what_is_left_out_is_reported_with_the_reason() -> None:
    facts = _build(
        (
            _chunk(),
            Extraction(
                entities=[
                    _entity("GB-7", "Equipment", max_pressure="high", colour="red"),
                    _entity("hall 7", "Room"),
                    _entity("S235JR", "Material"),
                    _entity("bar", "Other"),
                    _entity("pipe", "Component", quote="this is not in the text"),
                ],
                relations=[
                    _relation("hall 7", "MADE_OF", "S235JR", "S235JR"),
                    _relation("GB-7", "PART_OF", "GB-7", "GB-7"),
                    _relation("GB-7", "PAINTED_BY", "hall 7", "GB-7"),
                    _relation("GB-7", "MADE_OF", "gold", "GB-7"),
                ],
            ),
        )
    )
    assert facts.relations == []
    assert sorted(_reasons(facts)) == [
        "attribute that the ontology does not have",
        "quote that is not in the text",
        "relation of a thing with itself",
        "relation that the ontology does not allow",
        "relation that the ontology does not allow",
        "relation with an end that was not found",
        "type Other",
        "value that does not fit its attribute",
    ]
    assert all(item.chunk_id == "c0" for item in facts.left_out)


def test_the_same_fact_in_two_chunks_has_two_sources() -> None:
    extraction = Extraction(
        entities=[_entity("GB-7", "Equipment"), _entity("hall 7", "Room")],
        relations=[_relation("GB-7", "LOCATED_IN", "hall 7", "stands in hall 7")],
    )
    facts = _build((_chunk(), extraction), (_chunk(number=1), extraction))
    (relation,) = facts.relations
    assert relation.sources == ["c0", "c1"]
    assert len(facts.things) == 2
    assert len(facts.mentions) == 4


def test_a_quote_may_differ_in_spaces_and_line_breaks() -> None:
    facts = _build(
        (
            _chunk("GB-7\nstands   in\nhall 7."),
            Extraction(entities=[_entity("hall 7", "Room", quote="stands in hall 7")]),
        )
    )
    assert [t.name for t in facts.things] == ["hall 7"]


def test_a_document_about_many_machines_has_no_subject() -> None:
    subject = Subject(name="Machine list", aliases=("the device",), many=True)
    facts = _build(
        (
            _chunk("The device stands in hall 7. The shaft is new."),
            Extraction(
                entities=[_entity("hall 7", "Room"), _entity("shaft", "Component")],
                relations=[_relation("The device", "LOCATED_IN", "hall 7", "hall 7")],
            ),
        ),
        subject=subject,
    )
    assert facts.relations == []
    assert _reasons(facts) == ["relation with an end that was not found"]
    assert {t.key for t in facts.things} == {
        "Place:hall 7",
        "Component:machine list/shaft",
    }


def test_a_pattern_finds_names_without_the_model() -> None:
    spec = load_ontology(FILE)
    spec.types[2].pattern = r"\bS\d{3}[A-Z]{2}\b"
    facts = FactBuilder(spec).build([(_chunk(), Extraction())], Subject(name="GB-7"))
    (material,) = facts.things
    assert (material.name, material.type, material.method) == (
        "S235JR",
        "Material",
        "pattern",
    )


def test_the_key_uses_the_top_level_type() -> None:
    """A place that is once a room and once a storey stays one place."""
    spec = load_ontology(FILE)
    storey = spec.types[4].model_copy(update={"id": "t05b", "name": "Storey"})
    spec.types.append(storey)
    facts = FactBuilder(spec).build(
        [
            (_chunk(), Extraction(entities=[_entity("hall 7", "Room")])),
            (_chunk(number=1), Extraction(entities=[_entity("hall 7", "Storey")])),
        ],
        Subject(name="GB-7"),
    )
    (place,) = facts.things
    assert (place.key, place.type) == ("Place:hall 7", "Room")
    assert len(facts.mentions) == 2


def _with_subtypes() -> OntologyFile:
    """Return the ontology with a pump as a special machine and a shaft as a part."""
    spec = load_ontology(FILE)
    machine, part = spec.types[0], spec.types[1]
    own = {"key": None, "within": None, "attributes": []}
    pump = {"id": "t11", "name": "Pump", "parent": "Equipment"}
    shaft = {"id": "t12", "name": "Shaft", "parent": "Component"}
    spec.types += [
        machine.model_copy(update=own | pump),
        part.model_copy(update=own | shaft),
    ]
    return spec


def test_a_subtype_has_the_relations_owners_and_attributes_of_its_parent() -> None:
    text = "P-3 stands in hall 7. The shaft of P-3 is new. P-3 needs 16 bar."
    facts = FactBuilder(_with_subtypes()).build(
        [
            (
                _chunk(text),
                Extraction(
                    entities=[
                        _entity("P-3", "Pump", max_pressure="16 bar"),
                        _entity("hall 7", "Room"),
                        _entity("shaft", "Shaft"),
                    ],
                    relations=[
                        _relation("P-3", "LOCATED_IN", "hall 7", "P-3 stands in"),
                        _relation("P-3", "PART_OF", "shaft", "shaft of P-3"),
                    ],
                ),
            )
        ],
        Subject(name="Station", many=True),
    )
    assert facts.left_out == []
    assert {(r.source, r.rel_type, r.target) for r in facts.relations} == {
        ("Equipment:p 3", "LOCATED_IN", "Place:hall 7"),
        ("Component:p 3/shaft", "PART_OF", "Equipment:p 3"),
    }
    pump = next(t for t in facts.things if t.type == "Pump")
    assert pump.fields == {"max_pressure": 16.0}


def _with_attributes(*names: str) -> OntologyFile:
    """Return the ontology with further text attributes on a machine."""
    spec = load_ontology(FILE)
    spec.types[0].attributes += [Attribute(name=name, type="text") for name in names]
    return spec


def _values(spec: OntologyFile, *found: dict[str, str]) -> GraphFacts:
    """Read one chunk for each group of values of GB-7."""
    parts = [
        (_chunk(number=n), Extraction(entities=[_entity("GB-7", "Equipment", **v)]))
        for n, v in enumerate(found)
    ]
    return FactBuilder(spec).build(parts, Subject(name="GB-7"))


def test_a_text_value_inside_another_one_is_kept() -> None:
    facts = _values(
        _with_attributes("voltage"),
        {"voltage": "110 V"},
        {"voltage": "10 V"},
        {"voltage": "110 V"},
    )
    assert facts.things[0].fields == {"voltage": "110 V; 10 V"}


_STEPS = " ".join(f"{n}. Check part {n} of the pump." for n in range(1, 31))
_OTHER_STEPS = " ".join(f"{n}. Clean part {n} of the pump." for n in range(1, 31))


@pytest.mark.parametrize(
    ("texts", "stored"),
    [
        ([_STEPS, _STEPS], _STEPS),
        ([_STEPS, _OTHER_STEPS, _STEPS], f"{_STEPS}; {_OTHER_STEPS}"),
        (
            ["width 10; height 5", "width 10; height 7"],
            "width 10; height 5; width 10; height 7",
        ),
        (["open; closed; open", "open; closed; open"], "open; closed; open"),
        (["width 10; height 5", "height 5"], "width 10; height 5"),
    ],
    ids=["same long text", "two long texts", "equal parts", "repeated part", "part"],
)
def test_every_text_value_is_stored_as_a_whole(texts: list[str], stored: str) -> None:
    facts = _values(_with_attributes("remedy"), *({"remedy": t} for t in texts))
    assert facts.things[0].fields == {"remedy": stored}
    assert facts.left_out == []


@pytest.mark.parametrize(
    ("name", "first", "second", "kept"),
    [
        ("max_pressure", "16 bar", "10 bar", 16.0),
        ("tested_on", "2026-05-01", "2026-06-01", "2026-05-01"),
        ("outdoor", "yes", "no", True),
    ],
)
def test_a_second_value_is_reported_and_the_first_one_stays(
    name: str, first: str, second: str, kept: object
) -> None:
    facts = _values(load_ontology(FILE), {name: first}, {name: second}, {name: first})
    assert facts.things[0].fields == {name: kept}
    (item,) = facts.left_out
    assert item.reason == "another value than the one that is stored"
    assert item.item.startswith(f"GB-7: {name} = ")
    assert item.chunk_id == "c1"


def test_a_second_value_of_a_relation_is_reported_too() -> None:
    def read(quantity: str) -> Extraction:
        link = ExtractedRelation(
            source="shaft",
            target="GB-7",
            rel_type="PART_OF",
            quote="shaft of GB-7",
            attributes={"quantity": quantity},
        )
        return Extraction(
            entities=[_entity("GB-7", "Equipment"), _entity("shaft", "Component")],
            relations=[link],
        )

    facts = _build((_chunk(), read("2")), (_chunk(number=1), read("3")))
    assert facts.relations[0].fields == {"quantity": 2.0}
    assert _reasons(facts) == ["another value than the one that is stored"]


def test_a_relation_needs_a_name_at_both_ends() -> None:
    relation = ExtractedRelation(
        source="GB-7",
        source_type="Equipment",
        target="-",
        target_type="Room",
        rel_type="LOCATED_IN",
        quote="GB-7",
    )
    entities = [_entity("GB-7", "Equipment")]
    facts = _build((_chunk(), Extraction(entities=entities, relations=[relation])))
    assert [t.name for t in facts.things] == ["GB-7"]
    assert facts.relations == []
    assert _reasons(facts) == ["relation with an end without a name"]


def test_another_name_of_the_subject_may_have_a_subtype() -> None:
    entity = _entity("the device", "Pump")
    facts = FactBuilder(_with_subtypes()).build(
        [(_chunk("The device is new."), Extraction(entities=[entity]))],
        Subject(name="P-3", aliases=("the device",)),
    )
    assert [t.name for t in facts.things] == ["P-3"]


def test_an_almost_exact_quote_is_stored_with_the_words_of_the_text() -> None:
    found = Extraction(
        entities=[
            _entity("GB-7", "Equipment", "The machnie GB-7"),
            _entity("hall 7", "Room"),
        ],
        relations=[_relation("GB-7", "LOCATED_IN", "hall 7", "machine... in hall 7")],
    )
    facts = _build((_chunk(), found))
    assert facts.left_out == []
    (relation,) = facts.relations
    assert relation.quotes == ["machine GB-7 stands in hall 7"]
    assert "The machine GB-7" in [m.quote for m in facts.mentions]


@pytest.mark.parametrize(
    "found",
    [
        Extraction(entities=[_entity("sodium chlorite", "Material")]),
        Extraction(
            entities=[
                _entity(
                    "GB-7",
                    "Equipment",
                    "GB-7 is cleaned with sodium chlorite",
                    remedy="sodium chlorite",
                )
            ]
        ),
        Extraction(
            relations=[
                ExtractedRelation(
                    source="GB-7",
                    source_type="Equipment",
                    target="sodium chlorite",
                    target_type="Material",
                    rel_type="MADE_OF",
                    quote="GB-7 is cleaned with sodium chlorite",
                )
            ]
        ),
    ],
    ids=["name", "value", "end of a relation"],
)
def test_a_repaired_quote_does_not_prove_the_word_it_replaced(
    found: Extraction,
) -> None:
    text = "GB-7 is cleaned with sodium chloride."
    spec = _with_attributes("remedy")
    facts = FactBuilder(spec).build([(_chunk(text), found)], Subject(name="GB-7"))
    assert facts.things == []
    assert facts.relations == []
    assert _reasons(facts) == ["quote that is not in the text"]
