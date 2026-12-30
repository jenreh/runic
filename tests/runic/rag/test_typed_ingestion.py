"""Ingestion with an ontology file, against a real graph and without any network."""

from __future__ import annotations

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
    Subject,
)
from runic.rag.documents.chunking import BlockChunker
from runic.rag.extraction.resolution import TwoStageResolver
from runic.rag.graph.store import GraphStore
from runic.rag.ingestion.service import IngestionService
from runic.rag.ontology.file import Attribute, OntologyFile, load_ontology
from runic.rag.ontology.ontology import Ontology
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

pytestmark = pytest.mark.integration

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"

_NAMES = {
    "GB-7": "Equipment",
    "GB-8": "Equipment",
    "hall 7": "Room",
    "shaft": "Component",
    "S235JR": "Material",
}
_LINKS = [
    ("GB-7", "LOCATED_IN", "hall 7"),
    ("GB-8", "LOCATED_IN", "hall 7"),
    ("shaft", "PART_OF", "GB-7"),
    ("shaft", "MADE_OF", "S235JR"),
]


def _read(chunk: Chunk) -> Extraction:
    """Find every known name and link in the text of the chunk."""
    names = {name for name in _NAMES if name in chunk.text}
    pressure = {"max_pressure": "16 bar"} if "16 bar" in chunk.text else {}
    return Extraction(
        entities=[
            ExtractedEntity(
                name=name,
                type=_NAMES[name],
                quote=name,
                attributes=pressure if name == "GB-7" else {},
            )
            for name in sorted(names)
        ],
        relations=[
            ExtractedRelation(source=a, target=b, rel_type=rel, quote=a)
            for a, rel, b in _LINKS
            if a in names and b in names
        ],
    )


@pytest.fixture
def service(
    graph_driver: Any, tmp_path: Path
) -> Callable[..., tuple[IngestionService, GraphStore]]:
    def build(
        read: Callable[[Chunk], Extraction] = _read, spec: OntologyFile | None = None
    ) -> Any:
        settings = RagSettings(
            embedding={"dim": 16, "api_key": "sk-test"},
            llm={"api_key": "sk-test"},
            cache_dir=str(tmp_path),
            **rag_connection(graph_driver),
        )
        ontology = Ontology.from_spec(spec or load_ontology(FILE))
        store = GraphStore(
            graph_driver,
            settings,
            schema_models=ontology.schema_models(),
            typed_relations=True,
        )
        store.bootstrap_schema()
        ingestion = IngestionService(
            store,
            BlockChunker(size=400),
            FakeExtractor(read),
            FakeEmbedder(16),
            TwoStageResolver(settings),
            settings=settings,
            ontology=ontology,
        )
        return ingestion, store

    return build


def _document(*texts: str, source: str = "gb7.pdf", **more: Any) -> ParsedDocument:
    blocks = [
        Block(text=t, page=n + 1, headings=("1 Setup",)) for n, t in enumerate(texts)
    ]
    return ParsedDocument(source=source, title="GB-7", blocks=blocks, **more)


def _rows(store: GraphStore, cypher: str) -> list[list[Any]]:
    return [list(row) for row in store._driver.execute(cypher, {}).rows]  # noqa: SLF001


@pytest.mark.requires_multi_label
def test_things_get_labels_and_attributes_and_relations_their_own_type(
    service: Any,
) -> None:
    ingestion, store = service()
    report = ingestion.ingest_parsed(
        _document(
            "GB-7 stands in hall 7 and needs 16 bar.", "The shaft of GB-7 is new."
        )
    )
    assert (report.chunks, report.entities, report.relations) == (2, 3, 2)
    assert _rows(
        store, "MATCH (e:Equipment) RETURN e.name, e.max_pressure, e.method, e.review"
    ) == [["GB-7", 16.0, "model", "open"]]
    assert _rows(store, "MATCH (e:Entity:Place:Room) RETURN e.name") == [["hall 7"]]
    ((sources, documents, version),) = _rows(
        store,
        "MATCH (:Equipment)-[r:LOCATED_IN]->(:Room) "
        "RETURN r.sources, r.documents, r.ontology_version",
    )
    assert len(sources) == 1
    assert (documents, version) == (["gb7.pdf"], "0.1.0")


