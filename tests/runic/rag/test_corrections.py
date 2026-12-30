"""Corrections by hand that stay in the graph after a new reading."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from runic.rag.core.config import RagSettings
from runic.rag.core.domain import (
    Block,
    Chunk,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    ParsedDocument,
)
from runic.rag.core.exceptions import CorrectionError
from runic.rag.corrections.schema import load_corrections
from runic.rag.facade import GraphRAG
from runic.rag.ontology.file import OntologyFile, load_ontology
from runic.rag.ontology.ontology import Ontology
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"

HALL = "GB-7 stands in hall 7."
OIL = "The guard of GB-7 is made of steel."
TWINS = "The fan of GB-8 is loud. Clean the fan of GB-7."
TEXTS = (HALL, OIL, TWINS)


def _thing(
    name: str, kind: str = "t01", within: str | None = None, **values: Any
) -> Any:
    thing = {"type": kind, "name": name, "attributes": values}
    return thing | ({"within": within} if within else {})


def _place(quote: str, document: str = "manual") -> dict[str, Any]:
    return {"document": document, "page": 1, "before": "", "quote": quote, "after": ""}


def _link(relation: str, start: Any, end: Any) -> dict[str, Any]:
    return {"relation": relation, "from": start, "to": end}


STANDS = _link("r02", _thing("GB-7"), _thing("hall 7", "t05"))


class _Reader:
    """An extractor whose answers a test can change between two readings."""

    def __init__(self) -> None:
        self.things: dict[str, ExtractedEntity] = {}
        self.links: list[ExtractedRelation] = []
        self.thing("GB-7", "Equipment")
        self.thing("GB-8", "Equipment")
        self.thing("hall 7", "Room")
        self.thing("steel", "Material")
        self.link("GB-7", "LOCATED_IN", "hall 7")

    def thing(self, name: str, kind: str, **values: Any) -> None:
        self.things[name] = ExtractedEntity(
            name=name, type=kind, quote=name, attributes=values
        )

    def link(self, start: str, relation: str, end: str) -> None:
        self.links.append(
            ExtractedRelation(source=start, target=end, rel_type=relation, quote=start)
        )

    def __call__(self, chunk: Chunk) -> Extraction:
        found = [t for name, t in self.things.items() if name in chunk.text]
        names = {t.name for t in found}
        links = [r for r in self.links if {r.source, r.target} <= names]
        return Extraction(entities=found, relations=links)


class _Project:
    """A graph with one manual, and the file with its corrections."""

    def __init__(
        self, driver: Any, folder: Path, spec: OntologyFile | None = None
    ) -> None:
        self.reader = _Reader()
        self.driver = driver
        self.path = folder / "corrections.jsonl"
        self.entries: list[dict[str, Any]] = []
        settings = RagSettings(
            embedding={"dim": 16, "api_key": "sk-test"},
            llm={"api_key": "sk-test"},
            cache_dir=str(folder / "cache"),
            **rag_connection(driver),
        )
        self.readings = 0
        self.extractor: Any = FakeExtractor(self.reader)
        self.rag = GraphRAG.with_defaults(
            driver,
            settings=settings,
            ontology=Ontology.from_spec(spec or load_ontology(FILE)),
            extractor=self.extractor,
            embedder=FakeEmbedder(16),
        )
        self.rag.bootstrap_schema()
        self.read()

    def read(self, *texts: str, source: str = "docs/manual.pdf") -> None:
        """Read the manual again as if it was new, without the cache."""
        self.readings += 1
        self.extractor.fingerprint = f"reading {self.readings}"
        self.rag.remove_document(source)
        self.ingest(*texts, source=source)

    def ingest(self, *texts: str, source: str = "docs/manual.pdf") -> None:
        """Ingest the manual, which changes nothing if it is not to be read again."""
        blocks = [
            Block(text=text, page=n, headings=(f"{n} Part",))
            for n, text in enumerate(texts or TEXTS, 1)
        ]
        self.rag.ingest_parsed(
            ParsedDocument(source=source, title="Station", blocks=blocks)
        )

    def correct(self, action: str = "", **entry: Any) -> Any:
        """Add an entry if one is given, and apply the whole file."""
        if action:
            number = f"c{len(self.entries) + 1:04}"
            self.entries.append(
                {"id": number, "action": action, "kind": "relation", **entry}
            )
        lines = [json.dumps(entry) for entry in self.entries]
        self.path.write_text("\n".join(lines), encoding="utf-8")
        return self.rag.apply_corrections(self.path)

    def rows(self, cypher: str) -> list[list[Any]]:
        return [list(row) for row in self.driver.execute(cypher, {}).rows]

    def links(self, relation: str) -> list[list[Any]]:
        return self.rows(
            f"MATCH (a:Entity)-[r:{relation}]->(b:Entity) "
            "RETURN a.name AS a, b.name AS b ORDER BY a, b"
        )

    def names(self, type_name: str) -> list[str]:
        return [
            n
            for (n,) in self.rows(
                f"MATCH (e:Entity {{type: '{type_name}'}}) RETURN e.name ORDER BY e.name"
            )
        ]


@pytest.fixture
def project(graph_driver: Any, tmp_path: Path) -> _Project:
    return _Project(graph_driver, tmp_path)


# ── The file ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        (['{"id": "c1", "action": "add"}'], "line 1.*new"),
        (['{"id": "c1", "action": "paint"}'], "line 1.*action"),
        (["{"], "line 1"),
        (['{"id": "c1", "action": "withdraw", "withdraws": "c7"}'], "c7"),
        (
            [json.dumps({"id": "c1", "action": "remove", "old": STANDS})] * 2,
            "c1.*twice",
        ),
    ],
)
def test_a_wrong_entry_is_named(tmp_path: Path, lines: list[str], message: str) -> None:
    path = tmp_path / "corrections.jsonl"
    path.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(CorrectionError, match=message):
        load_corrections(path)


# ── Add, change, remove, confirm ────────────────────────────────────────────


@pytest.mark.integration
def test_an_added_relation_is_there_once_after_each_reading(project: _Project) -> None:
    guard = _thing("guard", "t02", within="GB-7")
    new = _link("r03", guard, _thing("steel", "t03"))
    report = project.correct("add", new=new, source=_place("made of steel"))
    assert (report.applied, report.questions, report.left_out) == (1, [], [])
    for _ in range(2):
        project.correct()
        assert project.links("MADE_OF") == [["guard", "steel"]]
        project.read()
    project.correct()
    ((documents, method, chunks),) = project.rows(
        "MATCH (:Entity {type: 'Component'})-[r:MADE_OF]->() RETURN r.documents, r.method, size(r.sources)"
    )
    assert (documents, method, chunks) == (["docs/manual.pdf"], "person", 1)
    assert project.rag.find_gaps() == {}


@pytest.mark.integration
def test_a_removed_relation_stays_away_after_a_new_reading(project: _Project) -> None:
    project.correct("remove", old=STANDS, source=_place(HALL))
    assert project.links("LOCATED_IN") == []
    project.read()
    assert project.links("LOCATED_IN") == [["GB-7", "hall 7"]]
    project.correct()
    assert project.links("LOCATED_IN") == []


@pytest.mark.integration
@pytest.mark.parametrize("name", ["docs/manual.pdf", "manual.pdf", "manual", "Station"])
def test_a_document_is_named_by_path_file_or_title(
    project: _Project, name: str
) -> None:
    project.correct("remove", old=STANDS, source=_place("GB-7", name))
    assert project.links("LOCATED_IN") == []


@pytest.mark.integration
def test_the_value_of_a_person_wins_and_a_third_value_is_a_question(
    project: _Project,
) -> None:
    project.reader.thing("GB-7", "Equipment", max_pressure="16 bar")
    project.read()
    change = {
        "kind": "thing",
        "old": _thing("GB-7", max_pressure=16),
        "new": _thing("GB-7", max_pressure=10),
        "source": _place(HALL),
    }
    pressure = "MATCH (e:Entity {name: 'GB-7'}) RETURN e.max_pressure, e.review"
    assert project.correct("change", **change).questions == []
    assert project.rows(pressure) == [[10.0, "confirmed"]]

    project.read()
    assert project.correct().questions == []
    assert project.rows(pressure) == [[10.0, "confirmed"]]

    project.reader.thing("GB-7", "Equipment", max_pressure="25 bar")
    project.read()
    (question,) = project.correct().questions
    assert (question.correction, "25" in question.item) == ("c0001", True)
    assert project.rows(pressure) == [[10.0, "confirmed"]]


@pytest.mark.integration
def test_a_new_name_and_type_keep_the_text_and_the_relations(project: _Project) -> None:
    project.correct(
        "change",
        kind="thing",
        old=_thing("hall 7", "t05"),
        new=_thing("hall seven", "t05"),
        source=_place(HALL),
    )
    for _ in range(2):
        assert project.names("Room") == ["hall seven"]
        assert project.links("LOCATED_IN") == [["GB-7", "hall seven"]]
        assert project.rag.find_gaps() == {}
        project.read()
        project.correct()


@pytest.mark.integration
def test_a_change_of_type_drops_what_the_ontology_does_not_allow(
    project: _Project,
) -> None:
    report = project.correct(
        "change",
        kind="thing",
        old=_thing("hall 7", "t05"),
        new=_thing("hall 7", "t03"),
        source=_place(HALL),
    )
    assert project.names("Room") == []
    assert project.names("Material") == ["hall 7", "steel"]
    assert [item.reason for item in report.left_out] == [
        "relation that the ontology does not allow"
    ]


@pytest.mark.integration
def test_a_confirmed_fact_is_written_even_if_no_reading_finds_it(
    project: _Project,
) -> None:
    project.correct("confirm", new=STANDS, source=_place(HALL))
    project.reader.links.clear()
    project.read()
    project.correct()
    assert project.rows(
        "MATCH ()-[r:LOCATED_IN]->() RETURN r.review, size(r.sources)"
    ) == [["confirmed", 1]]


# ── Finding a fact again ────────────────────────────────────────────────────


@pytest.mark.integration
def test_another_type_at_the_same_place_is_the_same_fact(project: _Project) -> None:
    project.reader.thing("guard", "Material")
    project.read()
    assert "guard" in project.names("Material")
    guard = _thing("guard", "t02", within="GB-7")
    project.correct("confirm", kind="thing", new=guard, source=_place(OIL))
    assert project.names("Material") == ["steel"]
    assert project.names("Component") == ["guard"]


@pytest.mark.integration
def test_an_added_thing_does_not_replace_another_of_the_same_name(
    project: _Project,
) -> None:
    project.reader.thing("guard", "Material")
    project.read()
    guard = _thing("guard", "t02", within="GB-7")
    report = project.correct("add", kind="thing", new=guard, source=_place(OIL))
    assert [q.item for q in report.questions] == ["guard"]
    assert project.names("Material") == ["guard", "steel"]
    assert project.names("Component") == ["guard"]


@pytest.mark.integration
def test_a_relation_with_other_types_at_the_same_place_is_the_same_fact(
    project: _Project,
) -> None:
    project.reader.thing("guard", "Equipment")
    project.reader.link("guard", "MADE_OF", "steel")
    project.read()
    guard = _thing("guard", "t02", within="GB-7")
    new = _link("r03", guard, _thing("steel", "t03"))
    project.correct("confirm", new=new, source=_place("made of steel"))
    assert project.links("MADE_OF") == [["guard", "steel"]]
    assert "guard" not in project.names("Equipment")


@pytest.mark.integration
def test_a_similar_fact_is_held_back_until_a_person_decides(project: _Project) -> None:
    text = "GB-7 stands in hall 7 b."
    project.correct("remove", old=STANDS, source=_place("GB-7 stands in hall 7"))
    project.reader.thing("hall 7 b", "Room")
    del project.reader.things["hall 7"]
    project.reader.links.clear()
    project.reader.link("GB-7", "LOCATED_IN", "hall 7 b")
    project.read(text, OIL)
    (question,) = project.correct().questions
    assert "hall 7 b" in question.item
    assert project.links("LOCATED_IN") == []

    similar = _link("r02", _thing("GB-7"), _thing("hall 7 b", "t05"))
    report = project.correct("confirm", new=similar, source=_place(text))
    assert report.questions == []
    assert project.links("LOCATED_IN") == [["GB-7", "hall 7 b"]]


@pytest.mark.integration
def test_a_thing_that_is_like_a_removed_one_is_held_back(project: _Project) -> None:
    steel = _thing("steel", "t03")
    project.correct("remove", old=steel, source=_place("made of steel"))
    assert project.names("Material") == []

    del project.reader.things["steel"]
    project.reader.thing("steels", "Material")
    project.reader.thing("brass", "Material")
    text = "The guard of GB-7 is made of steels and brass."
    project.read(HALL, text)
    (question,) = project.correct().questions
    assert question.item == "steels"
    assert project.names("Material") == ["brass"]

    report = project.correct("add", new=_thing("steels", "t03"), source=_place(text))
    assert report.questions == []
    assert project.names("Material") == ["brass", "steels"]


@pytest.mark.integration
def test_a_second_run_does_not_take_another_fact_for_the_removed_one(
    project: _Project,
) -> None:
    project.reader.thing("hall 8", "Room")
    project.reader.link("GB-7", "LOCATED_IN", "hall 8")
    text = "GB-7 stands in hall 7 and in hall 8."
    project.read(text)
    project.correct("remove", old=STANDS, source=_place(text))
    report = project.correct()
    assert report.questions == []
    assert project.links("LOCATED_IN") == [["GB-7", "hall 8"]]


@pytest.mark.integration
def test_a_fact_whose_text_is_gone_becomes_a_question(project: _Project) -> None:
    guard = _thing("guard", "t02", within="GB-7")
    new = _link("r03", guard, _thing("steel", "t03"))
    project.correct("add", new=new, source=_place("made of steel"))
    project.read(HALL)
    report = project.correct()
    assert [q.reason for q in report.questions] == [
        "the quote is not in the document any more"
    ]
    assert project.links("MADE_OF") == []
    assert project.names("Component") == []


@pytest.mark.integration
def test_what_a_customer_said_needs_no_source_and_survives_the_document(
    project: _Project,
) -> None:
    project.correct("add", kind="thing", new=_thing("GB-9", outdoor="yes"))
    project.rag.remove_document("docs/manual.pdf")
    assert project.names("Equipment") == ["GB-9"]
    assert project.rag.find_gaps() == {}


@pytest.mark.integration
def test_what_the_ontology_does_not_have_is_reported(project: _Project) -> None:
    project.correct("add", kind="thing", new=_thing("GB-9", "t99"))
    project.correct("add", new=_link("r04", _thing("GB-7"), _thing("hall 7", "t05")))
    report = project.correct(
        "add", new=_link("r02", _thing("steel", "t03"), _thing("hall 7", "t05"))
    )
    assert [item.reason for item in report.left_out] == [
        "type or relation that the ontology does not have",
        "type or relation that the ontology does not have",
        "relation that the ontology does not allow",
    ]
    assert report.applied == 0


# ── Merge, keep apart, withdraw ─────────────────────────────────────────────


@pytest.fixture
def twins(project: _Project) -> _Project:
    """The fan of GB-7 and the fan of GB-8, which are two things."""
    project.reader.thing("fan", "Component")
    project.reader.link("fan", "PART_OF", "GB-8")
    project.reader.link("fan", "MADE_OF", "steel")
    project.read(TWINS, "The fan of GB-7 is made of steel.")
    project.correct(
        "add",
        new=_link("r01", _thing("fan", "t02", within="GB-7"), _thing("GB-7")),
        source=_place("Clean the fan of GB-7"),
    )
    assert project.names("Component") == ["fan", "fan", "fan"]
    return project


FANS = [
    _thing("fan", "t02", within="GB-8") | {"source": _place("The fan of GB-8 is loud")},
    _thing("fan", "t02", within="Station") | {"source": _place("made of steel")},
]


@pytest.mark.integration
def test_two_joined_things_are_one_with_the_sources_of_both(twins: _Project) -> None:
    twins.correct("merge", kind="thing", old=FANS, new=FANS[0])
    for _ in range(2):
        fans = twins.rows(
            "MATCH (e:Entity {type: 'Component'})<-[:MENTIONS]-(c:Chunk) "
            "RETURN e.canonical_key, count(c) ORDER BY e.canonical_key"
        )
        assert fans == [["Component:gb 7/fan", 1], ["Component:gb 8/fan", 2]]
        assert twins.links("MADE_OF") == [["fan", "steel"]]
        assert twins.links("PART_OF") == [["fan", "GB-7"], ["fan", "GB-8"]]
        twins.read(TWINS, "The fan of GB-7 is made of steel.")
        twins.correct()


@pytest.mark.integration
def test_a_withdrawn_entry_leaves_no_trace_after_a_new_reading(twins: _Project) -> None:
    twins.correct("merge", kind="thing", old=FANS, new=FANS[0])
    twins.correct("withdraw", withdraws="c0001")
    report = twins.correct("withdraw", withdraws="c0002")
    assert report.read_again == ["docs/manual.pdf"]
    twins.rag.ingest_parsed(
        ParsedDocument(
            source="docs/manual.pdf",
            title="Station",
            blocks=[
                Block(text=text, page=n, headings=(f"{n} Part",))
                for n, text in enumerate(
                    (TWINS, "The fan of GB-7 is made of steel."), 1
                )
            ],
        )
    )
    twins.correct()
    keys = twins.rows(
        "MATCH (e:Entity {type: 'Component'}) RETURN e.canonical_key ORDER BY e.canonical_key"
    )
    assert keys == [["Component:gb 8/fan"], ["Component:station/fan"]]


@pytest.mark.integration
def test_withdrawing_names_the_documents_to_read_again(project: _Project) -> None:
    project.correct("remove", old=STANDS, source=_place(HALL))
    report = project.correct("withdraw", withdraws="c0001")
    assert report.read_again == ["docs/manual.pdf"]
    blocks = [
        Block(text=text, page=n, headings=(f"{n} Part",))
        for n, text in enumerate(TEXTS, 1)
    ]
    project.rag.ingest_parsed(
        ParsedDocument(source="docs/manual.pdf", title="Station", blocks=blocks)
    )
    assert project.links("LOCATED_IN") == [["GB-7", "hall 7"]]


@pytest.mark.integration
def test_keeping_two_things_apart_changes_nothing(twins: _Project) -> None:
    report = twins.correct("keep_apart", kind="thing", old=FANS, new=None)
    assert report.applied == 2
    assert twins.names("Component") == ["fan", "fan", "fan"]


@pytest.mark.integration
def test_the_same_file_twice_changes_nothing(
    twins: _Project, snapshot: Callable[[], Any]
) -> None:
    twins.correct("merge", kind="thing", old=FANS, new=FANS[0])
    twins.correct("remove", old=STANDS, source=_place("GB-7"))
    before = snapshot()
    twins.correct()
    assert snapshot() == before


@pytest.fixture
def snapshot(graph_driver: Any) -> Callable[[], Any]:
    def take() -> Any:
        rows = [
            graph_driver.execute(cypher, {}).rows
            for cypher in (
                "MATCH (e:Entity) RETURN e.canonical_key, e.name, labels(e), e.review, "
                "e.corrections ORDER BY e.canonical_key",
                "MATCH (a:Entity)-[r]->(b:Entity) RETURN a.canonical_key AS a, type(r), "
                "b.canonical_key AS b, r.sources, r.quotes, r.corrections "
                "ORDER BY a, type(r), b",
                "MATCH (c:Chunk)-[m:MENTIONS]->(e:Entity) RETURN c.id, "
                "e.canonical_key, m.quote ORDER BY c.id, e.canonical_key",
            )
        ]
        return [[list(row) for row in part] for part in rows]

    return take


# ── What a withdrawal leaves behind ─────────────────────────────────────────

PRESSURE = "MATCH (e:Entity {name: 'GB-7'}) RETURN e.max_pressure, e.review"
LIST = "docs/list.pdf"


@pytest.mark.integration
def test_withdrawing_a_merge_names_documents_that_were_read_later(
    project: _Project,
) -> None:
    project.reader.thing("GB-007", "Equipment")
    project.read(HALL, "GB-007 is loud.")
    old = [
        _thing("GB-7") | {"source": _place(HALL)},
        _thing("GB-007") | {"source": _place("GB-007 is loud")},
    ]
    project.correct("merge", kind="thing", old=old, new=old[0])
    project.read("GB-7 is new.", source=LIST)
    project.correct()
    report = project.correct("withdraw", withdraws="c0001")
    assert report.read_again == [LIST, "docs/manual.pdf"]
    project.ingest("GB-7 is new.", source=LIST)
    project.ingest(HALL, "GB-007 is loud.")
    assert project.names("Equipment") == ["GB-007", "GB-7"]


@pytest.mark.integration
def test_withdrawing_a_new_name_names_the_documents_that_had_it_before(
    project: _Project,
) -> None:
    project.reader.thing("GB-07", "Equipment")
    project.read("GB-07 is loud.")
    project.read("GB-7 is new.", source=LIST)
    project.correct(
        "change",
        kind="thing",
        old=_thing("GB-07"),
        new=_thing("GB-7"),
        source=_place("GB-07 is loud"),
    )
    report = project.correct("withdraw", withdraws="c0001")
    assert report.read_again == [LIST, "docs/manual.pdf"]


@pytest.mark.integration
def test_a_withdrawn_relation_is_gone(project: _Project) -> None:
    wrong = _link("r02", _thing("GB-8"), _thing("hall 7", "t05"))
    project.correct("add", new=wrong, source=_place("The fan of GB-8 is loud"))
    assert project.links("LOCATED_IN") == [["GB-7", "hall 7"], ["GB-8", "hall 7"]]
    report = project.correct("withdraw", withdraws="c0001")
    assert report.read_again == ["docs/manual.pdf"]
    assert project.links("LOCATED_IN") == [["GB-7", "hall 7"]]
    project.ingest()
    assert project.links("LOCATED_IN") == [["GB-7", "hall 7"]]
    ends = project.rows("MATCH (e:Entity) RETURN DISTINCT e.review")
    assert ends == [["open"]]


@pytest.mark.integration
def test_a_withdrawn_confirmation_gives_back_what_the_document_says(
    project: _Project,
) -> None:
    project.reader.thing("GB-7", "Equipment", max_pressure="16 bar")
    project.read()
    project.correct(
        "confirm",
        kind="thing",
        new=_thing("GB-7", max_pressure=99),
        source=_place(HALL),
    )
    project.correct("confirm", new=STANDS, source=_place(HALL))
    assert project.rows(PRESSURE) == [[99.0, "confirmed"]]
    project.correct("withdraw", withdraws="c0002")
    report = project.correct("withdraw", withdraws="c0001")
    assert report.read_again == ["docs/manual.pdf"]
    project.ingest()
    assert project.rows(PRESSURE) == [[16.0, "open"]]
    assert project.rows("MATCH ()-[r:LOCATED_IN]->() RETURN r.review") == [["open"]]


@pytest.mark.integration
def test_an_entry_that_no_longer_fits_supports_nothing(
    project: _Project, graph_driver: Any, tmp_path: Path
) -> None:
    """A value goes with its quote, and a relation with its type in the ontology."""
    project.read("GB-7 is new.", source=LIST)
    project.correct(
        "confirm",
        kind="thing",
        new=_thing("GB-7", max_pressure=99),
        source=_place(HALL),
    )
    guard = _thing("guard", "t02", within="GB-7")
    project.correct(
        "add", new=_link("r03", guard, _thing("steel", "t03")), source=_place(OIL)
    )
    project.read("GB-7 was moved.", OIL)
    project.correct()
    assert project.rows(PRESSURE) == [[None, "open"]]
    assert project.links("MADE_OF") == [["guard", "steel"]]

    spec = load_ontology(FILE)
    spec.relations[2] = spec.relations[2].model_copy(update={"status": "rejected"})
    changed = _Project(graph_driver, tmp_path, spec)
    changed.entries = project.entries
    changed.correct()
    assert changed.links("MADE_OF") == []


@pytest.mark.integration
def test_a_confirmed_value_stays_without_its_document(project: _Project) -> None:
    project.reader.thing("GB-7", "Equipment", max_pressure="16 bar")
    project.read()
    project.correct("confirm", kind="thing", new=_thing("GB-7", max_pressure=16))
    project.rag.remove_document("docs/manual.pdf")
    assert project.rows(PRESSURE) == [[16.0, "confirmed"]]


# ── Changes that cannot be made, and changed types ──────────────────────────


@pytest.mark.integration
@pytest.mark.parametrize(
    ("new", "reason"),
    [
        (
            _link("r02", _thing("GB-7"), _thing("GB-8")),
            "relation that the ontology does not allow",
        ),
        (
            STANDS | {"attributes": {"colour": "red"}},
            "value that does not fit its attribute",
        ),
    ],
)
def test_a_change_that_is_not_possible_keeps_the_old_relation(
    project: _Project, new: Any, reason: str
) -> None:
    report = project.correct("change", old=STANDS, new=new, source=_place(HALL))
    assert (report.applied, [i.reason for i in report.left_out]) == (0, [reason])
    assert project.links("LOCATED_IN") == [["GB-7", "hall 7"]]


@pytest.fixture
def special(graph_driver: Any, tmp_path: Path) -> _Project:
    """A project whose ontology has special machines and a second kind of place."""
    spec = load_ontology(FILE)
    pump = {"id": "t11", "name": "Pump", "parent": "Equipment", "key": None}
    spec.types += [
        spec.types[4].model_copy(update={"id": "t10", "name": "Storey"}),
        spec.types[0].model_copy(update=pump | {"attributes": []}),
    ]
    return _Project(graph_driver, tmp_path, spec)


@pytest.mark.integration
@pytest.mark.requires_multi_label
def test_a_corrected_type_replaces_the_label_of_the_old_one(special: _Project) -> None:
    labels = "MATCH (e:Entity {name: 'hall 7'}) RETURN labels(e), e.type"
    special.correct(
        "change",
        kind="thing",
        old=_thing("hall 7", "t05"),
        new=_thing("hall 7", "t10"),
        source=_place(HALL),
    )
    for _ in range(2):
        ((found, kind),) = special.rows(labels)
        assert (sorted(found), kind) == (["Entity", "Place", "Storey"], "Storey")
        special.read()
        special.correct()


@pytest.mark.integration
def test_a_correction_uses_the_units_and_the_types_above(special: _Project) -> None:
    pump = _thing("P-9", "t11", max_pressure="100 kPa")
    special.correct("add", kind="thing", new=pump)
    report = special.correct(
        "add", new=_link("r02", _thing("P-9", "t11"), _thing("hall 7", "t05"))
    )
    assert (report.applied, report.left_out) == (2, [])
    assert special.rows(
        "MATCH (e:Entity {type: 'Pump'}) RETURN e.name, e.max_pressure"
    ) == [["P-9", 1.0]]
    assert ["P-9", "hall 7"] in special.links("LOCATED_IN")


def test_a_quote_may_hold_any_line_separator(tmp_path: Path) -> None:
    path = tmp_path / "corrections.jsonl"
    quote = "one\u2028two\u2029three\u0085four"
    entry = {"id": "c1", "action": "remove", "old": STANDS, "source": _place(quote)}
    lines = [json.dumps(entry | {"id": f"c{n}"}, ensure_ascii=False) for n in (1, 2)]
    path.write_text("\n".join([*lines, ""]), encoding="utf-8")
    first, second = load_corrections(path)
    assert (first.source and first.source.quote, second.id) == (quote, "c2")
