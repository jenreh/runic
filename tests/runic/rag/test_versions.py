"""Versions of a document: which one replaces which, and what a question finds."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from runic.rag import DocumentRelation
from runic.rag.core.config import RagSettings
from runic.rag.core.domain import (
    Answer,
    Block,
    Chunk,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    ItemGroup,
    ParsedDocument,
    QuestionPlan,
    RetrievalContext,
)
from runic.rag.core.values import value_sources
from runic.rag.facade import GraphRAG
from runic.rag.graph.chunks import relation_hit
from runic.rag.ontology.ontology import Ontology
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

pytestmark = pytest.mark.integration

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"

# Invented texts.  Both versions of the manual have the same title.
OLD = "The pump PS-7 has 16 bar. PS-7 stands in hall 7. It needs the old-filter."
NEW = "The pump PS-7 has 10 bar. PS-7 stands in hall 9."
TYPES = {
    "PS-7": "Equipment",
    "P-3": "Equipment",
    "old-filter": "Component",
    "hall 7": "Room",
    "hall 9": "Room",
}


class _Echo:
    """A synthesizer that only returns what it was given."""

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        return Answer(text=query, context=context)


class _Reader:
    """Stands for the model: a fixed plan, and every line belongs to the list."""

    def __init__(self, **plan: Any) -> None:
        self.answer = QuestionPlan(kind="list", **plan)
        self.documents: list[str] = []
        self.more: list[str] = []

    def plan(
        self,
        question: str,  # noqa: ARG002
        *,
        documents: Sequence[str],
        main_type: str = "",  # noqa: ARG002
    ) -> QuestionPlan:
        self.documents = list(documents)
        return self.answer

    def fitting(self, question: str, documents: Sequence[str]) -> list[int]:  # noqa: ARG002
        return list(range(len(documents)))

    def misfits(self, question: str, items: Sequence[str]) -> list[int]:  # noqa: ARG002
        return []

    def choose(self, question: str, lines: Sequence[str]) -> list[int]:  # noqa: ARG002
        return list(range(len(lines)))

    def group(self, question: str, lines: Sequence[str]) -> list[ItemGroup]:  # noqa: ARG002
        names = [line.partition(" (")[0] for line in lines]
        return [ItemGroup(name=name, lines=[n]) for n, name in enumerate(names)]

    def missing(
        self,
        question: str,  # noqa: ARG002
        found: Sequence[str],  # noqa: ARG002
        chunks: Sequence[str],  # noqa: ARG002
    ) -> list[str]:
        return self.more


def _read(chunk: Chunk) -> Extraction:
    """Find the things of :data:`TYPES`; the pressure stands in the first sentence."""
    names = [name for name in TYPES if name in chunk.text]
    pressure = chunk.text.partition(" has ")[2].partition(".")[0]
    entities = [
        ExtractedEntity(
            name=name,
            type=TYPES[name],
            quote=name,
            description=f"{name} in a text with {pressure}",
            attributes={"max_pressure": pressure} if TYPES[name] == "Equipment" else {},
        )
        for name in names
    ]
    machines = [name for name in names if TYPES[name] == "Equipment"]
    relations = [
        ExtractedRelation(
            source=machine,
            target=room,
            rel_type="LOCATED_IN",
            quote=machine,
            description=f"read in a text with {pressure}",
        )
        for machine in machines
        for room in names
        if TYPES[room] == "Room"
    ]
    return Extraction(entities=entities, relations=relations)


def _manual(source: str, text: str, title: str = "PS-7", **more: Any) -> ParsedDocument:
    return ParsedDocument(source=source, title=title, blocks=[Block(text=text)], **more)


type Build = Callable[..., GraphRAG]


@pytest.fixture
def build(graph_driver: Any, tmp_path: Path) -> Build:
    def make(
        *,
        typed: bool = False,
        top_k: int = 10,
        reader: _Reader | None = None,
        **changes: Any,
    ) -> GraphRAG:
        settings = RagSettings(
            _env_file=None,
            embedding={"dim": 16, "api_key": "sk-test"},
            llm={"api_key": "sk-test"},
            cache_dir=str(tmp_path / "cache"),
            retrieval={"plan_questions": False, "top_k": top_k},
            **changes,
            **rag_connection(graph_driver),
        )
        rag = GraphRAG.with_defaults(
            graph_driver,
            settings=settings,
            ontology=Ontology.from_file(FILE) if typed else Ontology.default(),
            extractor=FakeExtractor(_read),
            embedder=FakeEmbedder(16),
            synthesizer=_Echo(),
            questions=reader,
        )
        rag.bootstrap_schema()
        return rag

    return make


def _rows(rag: GraphRAG, cypher: str) -> list[list[Any]]:
    return [list(row) for row in rag._store._driver.execute(cypher, {}).rows]  # noqa: SLF001


def _related(rag: GraphRAG) -> list[list[Any]]:
    """Return the edges between documents."""
    return _rows(
        rag,
        "MATCH (a:ContentDocument)-[r:RELATED_DOCUMENT]->(b:ContentDocument) "
        "RETURN a.source AS a, r.kind AS kind, b.source AS b ORDER BY a, b",
    )


# ── Metadata ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("typed", [False, True])
def test_a_question_can_be_limited_to_a_version(build: Build, typed: bool) -> None:
    rag = build(typed=typed)
    rag.ingest_text(OLD, source="v1.txt", metadata={"version": "1"})
    rag.ingest_text(NEW, source="v2.txt", metadata={"version": "2"})
    found = rag.retrieve("pressure", mode="chunks", only={"version": "1"})
    assert [chunk.source for chunk in found.chunks] == ["v1.txt"]


def test_a_field_that_no_chunk_has_is_no_filter(build: Build) -> None:
    # The ontology file wants valid_from on the document only.
    rag = build(typed=True)
    with pytest.raises(ValueError, match="No filter for valid_from"):
        rag.retrieve("pressure", mode="chunks", only={"valid_from": "2026-01-01"})
    rag.retrieve("pressure", mode="chunks", only={"valid_to": "2026-01-01"})


# ── Relations between documents ─────────────────────────────────────────────


def test_a_new_version_leads_to_the_old_one(build: Build) -> None:
    rag = build()
    rag.ingest_parsed(_manual("v1.pdf", OLD))
    report = rag.ingest_parsed(_manual("v2.pdf", NEW), replaces="v1.pdf")
    assert report.missing_documents == []
    assert _related(rag) == [["v2.pdf", "replaces", "v1.pdf"]]


def test_a_relation_waits_for_its_document(build: Build) -> None:
    rag = build()
    report = rag.ingest_parsed(_manual("v2.pdf", NEW), replaces="v1.pdf")
    assert report.missing_documents == ["v1.pdf"]
    assert _related(rag) == []
    rag.ingest_parsed(_manual("v1.pdf", OLD))
    assert _related(rag) == [["v2.pdf", "replaces", "v1.pdf"]]


@pytest.mark.parametrize("source", ["v1.pdf", "v2.pdf"])
def test_a_changed_document_keeps_its_relations(build: Build, source: str) -> None:
    rag = build()
    rag.ingest_parsed(_manual("v1.pdf", OLD))
    rag.ingest_parsed(_manual("v2.pdf", NEW), replaces="v1.pdf")
    rag.ingest_parsed(_manual(source, "PS-7 was painted."))
    assert _related(rag) == [["v2.pdf", "replaces", "v1.pdf"]]


def test_an_unchanged_document_keeps_its_relations(build: Build) -> None:
    rag = build()
    rag.ingest_parsed(_manual("v1.pdf", OLD))
    rag.ingest_parsed(_manual("v2.pdf", NEW), replaces="v1.pdf")
    rag.ingest_parsed(_manual("v2.pdf", NEW))
    assert _related(rag) == [["v2.pdf", "replaces", "v1.pdf"]]


def test_a_new_statement_takes_the_place_of_the_old_one(build: Build) -> None:
    rag = build()
    for source in ("v1.pdf", "v2.pdf"):
        rag.ingest_parsed(_manual(source, OLD))
    rag.ingest_parsed(_manual("v3.pdf", NEW), replaces="v1.pdf")
    rag.ingest_parsed(_manual("v3.pdf", NEW), replaces="v2.pdf")
    assert _related(rag) == [["v3.pdf", "replaces", "v2.pdf"]]


def test_a_removed_document_takes_its_relations_with_it(build: Build) -> None:
    rag = build()
    rag.ingest_parsed(_manual("v1.pdf", OLD))
    rag.ingest_parsed(_manual("v2.pdf", NEW), replaces="v1.pdf")
    rag.remove_document("v2.pdf")
    rag.ingest_parsed(_manual("v2.pdf", NEW))
    assert _related(rag) == []


def test_relations_are_no_reason_to_read_a_document_again(build: Build) -> None:
    rag = build()
    hashes = []
    for replaces in (None, "v1.pdf"):
        rag.ingest_parsed(_manual("v2.pdf", NEW), replaces=replaces)
        hashes += _rows(rag, "MATCH (d:ContentDocument) RETURN d.text_hash")
    assert hashes[0] == hashes[1]


def test_a_document_cannot_replace_itself(build: Build) -> None:
    rag = build()
    with pytest.raises(ValueError, match=r"v1\.pdf would replace itself"):
        rag.ingest_parsed(_manual("v1.pdf", OLD), replaces="v1.pdf")
    rag.ingest_parsed(_manual("v2.pdf", NEW), replaces="v1.pdf")
    rag.ingest_parsed(_manual("v3.pdf", NEW), replaces="v2.pdf")
    # Also not over several steps, and before anything is written.
    with pytest.raises(ValueError, match=r"v1\.pdf would replace itself"):
        rag.ingest_parsed(_manual("v1.pdf", OLD), replaces="v3.pdf")
    sources = _rows(rag, "MATCH (d:ContentDocument) RETURN d.source AS s ORDER BY s")
    assert sources == [["v2.pdf"], ["v3.pdf"]]


def test_every_way_to_ingest_can_name_the_old_version(
    build: Build, tmp_path: Path
) -> None:
    rag = build(typed=True)
    file, rows = tmp_path / "v3.txt", tmp_path / "pumps.csv"
    file.write_text(NEW, encoding="utf-8")
    rows.write_text("Name\nPS-7\n", encoding="utf-8")
    mapping = tmp_path / "tables.yaml"
    mapping.write_text(
        "tables:\n  - file: pumps.csv\n    type: Equipment\n    name: Name\n",
        encoding="utf-8",
    )
    rag.ingest_text(OLD, source="v2.txt", replaces="v1.txt")
    rag.ingest_document(file, source="v3.txt", replaces=Path("v2.txt"))
    metadata = {"version": "4"}
    rag.ingest_rows(rows, mapping=mapping, replaces="v3.txt", metadata=metadata)
    assert _related(rag) == [
        [str(rows), "replaces", "v3.txt"],
        ["v3.txt", "replaces", "v2.txt"],
    ]
    assert _rows(
        rag, "MATCH (d:ContentDocument) WHERE d.version = '4' RETURN d.source"
    ) == [[str(rows)]]


# ── What a removed document leaves behind ───────────────────────────────────


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("last", ["v1.txt", "v2.txt"])
def test_a_description_belongs_to_the_document_that_states_it(
    build: Build, typed: bool, last: str
) -> None:
    rag = build(typed=typed)
    texts = {"v1.txt": OLD, "v2.txt": NEW}
    for source in sorted(texts, key=lambda name: name == last):
        rag.ingest_text(texts[source], source=source)
    rag.remove_document("v1.txt")
    assert _rows(rag, "MATCH (e:Entity {name: 'PS-7'}) RETURN e.description") == [
        ["PS-7 in a text with 10 bar"]
    ]


def test_a_free_relation_belongs_to_its_documents(build: Build) -> None:
    rag = build()
    old = "The pump PS-7 has 16 bar. PS-7 stands in hall 9."
    rag.ingest_text(NEW, source="v2.txt")
    rag.ingest_text(old, source="v1.txt")
    found = "MATCH (:Entity)-[r:RELATES_TO]->(:Entity) RETURN r.description, "
    assert _rows(rag, f"{found} r.documents") == [
        ["read in a text with 16 bar", ["v2.txt", "v1.txt"]]
    ]
    rag.remove_document("v1.txt")
    assert _rows(rag, f"{found} r.documents") == [
        ["read in a text with 10 bar", ["v2.txt"]]
    ]


def test_two_free_relations_between_two_things_stay_apart(build: Build) -> None:
    rag = build()
    with rag._store.writer() as writer:  # noqa: SLF001
        for key in ("a", "b"):
            writer.upsert_entity(key, key, "Thing", "", None)
        for source in ("new", "old"):
            for kind in ("NEEDS", "FEEDS"):
                writer.relate(
                    "a",
                    kind,
                    "b",
                    f"{kind} {source}",
                    1.0,
                    source_chunk=source,
                    source=source,
                )
        writer.forget_values("old", ["a"])
    assert _rows(
        rag,
        "MATCH (:Entity)-[r:RELATES_TO]->(:Entity) "
        "RETURN r.rel_type AS kind, r.description ORDER BY kind",
    ) == [["FEEDS", "FEEDS new"], ["NEEDS", "NEEDS new"]]


# ── What a question finds ───────────────────────────────────────────────────


def _two_versions(rag: GraphRAG, *, new_first: bool = False) -> None:
    """Ingest both manuals. The new one is valid from May 2026 on."""

    def old() -> None:
        rag.ingest_parsed(_manual("v1.pdf", OLD, metadata={"version": "1"}))

    if not new_first:
        old()
    metadata = {"version": "2", "valid_from": "2026-05-01"}
    rag.ingest_parsed(_manual("v2.pdf", NEW, metadata=metadata), replaces="v1.pdf")
    if new_first:
        old()


def _found(rag: GraphRAG, mode: str, **options: Any) -> set[str]:
    """Return which words of the two manuals the context for a question has."""
    context = rag.query("pressure of PS-7", mode=mode, **options).context
    assert context is not None
    text = context.model_dump_json(exclude={"documents"})
    words = ("16 bar", "hall 7", "old-filter", "v1.pdf", "10 bar", "hall 9", "v2.pdf")
    return {word for word in words if word in text}


ONLY_OLD = {"16 bar", "hall 7", "old-filter", "v1.pdf"}
ONLY_NEW = {"10 bar", "hall 9", "v2.pdf"}


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("mode", ["auto", "local", "chunks"])
@pytest.mark.parametrize("new_first", [False, True])
def test_a_question_gets_only_the_valid_version(
    build: Build, typed: bool, mode: str, new_first: bool
) -> None:
    rag = build(typed=typed)
    _two_versions(rag, new_first=new_first)
    assert _found(rag, mode) == ONLY_NEW


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("mode", ["local", "chunks"])
def test_the_old_version_is_found_on_request(
    build: Build, typed: bool, mode: str
) -> None:
    rag = build(typed=typed)
    _two_versions(rag)
    assert _found(rag, mode, include_outdated=True) == ONLY_OLD | ONLY_NEW
    assert _found(rag, mode, as_of="2026-04-30") == ONLY_OLD
    assert _found(rag, mode, as_of=date(2026, 5, 1)) == ONLY_NEW
    assert _found(rag, mode, only={"source": "v1.pdf"}) == ONLY_OLD


@pytest.mark.parametrize("typed", [False, True])
def test_without_the_new_version_the_old_one_is_found_again(
    build: Build, typed: bool
) -> None:
    rag = build(typed=typed)
    _two_versions(rag)
    rag.remove_document("v2.pdf")
    assert _found(rag, "local") == ONLY_OLD


@pytest.mark.parametrize("typed", [False, True])
def test_a_thing_without_a_valid_document_does_not_take_a_place(
    build: Build, typed: bool
) -> None:
    rag = build(typed=typed, top_k=3)
    rag.ingest_parsed(_manual("v1.pdf", OLD, metadata={"valid_to": "2020-01-01"}))
    rag.ingest_parsed(_manual("p3.pdf", "P-3 stands in hall 9.", "P-3"))
    context = rag.retrieve("pressure", mode="local")
    assert {entity.name for entity in context.entities} == {"P-3", "hall 9"}


def test_the_nearest_thing_can_be_outdated(build: Build) -> None:
    """A search for one thing finds the outdated one first, and then the next one."""
    rag = build(top_k=1)
    rag.ingest_parsed(
        _manual("v1.pdf", "old-filter", metadata={"valid_to": "2020-01-01"})
    )
    rag.ingest_parsed(_manual("p3.pdf", "P-3", "P-3"))
    question = "old-filter"
    outdated = rag.retrieve(question, mode="local", include_outdated=True)
    assert [entity.name for entity in outdated.entities] == ["old-filter"]
    context = rag.retrieve(question, mode="local")
    assert [entity.name for entity in context.entities] == ["P-3"]


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("mode", ["local", "chunks"])
@pytest.mark.parametrize("new_first", [False, True])
def test_a_relation_of_both_versions_is_described_by_the_used_one(
    build: Build, typed: bool, mode: str, new_first: bool
) -> None:
    rag = build(typed=typed)
    manuals = [
        _manual("v1.pdf", "PS-7 has 16 bar. PS-7 stands in hall 7."),
        _manual("v2.pdf", "PS-7 has 10 bar. PS-7 stands in hall 7."),
    ]
    for manual in reversed(manuals) if new_first else manuals:
        replaces = "v1.pdf" if manual.source == "v2.pdf" else None
        rag.ingest_parsed(manual, replaces=replaces)

    def described(**options: Any) -> list[tuple[str, list[str]]]:
        found = rag.retrieve("Where is PS-7?", mode=mode, **options).relations
        return [(hit.description, hit.documents) for hit in found]

    # A relation from an ontology file has no description.
    new, old = ("", "") if typed else (f"read in a text with {n} bar" for n in (10, 16))
    assert described() == [(new, ["v2.pdf"])]
    assert described(only={"source": "v1.pdf"}) == [(old, ["v1.pdf"])]


def test_the_value_behind_a_relation_is_the_one_of_the_used_version() -> None:
    stated = [
        value_sources("v1.pdf", {"value": "16 bar"})[0],
        value_sources("v2.pdf", {"value": "10 bar"})[0],
    ]
    row = ["a", "HAS", "b", 1.0, "", "A", "B", "", "10 bar", ["v1.pdf", "v2.pdf"]]
    row += [[], stated]
    assert relation_hit(row).target_value == "10 bar"
    assert relation_hit(row, {"v2.pdf"}).target_value == "16 bar"
    assert relation_hit(row, {"v1.pdf"}).target_value == "10 bar"


def test_a_day_must_be_a_date(build: Build) -> None:
    with pytest.raises(ValueError, match="next year"):
        build().retrieve("pressure", as_of="next year")


# ── How a document is shown ─────────────────────────────────────────────────


def test_the_context_knows_the_version_of_each_document(build: Build) -> None:
    rag = build()
    _two_versions(rag)
    context = rag.retrieve("pressure", mode="chunks")
    assert [(d.name, d.valid) for d in context.documents] == [("PS-7, version 2", True)]
    context = rag.retrieve("pressure", mode="chunks", include_outdated=True)
    assert [(d.name, d.replaced_by) for d in context.documents] == [
        ("PS-7, version 1", "v2.pdf"),
        ("PS-7, version 2", None),
    ]


def test_the_successor_is_named_even_if_nothing_of_it_was_found(build: Build) -> None:
    rag = build()
    _two_versions(rag)
    context = rag.retrieve("pressure", mode="chunks", only={"source": "v1.pdf"})
    assert {chunk.source for chunk in context.chunks} == {"v1.pdf"}
    assert [d.source for d in context.documents] == ["v1.pdf", "v2.pdf"]


def test_all_documents_can_be_listed(build: Build) -> None:
    rag = build(typed=True)
    _two_versions(rag)
    customer = {"customer": "Acme"}
    rag.ingest_parsed(_manual("p3.pdf", "P-3 is new.", "P-3", metadata=customer))
    documents = {d.source: d for d in rag.list_documents()}
    assert list(documents) == ["p3.pdf", "v1.pdf", "v2.pdf"]
    assert documents["p3.pdf"].metadata == customer
    assert documents["v2.pdf"].metadata == {"version": "2", "valid_from": "2026-05-01"}
    assert documents["v2.pdf"].relations == [
        DocumentRelation(kind="replaces", target="v1.pdf")
    ]
    assert {s: (d.valid, d.replaced_by) for s, d in documents.items()} == {
        "p3.pdf": (True, None),
        "v1.pdf": (False, "v2.pdf"),
        "v2.pdf": (True, None),
    }
    earlier = {d.source: d.valid for d in rag.list_documents(as_of="2026-04-30")}
    assert earlier == {"p3.pdf": True, "v1.pdf": True, "v2.pdf": False}


# ── Lists ───────────────────────────────────────────────────────────────────


def _listed(rag: GraphRAG, **options: Any) -> list[tuple[str, list[str]]]:
    items = rag.query("Which ones?", mode="list", **options).items
    return [(item.name, item.documents) for item in items or []]


def test_a_list_has_only_what_the_valid_version_states(build: Build) -> None:
    rag = build(typed=True, reader=_Reader(types=["Room", "Component"]))
    _two_versions(rag)
    new, old = ["PS-7, version 2"], ["PS-7, version 1"]
    assert _listed(rag) == [("hall 9", new)]
    before = [("hall 7", old), ("old-filter", old)]
    assert _listed(rag, as_of="2026-04-30") == before
    assert _listed(rag, only={"source": "v1.pdf"}) == before
    assert _listed(rag, include_outdated=True) == [*before, ("hall 9", new)]


@pytest.mark.parametrize("new_first", [False, True])
def test_a_list_shows_the_value_of_the_valid_version(
    build: Build, new_first: bool
) -> None:
    rag = build(typed=True, reader=_Reader(types=["Equipment"]))
    _two_versions(rag, new_first=new_first)

    def pressure(**options: Any) -> list[dict[str, str]]:
        items = rag.query("Which ones?", mode="list", **options).items
        return [item.values for item in items or []]

    assert pressure() == [{"max_pressure": "10 bar"}]
    assert pressure(as_of="2026-04-30") == [{"max_pressure": "16 bar"}]
    assert pressure(only={"source": "v1.pdf"}) == [{"max_pressure": "16 bar"}]


def test_documents_with_one_title_are_counted_apart(build: Build) -> None:
    rag = build(typed=True, reader=_Reader(types=["Room"], at_least=2))
    for source in ("a.pdf", "b.pdf"):
        rag.ingest_parsed(_manual(source, "PS-7 stands in hall 7."))
    assert _listed(rag) == [("hall 7", ["PS-7 (a.pdf)", "PS-7 (b.pdf)"])]


def test_a_list_can_be_limited_to_one_version(build: Build) -> None:
    reader = _Reader(types=["Room"], about=["PS-7, version 1"])
    rag = build(typed=True, reader=reader)
    _two_versions(rag)
    found = _listed(rag, include_outdated=True)
    assert found == [("hall 7", ["PS-7, version 1"])]
    assert reader.documents == ["PS-7, version 1", "PS-7, version 2"]


def test_a_list_can_cover_what_belongs_to_a_document(build: Build) -> None:
    rag = build(typed=True, reader=_Reader(types=["Room"]))
    _two_versions(rag)
    annex = [DocumentRelation(kind="annex_of", target="v1.pdf")]
    rag.ingest_parsed(
        _manual("c.pdf", "P-3 stands in hall 7.", "Plan"), relations=annex
    )
    rag.ingest_parsed(_manual("x.pdf", "P-3 stands in hall 9.", "Other"))
    only, new = {"source": "v2.pdf"}, ["PS-7, version 2"]
    assert _listed(rag, only=only) == [("hall 9", new)]
    found = _listed(rag, only=only, include_related=True)
    assert found == [("hall 7", ["Plan"]), ("hall 9", new)]


def test_only_valid_documents_can_be_the_answer(build: Build) -> None:
    rag = build(typed=True, reader=_Reader(wants_documents=True))
    _two_versions(rag)
    new, old = "PS-7, version 2", "PS-7, version 1"
    assert _listed(rag) == [(new, [new])]
    assert _listed(rag, include_outdated=True) == [(old, [old]), (new, [new])]


def test_what_only_the_chunks_have_is_shown_with_its_version(build: Build) -> None:
    reader = _Reader(types=["Component"])
    reader.more = ["old-filter", "pump"]
    rag = build(typed=True, reader=reader)
    _two_versions(rag)
    assert _listed(rag) == [("pump", ["PS-7, version 2"])]


def test_the_citations_of_a_list_name_the_version(build: Build) -> None:
    rag = build(typed=True, reader=_Reader(types=["Room"]))
    _two_versions(rag)
    answer = rag.query("Which ones?", mode="list", only={"source": "v1.pdf"})
    assert [c.document for c in answer.citations] == ["PS-7, version 1"]
    assert answer.context is not None
    assert [d.source for d in answer.context.documents] == ["v1.pdf", "v2.pdf"]


def test_the_reads_for_lists_leave_out_a_document(build: Build) -> None:
    rag = build(typed=True)
    _two_versions(rag)
    store = rag._store  # noqa: SLF001
    question = "Does PS-7 in hall 7 need the old-filter?"
    _rows(rag, "MATCH (e:Entity {type: 'Room'}) SET e.value = e.name RETURN e.name")
    keys = dict(_rows(rag, "MATCH (e:Entity) RETURN e.name, e.canonical_key"))

    def read(without: list[str]) -> dict[str, Any]:
        named = store.things_named_in(
            question, fields=["max_pressure"], without=without
        )
        along = store.relations_along([keys["PS-7"]], [], max_hops=1, without=without)
        links = store.links_to([keys["hall 7"], keys["hall 9"]], without=without)
        values = store.values_of_types(["Equipment"], without=without)
        return {
            "named": {thing.name: thing.values for thing in named},
            "along": {hit.target_name for hit in along},
            "links": {other for _, _, other in links},
            "values": {value for _, _, value in values},
            "texts": set(store.document_texts(without=without)),
        }

    everything = read([])
    assert everything["named"].keys() == {"PS-7", "hall 7", "old-filter"}
    assert everything["values"] == everything["along"] == {"hall 7", "hall 9"}
    assert read(["v1.pdf"]) == {
        "named": {"PS-7": {"max_pressure": 10.0}},
        "along": {"hall 9"},
        "links": {keys["hall 9"]},
        "values": {"hall 9"},
        "texts": {"v2.pdf"},
    }