def test_every_thing_leads_to_its_text_and_from_there_to_the_document(
    service: Any,
) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7."))
    assert _rows(
        store,
        "MATCH (e:Entity {type: 'Room'})<-[m:MENTIONS]-(c:Chunk)<-[:HAS_CHUNK]-(s:ContentSection)"
        "<-[:HAS_SECTION]-(d:ContentDocument) "
        "RETURN m.quote, c.page, c.section_path, d.source",
    ) == [["hall 7", 1, "1 Setup", "gb7.pdf"]]


def test_a_second_ingestion_changes_nothing(service: Any) -> None:
    ingestion, store = service()
    document = _document("GB-7 stands in hall 7.", "The shaft of GB-7 is new.")
    first = ingestion.ingest_parsed(document)
    count = "MATCH (n) OPTIONAL MATCH (n)-[r]->() RETURN count(DISTINCT n), count(r)"
    before = _rows(store, count)
    created = _rows(store, "MATCH (e:Entity {type: 'Room'}) RETURN e.created_at")
    assert ingestion.ingest_parsed(document) == first
    assert _rows(store, count) == before
    assert (
        _rows(store, "MATCH (e:Entity {type: 'Room'}) RETURN e.created_at") == created
    )
    assert _rows(store, "MATCH ()-[r:LOCATED_IN]->() RETURN size(r.sources)") == [[1]]


def test_a_new_version_of_a_document_replaces_the_old_one(service: Any) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7.", "The shaft of GB-7."))
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7."))
    assert _rows(store, "MATCH (e:Entity) RETURN e.name ORDER BY e.name") == [
        ["GB-7"],
        ["hall 7"],
    ]
    assert _rows(store, "MATCH (c:Chunk) RETURN count(c)") == [[1]]


def test_two_documents_support_one_fact_until_both_are_gone(service: Any) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7."))
    ingestion.ingest_parsed(_document("GB-7 is in hall 7.", source="list.pdf"))
    size = "MATCH ()-[r:LOCATED_IN]->() RETURN size(r.sources), size(r.quotes)"
    assert _rows(store, size) == [[2, 2]]
    assert ingestion.remove_document("gb7.pdf") == 1
    assert _rows(store, size) == [[1, 1]]
    ingestion.remove_document("list.pdf")
    assert _rows(store, "MATCH (n) RETURN count(n)") == [[0]]


def test_metadata_goes_to_the_document_and_its_chunks(service: Any) -> None:
    ingestion, store = service()
    metadata = {"customer": "Acme", "valid_from": "2026-05-01", "colour": "red"}
    report = ingestion.ingest_parsed(_document("GB-7", metadata=metadata))
    assert _rows(
        store, "MATCH (d:ContentDocument) RETURN d.customer, d.valid_from, d.colour"
    ) == [["Acme", "2026-05-01", None]]
    assert _rows(store, "MATCH (c:Chunk) RETURN c.customer") == [["Acme"]]
    assert [item.item for item in report.left_out] == ["colour = red"]


def test_new_metadata_alone_is_written_too(service: Any) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(_document("GB-7", metadata={"customer": "Acme"}))
    ingestion.ingest_parsed(_document("GB-7", metadata={"customer": "Bolt"}))
    assert _rows(store, "MATCH (c:Chunk) RETURN c.customer") == [["Bolt"]]


def test_the_subject_names_the_chunks(service: Any) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(
        _document("The shaft is new."), subject=Subject(name="GB-9")
    )
    assert _rows(store, "MATCH (c:Chunk) RETURN c.title") == [["GB-9"]]
    assert _rows(
        store, "MATCH (e:Entity {type: 'Component'}) RETURN e.canonical_key"
    ) == [["Component:gb 9/shaft"]]


def test_relations_are_followed_in_both_directions(service: Any) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(_document("GB-7 and GB-8 stand in hall 7."))
    entities, relations = store.expand(["Place:hall 7"], max_hops=1)
    assert {e.name for e in entities} == {"hall 7", "GB-7", "GB-8"}
    assert {(r.source_name, r.rel_type, r.target_name) for r in relations} == {
        ("GB-7", "LOCATED_IN", "hall 7"),
        ("GB-8", "LOCATED_IN", "hall 7"),
    }
    two_steps, _ = store.expand(["Equipment:gb 7"], max_hops=2)
    assert "GB-8" in {e.name for e in two_steps}


def test_the_facts_of_a_chunk_have_names_and_documents(service: Any) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7.", "Nothing here."))
    first, second = (
        row[0] for row in _rows(store, "MATCH (c:Chunk) RETURN c.id ORDER BY c.seq")
    )
    (fact,) = store.facts_of_chunks([first], limit=10)
    assert (fact.source_name, fact.rel_type, fact.target_name, fact.documents) == (
        "GB-7",
        "LOCATED_IN",
        "hall 7",
        ["gb7.pdf"],
    )
    assert store.facts_of_chunks([second], limit=10) == []


def test_text_of_the_model_never_becomes_a_label_or_a_relation(service: Any) -> None:
    def attack(chunk: Chunk) -> Extraction:
        return Extraction(
            entities=[
                ExtractedEntity(name="GB-7", type="X`) DETACH DELETE (n"),
                ExtractedEntity(name="GB-7", type="Equipment"),
            ],
            relations=[
                ExtractedRelation(
                    source="GB-7", target="GB-7", rel_type="A]->() DELETE n"
                )
            ],
        )

    ingestion, store = service(attack)
    report = ingestion.ingest_parsed(_document("GB-7"))
    assert _rows(store, "MATCH (e:Entity) RETURN e.name, e.type") == [
        ["GB-7", "Equipment"]
    ]
    assert len(report.left_out) == 2


def test_the_report_gives_a_random_sample_to_compare_with_the_document(
    service: Any,
) -> None:
    ingestion, _ = service()
    report = ingestion.ingest_parsed(_document("GB-7 stands in hall 7. It has 16 bar."))
    facts = {str(fact) for fact in report.facts}
    assert "GB-7 LOCATED_IN hall 7 (gb7.pdf, page 1): GB-7" in facts
    assert "GB-7: max_pressure = 16.0 (gb7.pdf, page 1): GB-7" in facts
    assert len(report.sample(2)) == 2
    assert report.sample(2, seed=1) == report.sample(2, seed=1)
    assert len(report.sample(1000)) == len(report.facts)


def test_a_graph_after_an_ingestion_has_no_gaps(service: Any) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7.", "The shaft of GB-7."))
    assert store.find_gaps() == {}


@pytest.mark.parametrize(
    ("damage", "gap"),
    [
        ("MATCH ()-[m:MENTIONS]->() DELETE m", "things that lead to no chunk"),
        (
            "MATCH (:Entity)-[r]->(:Entity) SET r.sources = []",
            "relations without a source",
        ),
        (
            "MATCH (:Entity)-[r]->(:Entity) SET r.sources = ['gone']",
            "relations that lead to a missing chunk",
        ),
        (
            "MATCH (c:Chunk) SET c.embedding = NULL",
            "chunks without an embedding",
        ),
        (
            "MATCH ()-[h:HAS_CHUNK]->() DELETE h",
            "chunks without a document",
        ),
        (
            "MATCH ()-[n:NEXT_CHUNK]->() DELETE n",
            "chunks without the one before",
        ),
        (
            "MATCH ()-[h:HAS_ELEMENT]->() DELETE h",
            "elements without a section or a document",
        ),
        (
            "MATCH (:ContentElement)-[h:HAS_CHUNK]->() DELETE h",
            "elements without a chunk",
        ),
    ],
)
def test_a_gap_is_found(service: Any, damage: str, gap: str) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7.", "The shaft of GB-7."))
    store._driver.execute(damage, {})  # noqa: SLF001
    assert store.find_gaps().get(gap, 0) > 0


def test_a_figure_without_a_text_is_no_gap(service: Any) -> None:
    ingestion, store = service()
    figure = Block(text="", kind="figure", headings=("1 Setup",), page=1)
    document = _document("GB-7 stands in hall 7.")
    ingestion.ingest_parsed(
        document.model_copy(update={"blocks": [*document.blocks, figure]})
    )
    assert store.find_gaps() == {}
    store._driver.execute(  # noqa: SLF001
        "MATCH (e:ContentElement {kind: 'figure'}) SET e.caption = 'The pump'", {}
    )
    assert store.find_gaps() == {"elements without a chunk": 1}


# ── A document that is read again ───────────────────────────────────────────


def test_a_failed_reading_keeps_the_old_version(
    service: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7."))
    count = "MATCH (n) OPTIONAL MATCH (n)-[r]->() RETURN count(DISTINCT n), count(r)"
    before = _rows(store, count)
    embedder = ingestion._embedder  # noqa: SLF001
    embed = embedder.embed_batch
    groups: list[list[str]] = []

    def fail_at_the_things(texts: list[str]) -> list[list[float]]:
        groups.append(texts)
        if len(groups) > 1:
            raise RuntimeError("503")
        return embed(texts)

    monkeypatch.setattr(embedder, "embed_batch", fail_at_the_things)
    with pytest.raises(RuntimeError, match="503"):
        ingestion.ingest_parsed(_document("The shaft of GB-8 is made of S235JR."))
    assert _rows(store, count) == before


def test_an_emptied_document_is_removed(service: Any) -> None:
    ingestion, store = service()
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7."))
    assert ingestion.ingest_parsed(_document()).chunks == 0
    assert _rows(store, "MATCH (n) RETURN count(n)") == [[0]]


def test_another_model_replaces_the_facts_of_the_first_one(service: Any) -> None:
    rooms = ["hall 7"]

    def read(chunk: Chunk) -> Extraction:
        return Extraction(
            entities=[
                ExtractedEntity(name=name, type="Room", quote=chunk.text)
                for name in rooms
            ]
        )

    ingestion, store = service(read)
    ingestion._extraction._extractor.fingerprint = "small model"  # noqa: SLF001
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7."))
    rooms[:] = ["hall seven"]
    ingestion._extraction._extractor.fingerprint = "large model"  # noqa: SLF001
    ingestion.ingest_parsed(_document("GB-7 stands in hall 7."))
    assert _rows(store, "MATCH (e:Entity {type: 'Room'}) RETURN e.name") == [
        ["hall seven"]
    ]


# ── Values ──────────────────────────────────────────────────────────────────


def _reader(
    values: dict[str, dict[str, str]], quantity: str = ""
) -> Callable[[Chunk], Extraction]:
    """Return a reader that finds these machines, each with a shaft."""

    def read(chunk: Chunk) -> Extraction:
        names = [name for name in values if name in chunk.text]
        machines = [
            ExtractedEntity(
                name=name, type="Equipment", quote=name, attributes=values[name]
            )
            for name in names
        ]
        shaft = ExtractedEntity(name="shaft", type="Component", quote="shaft")
        links = [
            ExtractedRelation(
                source="shaft",
                target=name,
                rel_type="PART_OF",
                quote="shaft",
                attributes={n: quantity for n in ("a", "b") if quantity},
            )
            for name in names[:1]
        ]
        return Extraction(entities=[*machines, shaft], relations=links)

    return read


@pytest.mark.parametrize("name", ["key", "vec"])
def test_an_attribute_may_have_any_name(service: Any, name: str) -> None:
    spec = load_ontology(FILE)
    spec.types[0].attributes.append(Attribute(name=name, type="text"))
    values = {"GB-7": {name: "steel"}, "GB-8": {name: "steel"}}
    ingestion, store = service(_reader(values), spec)
    ingestion.ingest_parsed(_document("GB-7 and GB-8 have a shaft."))
    assert _rows(
        store,
        f"MATCH (e:Entity {{type: 'Equipment'}}) RETURN e.canonical_key, e.name, e.{name} ORDER BY e.name",
    ) == [["Equipment:gb 7", "GB-7", "steel"], ["Equipment:gb 8", "GB-8", "steel"]]


def test_an_attribute_of_a_relation_may_have_any_name(service: Any) -> None:
    spec = load_ontology(FILE)
    spec.relations[0].attributes += [
        Attribute(name=name, type="text") for name in ("a", "b")
    ]
    ingestion, store = service(_reader({"GB-7": {}}, quantity="two"), spec)
    report = ingestion.ingest_parsed(_document("GB-7 has a shaft."))
    assert report.relations == 1
    assert _rows(
        store,
        "MATCH (:Entity {type: 'Component'})-[r:PART_OF]->(e) RETURN e.name, r.a, r.b",
    ) == [["GB-7", "two", "two"]]


def _pressure(store: GraphStore) -> Any:
    ((value,),) = _rows(store, "MATCH (e:Entity {name: 'GB-7'}) RETURN e.max_pressure")
    return value


def _state(name: str, text: str) -> ParsedDocument:
    return _document(text, source=name)


@pytest.fixture
def stated(service: Any) -> Any:
    """Read values such as ``GB-7: 16 bar`` from the text."""

    def read(chunk: Chunk) -> Extraction:
        _, _, value = chunk.text.partition(": ")
        return Extraction(
            entities=[
                ExtractedEntity(
                    name="GB-7",
                    type="Equipment",
                    quote="GB-7",
                    attributes={"max_pressure": value} if value else {},
                ),
                ExtractedEntity(name="shaft", type="Component", quote="GB-7"),
            ],
            relations=[
                ExtractedRelation(
                    source="shaft",
                    target="GB-7",
                    rel_type="PART_OF",
                    quote="GB-7",
                    attributes={"quantity": value} if value else {},
                )
            ],
        )

    return service(read)


def test_a_value_goes_with_the_last_document_that_states_it(stated: Any) -> None:
    ingestion, store = stated
    quantity = "MATCH (:Entity {type: 'Component'})-[r:PART_OF]->() RETURN r.quantity"
    ingestion.ingest_parsed(_state("old.pdf", "GB-7: 16"))
    ingestion.ingest_parsed(_state("b.pdf", "GB-7"))
    assert (_pressure(store), _rows(store, quantity)) == (16.0, [[16.0]])
    ingestion.remove_document("old.pdf")
    assert (_pressure(store), _rows(store, quantity)) == (None, [[None]])


def test_a_new_version_without_the_value_removes_it(stated: Any) -> None:
    ingestion, store = stated
    ingestion.ingest_parsed(_state("old.pdf", "GB-7: 16"))
    ingestion.ingest_parsed(_state("b.pdf", "GB-7"))
    ingestion.ingest_parsed(_state("old.pdf", "GB-7 is new"))
    assert _pressure(store) is None


def test_the_value_of_another_document_comes_back(stated: Any) -> None:
    ingestion, store = stated
    ingestion.ingest_parsed(_state("a.pdf", "GB-7: 10"))
    ingestion.ingest_parsed(_state("b.pdf", "GB-7: 16"))
    ingestion.ingest_parsed(_state("b.pdf", "GB-7: 16"))
    assert _pressure(store) == 16.0
    ingestion.remove_document("b.pdf")
    assert _pressure(store) == 10.0
    ingestion.ingest_parsed(_state("b.pdf", "GB-7: 16"))
    ingestion.remove_document("a.pdf")
    assert _pressure(store) == 16.0


def test_a_bare_name_does_not_replace_a_description(service: Any) -> None:
    """A row of a table only has the name, and a manual says what the thing does."""

    def read(chunk: Chunk) -> Extraction:
        bare = chunk.text == "GB-7"
        thing = ExtractedEntity(
            name="GB-7",
            type="Equipment",
            quote=chunk.text,
            method="table" if bare else "model",
        )
        return Extraction(entities=[thing])

    ingestion, store = service(read)
    found = "MATCH (e:Entity {type: 'Equipment'}) RETURN e.description, e.method, e.embedding"
    ingestion.ingest_parsed(_document("GB-7", source="list.csv"))
    assert _rows(store, found)[0][:2] == ["GB-7", "table"]
    ingestion.ingest_parsed(_document("GB-7 drives the conveyor."))
    before = _rows(store, found)
    assert before[0][:2] == ["GB-7 drives the conveyor.", "model"]
    ingestion.ingest_parsed(_document("GB-7", source="other.csv"))
    assert _rows(store, found) == before


def test_metadata_is_converted_to_its_unit(service: Any) -> None:
    spec = load_ontology(FILE)
    limit = {"name": "limit", "type": "number", "unit": "bar"}
    spec.metadata.append(
        type(spec.metadata[0]).model_validate(limit | {"applies_to": ["document"]})
    )
    ingestion, store = service(spec=spec)
    report = ingestion.ingest_parsed(_document("GB-7", metadata={"limit": "100 kPa"}))
    assert report.left_out == []
    assert _rows(store, "MATCH (d:ContentDocument) RETURN d.`limit` AS v") == [[1.0]]
