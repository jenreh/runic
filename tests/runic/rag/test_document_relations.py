"""Relations between documents: annexes, changes and own kinds.

The contracts are invented.  C is an annex of contract A, and B is the new version of A.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from runic.rag import Annex, DocumentRelation
from runic.rag.core.config import RagSettings
from runic.rag.core.domain import (
    Answer,
    Block,
    Chunk,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    ParsedDocument,
    RetrievalContext,
)
from runic.rag.core.exceptions import ConfigError
from runic.rag.facade import GraphRAG
from runic.rag.ontology.ontology import Ontology
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

pytestmark = pytest.mark.integration

PUMPS, CONTRACTS = (
    Path(__file__).parent / "data" / f"{name}.ontology.yaml"
    for name in ("pump-station", "contracts")
)


class _Echo:
    """A synthesizer that only returns what it was given."""

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        return Answer(text=query, context=context)


type Build = Callable[..., GraphRAG]


@pytest.fixture
def build(graph_driver: Any, tmp_path: Path) -> Build:
    def make(
        file: Path | None = None,
        extractor: FakeExtractor | None = None,
        *,
        extractor_enabled: bool = True,
    ) -> GraphRAG:
        settings = RagSettings(
            _env_file=None,
            embedding={"dim": 16, "api_key": "sk-test"},
            llm={"api_key": "sk-test"},
            cache_dir=str(tmp_path / "cache"),
            extractor={"enabled": extractor_enabled},
            retrieval={"plan_questions": False},
            **rag_connection(graph_driver),
        )
        rag = GraphRAG.with_defaults(
            graph_driver,
            settings=settings,
            ontology=Ontology.from_file(file) if file else Ontology.default(),
            extractor=extractor or FakeExtractor(lambda _: Extraction()),
            embedder=FakeEmbedder(16),
            synthesizer=_Echo(),
        )
        rag.bootstrap_schema()
        return rag

    return make


def _is(kind: str, target: str, **more: Any) -> DocumentRelation:
    return DocumentRelation(kind=kind, target=target, **more)


def _add(
    rag: GraphRAG, source: str, title: str = "", text: str = "", **more: Any
) -> Any:
    """Ingest a contract; *more* are arguments of ``ingest_parsed`` or the metadata."""
    title = title or f"Paper {source}"
    options = {k: more.pop(k) for k in ("relations", "replaces") if k in more}
    document = ParsedDocument(
        source=source,
        title=title,
        blocks=[Block(text=text or f"This is the text of {title}.")],
        metadata=more,
    )
    return rag.ingest_parsed(document, **options)


def _rows(rag: GraphRAG, cypher: str) -> list[list[Any]]:
    return [list(row) for row in rag._store._driver.execute(cypher, {}).rows]  # noqa: SLF001


def _edges(rag: GraphRAG) -> list[str]:
    """Return the edges between documents, e.g. ``C annex_of A stated confirmed``."""
    rows = _rows(
        rag,
        "MATCH (a:ContentDocument)-[r:RELATED_DOCUMENT]->(b:ContentDocument) "
        "RETURN a.source AS source, r.kind AS kind, b.source AS target, "
        "r.method AS method, r.review AS review",
    )
    return sorted(" ".join(map(str, row)) for row in rows)


def _states(rag: GraphRAG, **options: Any) -> dict[str, Any]:
    return {document.source: document for document in rag.list_documents(**options)}


# ── During an ingestion ─────────────────────────────────────────────────────


def test_every_way_to_ingest_accepts_relations(build: Build, tmp_path: Path) -> None:
    rag = build(PUMPS)
    file, rows = tmp_path / "c.txt", tmp_path / "pumps.csv"
    file.write_text("The prices.", encoding="utf-8")
    rows.write_text("Name\nPS-7\n", encoding="utf-8")
    mapping = tmp_path / "tables.yaml"
    mapping.write_text(
        "tables:\n  - file: pumps.csv\n    type: Equipment\n    name: Name\n",
        encoding="utf-8",
    )
    annex = [_is("annex_of", "A")]
    _add(rag, "A")
    _add(rag, "B", relations=[_is("drops", "C")], replaces="A")
    rag.ingest_text("The prices.", source="C", relations=annex)
    rag.ingest_document(file, source="D", relations=annex)
    rag.ingest_rows(rows, mapping=mapping, relations=annex)
    assert _edges(rag) == sorted(
        [
            f"{rows} annex_of A stated confirmed",
            "B drops C stated confirmed",
            "B replaces A stated confirmed",
            "C annex_of A stated confirmed",
            "D annex_of A stated confirmed",
        ]
    )


def test_a_document_can_have_own_relations(build: Build) -> None:
    rag = build()
    _add(rag, "A")
    _add(rag, "T", relations=[_is("translation_of", "A"), _is("amends", "A")])
    assert _edges(rag) == [
        "T amends A stated confirmed",
        "T translation_of A stated confirmed",
    ]
    assert _states(rag)["T"].links == ["translation of Paper A", "amends Paper A"]


def test_an_annex_can_come_before_its_contract(build: Build) -> None:
    rag = build()
    report = _add(rag, "C", relations=[_is("annex_of", "A")])
    assert report.missing_documents == ["A"]
    assert _edges(rag) == []
    _add(rag, "A")
    assert _edges(rag) == ["C annex_of A stated confirmed"]
    # The edge is there again after the contract has changed.
    _add(rag, "A", text="The contract has a new text.")
    assert _edges(rag) == ["C annex_of A stated confirmed"]


def test_a_new_statement_replaces_only_its_own_kind(build: Build) -> None:
    rag = build()
    for source in ("A", "X"):
        _add(rag, source)
    _add(rag, "C", relations=[_is("annex_of", "A"), _is("amends", "A")])
    _add(rag, "C", relations=[_is("annex_of", "X")])
    assert _edges(rag) == [
        "C amends A stated confirmed",
        "C annex_of X stated confirmed",
    ]


def test_a_relation_that_an_application_passes_is_stated(build: Build) -> None:
    """An application can also have copied it from another list."""
    rag = build()
    _add(rag, "A")
    found = [_is("annex_of", "A", method="title"), _is("amends", "A", method="model")]
    _add(rag, "C", relations=found)
    assert _edges(rag) == [
        "C amends A stated confirmed",
        "C annex_of A stated confirmed",
    ]


def test_an_application_cannot_pass_a_suggestion(build: Build) -> None:
    rag = build()
    with pytest.raises(ValueError, match="C drops A is only a suggestion"):
        _add(rag, "C", relations=[_is("drops", "A", review="open")])
    assert _states(rag) == {}


def test_a_relation_that_is_stated_twice_is_stored_once(build: Build) -> None:
    rag = build()
    _add(rag, "A")
    _add(rag, "B", relations=[_is("replaces", "A")] * 2, replaces="A")
    assert _states(rag)["B"].relations == [_is("replaces", "A")]


def test_no_document_is_ingested_as_its_own_annex(build: Build) -> None:
    rag = build()
    _add(rag, "C", relations=[_is("annex_of", "A")])
    with pytest.raises(ValueError, match="A would be an annex of itself"):
        _add(rag, "A", relations=[_is("annex_of", "C")])
    assert list(_states(rag)) == ["C"]


# ── Without a new ingestion ─────────────────────────────────────────────────


def test_a_relation_can_be_stated_later(build: Build) -> None:
    rag = build()
    for source in ("A", "B", "C"):
        _add(rag, source)
    assert rag.relate_documents("C", "annex_of", "A")
    assert rag.relate_documents("B", "replaces", "A")
    assert rag.relate_documents("B", "replaces", "A")
    assert _edges(rag) == [
        "B replaces A stated confirmed",
        "C annex_of A stated confirmed",
    ]
    states = _states(rag)
    assert not states["A"].valid
    assert states["B"].relations == [_is("replaces", "A")]
    assert states["C"].links == ["annex of Paper B, taken over from Paper A"]


def test_a_relation_can_wait_for_its_target_but_not_for_its_source(
    build: Build,
) -> None:
    rag = build()
    _add(rag, "C")
    assert not rag.relate_documents("C", "annex_of", "A")
    assert _edges(rag) == []
    _add(rag, "A")
    assert _edges(rag) == ["C annex_of A stated confirmed"]
    with pytest.raises(ValueError, match=r"D is not in the graph"):
        rag.relate_documents("D", "annex_of", "A")
    with pytest.raises(ValueError, match="A would be an annex of itself"):
        rag.relate_documents("A", "annex_of", "C")


def test_a_relation_can_be_taken_back(build: Build) -> None:
    rag = build()
    _add(rag, "A")
    _add(rag, "B", replaces="A", relations=[_is("amends", "A")])
    assert rag.unrelate_documents("B", "replaces", "A")
    assert _edges(rag) == ["B amends A stated confirmed"]
    assert _states(rag)["A"].valid
    # There is nothing to take back now.
    assert not rag.unrelate_documents("B", "replaces", "A")
    assert not rag.unrelate_documents("A", "replaces", "B")
    with pytest.raises(ValueError, match=r"D is not in the graph"):
        rag.unrelate_documents("D", "replaces", "A")
    # A new statement counts again.
    _add(rag, "B", replaces="A")
    assert not _states(rag)["A"].valid


def test_a_relation_that_was_taken_back_stays_away(build: Build) -> None:
    rag = build()
    _add(rag, "A")
    _add(rag, "B", replaces="A")
    rag.unrelate_documents("B", "replaces", "A")
    _add(rag, "B", text="A changed text.")
    state = _states(rag)["B"]
    assert state.relations == []
    assert state.rejected == [_is("replaces", "A", review="rejected")]


def test_a_removed_contract_takes_its_relations_with_it(build: Build) -> None:
    rag = build()
    _add(rag, "A")
    _add(rag, "C", relations=[_is("annex_of", "A")])
    _add(rag, "B", relations=[_is("replaces", "A"), _is("drops", "C")])
    assert {s: d.valid for s, d in _states(rag).items()} == {
        "A": False,
        "B": True,
        "C": False,
    }
    rag.remove_document("B")
    assert all(document.valid for document in _states(rag).values())
    assert _edges(rag) == ["C annex_of A stated confirmed"]


def test_a_store_without_relations_says_so(build: Build) -> None:
    rag = build()
    rag._documents._store = cast(Any, object())  # noqa: SLF001
    with pytest.raises(ConfigError, match="relations between documents"):
        rag.relate_documents("B", "replaces", "A")


# ── What is listed ──────────────────────────────────────────────────────────


def test_the_list_has_the_annexes_of_each_contract(build: Build) -> None:
    rag = build()
    _add(rag, "A")
    _add(rag, "B", replaces="A", valid_from="2026-05-01")
    _add(rag, "C", relations=[_is("annex_of", "A")])
    _add(rag, "C2", replaces="C", valid_from="2026-05-01")
    _add(rag, "D", relations=[_is("annex_of", "B")])
    annexes = {
        source: [(a.source, a.taken_over_from) for a in document.annexes]
        for source, document in _states(rag, as_of="2026-07-01").items()
        if document.annexes
    }
    assert annexes == {"A": [("C", None)], "B": [("C2", "A"), ("D", None)]}


# ── Titles ──────────────────────────────────────────────────────────────────


def test_an_annex_is_found_by_its_title(build: Build) -> None:
    rag = build()
    report = _add(rag, "c", "Anhang A zu Vertrag B")
    assert [(item.reason, item.item) for item in report.left_out] == [
        ("no document in the graph has this title", "Anhang A zu Vertrag B")
    ]
    report = _add(rag, "b", "Vertrag B")
    assert report.left_out == []
    assert _edges(rag) == ["c annex_of b title confirmed"]
    _add(rag, "b", "Vertrag B", "The contract has a new text.")
    assert _edges(rag) == ["c annex_of b title confirmed"]
    # The new version has the same title.  It takes the annex over by the rule.
    _add(rag, "b2", "Vertrag B", replaces="b")
    assert _edges(rag) == [
        "b2 replaces b stated confirmed",
        "c annex_of b title confirmed",
    ]
    assert [annex.source for annex in _states(rag)["b2"].annexes] == ["c"]


def test_an_annex_is_found_after_one_of_two_contracts_was_removed(
    build: Build,
) -> None:
    rag = build()
    _add(rag, "b", "Vertrag B")
    _add(rag, "x", "Vertrag B")
    report = _add(rag, "c", "Anhang A zu Vertrag B")
    assert len(report.left_out) == 1
    assert _edges(rag) == []
    rag.remove_document("x")
    assert _edges(rag) == ["c annex_of b title confirmed"]


def test_a_title_can_be_wrong(build: Build) -> None:
    rag = build()
    _add(rag, "b", "Vertrag B")
    _add(rag, "c", "Anhang A zu Vertrag B")
    assert rag.unrelate_documents("c", "annex_of", "b")
    _add(rag, "c", "Anhang A zu Vertrag B", "A new text.")
    assert _edges(rag) == []


# ── Suggestions from an ontology ────────────────────────────────────────────
#
# The fake model reads sentences such as "Contract B ends Annex C.".

VERBS = {
    "supersedes": "SUPERSEDES",
    "belongs to": "BELONGS_TO",
    "ends": "ENDS",
    "cites": "CITES",
}
SENTENCE = re.compile(rf"([^.]+) ({'|'.join(VERBS)}) ([^.]+)\.")
ENDS = "Contract B ends Annex C."
OLD, NEW, ANNEX = "Contract A", "Contract B", "Annex C to Contract A"


def _read(chunk: Chunk) -> Extraction:
    found = [
        (*(part.strip() for part in match.groups()), match.group(0).strip())
        for match in SENTENCE.finditer(chunk.text)
    ]
    names = {name: quote for a, _, b, quote in found for name in (a, b)}
    return Extraction(
        entities=[
            ExtractedEntity(name=name, type="Paper", quote=quote)
            for name, quote in names.items()
        ],
        relations=[
            ExtractedRelation(source=a, target=b, rel_type=VERBS[verb], quote=quote)
            for a, verb, b, quote in found
        ],
    )


@pytest.fixture
def contracts(build: Build) -> GraphRAG:
    """Contract A with its annex C, and B as its new version."""
    rag = build(CONTRACTS, FakeExtractor(_read))
    _add(rag, "a", OLD, "The old terms.")
    _add(rag, "c", ANNEX, "The prices.")
    _add(rag, "b", NEW, ENDS, replaces="a")
    return rag


def _annexes(rag: GraphRAG, source: str) -> list[str]:
    return [annex.source for annex in _states(rag)[source].annexes]


def test_a_suggestion_has_no_effect_until_it_is_confirmed(contracts: GraphRAG) -> None:
    [suggestion] = _states(contracts)["b"].suggestions
    assert (suggestion.kind, suggestion.target) == ("drops", "c")
    assert (suggestion.method, suggestion.review) == ("model", "open")
    assert suggestion.quotes == [ENDS]
    assert len(suggestion.sources) == 1
    assert "b drops c model open" in _edges(contracts)
    assert _annexes(contracts, "b") == ["c"]
    assert _states(contracts)["c"].valid

    assert contracts.relate_documents("b", "drops", "c")
    assert "b drops c stated confirmed" in _edges(contracts)
    state = _states(contracts)["b"]
    assert state.suggestions == []
    assert state.relations[-1].quotes == [ENDS]
    assert _annexes(contracts, "b") == []
    assert not _states(contracts)["c"].valid


def test_an_amendment_ends_an_annex_after_it_is_confirmed(contracts: GraphRAG) -> None:
    _add(contracts, "b", NEW, "The new terms.")
    text = "Letter ends Annex C."
    _add(contracts, "n", "Letter", text, relations=[_is("amends", "b")])
    [suggestion] = _states(contracts)["n"].suggestions
    assert (suggestion.kind, suggestion.target) == ("drops", "c")
    assert _annexes(contracts, "b") == ["c"]
    assert _found(contracts, "b") == "b c n"

    contracts.relate_documents("n", "drops", "c")
    assert _annexes(contracts, "b") == []
    assert _found(contracts, "b") == "b n"
    assert _found(contracts) == "b n"


def test_a_confirmed_suggestion_stays_with_a_changed_text(contracts: GraphRAG) -> None:
    contracts.relate_documents("b", "drops", "c")
    _add(contracts, "b", NEW, "Nothing about annexes.")
    assert _states(contracts)["b"].relations == [
        _is("replaces", "a"),
        _is("drops", "c"),
    ]


def test_a_rejected_suggestion_does_not_come_back(contracts: GraphRAG) -> None:
    assert contracts.unrelate_documents("b", "drops", "c")
    _add(contracts, "b", NEW, f"{ENDS} The rest is new.")
    state = _states(contracts)["b"]
    assert state.suggestions == []
    assert state.rejected == [_is("drops", "c", review="rejected")]
    assert _annexes(contracts, "b") == ["c"]


def test_a_suggestion_can_wait_for_a_document(contracts: GraphRAG) -> None:
    text = "Annex C of 2026 supersedes Annex C."
    report = _add(contracts, "b", NEW, text)
    assert [(item.reason, item.item) for item in report.left_out] == [
        (
            "no document in the graph has this title",
            "Annex C of 2026 replaces Annex C",
        )
    ]
    assert _states(contracts)["b"].suggestions == []
    _add(contracts, "c2", "Annex C of 2026", "The new prices.")
    [suggestion] = _states(contracts)["c2"].suggestions
    assert (suggestion.kind, suggestion.target) == ("replaces", "c")
    assert suggestion.quotes == [text]
    # B has said it, so it goes with B.
    contracts.remove_document("b")
    assert _states(contracts)["c2"].suggestions == []
    assert _edges(contracts) == ["c annex_of a title confirmed"]


def test_a_mention_needs_no_confirmation(contracts: GraphRAG) -> None:
    _add(contracts, "l", "Letter", "Letter cites Contract A.")
    assert "l references a text confirmed" in _edges(contracts)
    assert _states(contracts)["l"].links == ["mentions Contract A (replaced by b)"]


def test_a_removed_fact_is_not_suggested_any_more(
    contracts: GraphRAG, tmp_path: Path
) -> None:
    ends = [{"type": "t01", "name": name} for name in (NEW, "Annex C")]
    entry = {
        "id": "c1",
        "action": "remove",
        "kind": "relation",
        "old": {"relation": "r03", "from": ends[0], "to": ends[1]},
    }
    file = tmp_path / "corrections.jsonl"
    file.write_text(json.dumps(entry) + "\n", encoding="utf-8")
    assert contracts.apply_corrections(file).left_out == []
    assert _states(contracts)["b"].suggestions == []


def test_chunks_that_are_read_later_bring_their_suggestions(build: Build) -> None:
    rag = build(CONTRACTS, FakeExtractor(_read), extractor_enabled=False)
    _add(rag, "a", OLD, "The old terms.")
    _add(rag, "c", ANNEX, "The prices.")
    _add(rag, "b", NEW, ENDS, replaces="a")
    assert _states(rag)["b"].suggestions == []
    assert rag.extract_missing().left_out == []
    assert [r.target for r in _states(rag)["b"].suggestions] == ["c"]


def test_the_report_of_a_later_reading_names_unknown_documents(build: Build) -> None:
    rag = build(CONTRACTS, FakeExtractor(_read), extractor_enabled=False)
    _add(rag, "b", NEW, "Contract B cites Contract Z.", replaces="a")
    report = rag.extract_missing()
    assert [(item.reason, item.item) for item in report.left_out] == [
        ("no document in the graph has this title", "Contract B references Contract Z")
    ]
    assert report.missing_documents == ["a"]


# ── Questions ───────────────────────────────────────────────────────────────
#
# Contract B replaces A from 1 May, and C is an annex of A.  Each text has its own word.

MAY = {"valid_from": "2026-05-01"}
BEFORE, DAY, NEXT_YEAR = "2026-04-30", "2026-07-01", "2027-07-01"


def _found(rag: GraphRAG, source: str = "", **options: Any) -> str:
    """Return the sources of the chunks for a question, e.g. ``"B C"``."""
    options = {"as_of": DAY, "mode": "chunks", **options}
    if source:
        options = {"only": {"source": source}, "include_related": True, **options}
    context = rag.retrieve("Which terms apply?", **options)
    return " ".join(sorted({chunk.source for chunk in context.chunks}))


@pytest.fixture
def table(build: Build) -> GraphRAG:
    """The contracts of the table, without what a row states."""
    rag = build()
    _add(rag, "A")
    _add(rag, "C", relations=[_is("annex_of", "A")])
    _add(rag, "B", replaces="A", **MAY)
    _add(rag, "X")
    return rag


def test_a_new_contract_answers_with_the_annexes_of_the_old_one(
    table: GraphRAG,
) -> None:
    assert _found(table, "B") == "B C"
    assert _found(table, "A") == "A C"
    assert _found(table, "B", as_of=BEFORE) == "B C"
    assert _found(table) == "B C X"
    assert _found(table, as_of=BEFORE) == "A C X"
    assert _found(table, only={"source": "B"}) == "B"


def test_a_new_annex_answers_from_its_first_day(table: GraphRAG) -> None:
    _add(table, "C2", replaces="C", valid_from="2027-01-01")
    assert _found(table, "B") == "B C"
    assert _found(table, "B", as_of=NEXT_YEAR) == "B C2"
    assert _found(table, "A", as_of=NEXT_YEAR) == "A C"
    assert _found(table) == "B C X"
    assert _found(table, as_of=NEXT_YEAR) == "B C2 X"


def test_a_dropped_annex_does_not_answer(table: GraphRAG) -> None:
    table.relate_documents("B", "drops", "C")
    assert _found(table, "B") == "B"
    assert _found(table, "A") == "A C"
    assert _found(table) == "B X"
    assert _found(table, as_of=BEFORE) == "A C X"
    # Another valid contract uses it.
    table.relate_documents("C", "annex_of", "X")
    assert _found(table, "B") == "B"
    assert _found(table) == "B C X"


def test_a_contract_answers_with_its_own_annexes_and_changes(table: GraphRAG) -> None:
    _add(table, "D", relations=[_is("annex_of", "B")])
    _add(table, "N", relations=[_is("amends", "B")])
    assert _found(table, "B") == "B C D N"
    assert _found(table, "C") == "B C"
    assert _found(table, "A") == "A C"


def test_a_question_can_choose_other_relations(table: GraphRAG) -> None:
    _add(table, "R", relations=[_is("references", "X"), _is("translation_of", "B")])
    assert _found(table, "R") == "R"
    assert _found(table, "R", include_related=["references"]) == "R X"
    kinds = ["references", "translation_of"]
    assert _found(table, "R", include_related=kinds) == "B R X"
    with pytest.raises(ValueError, match="include_related"):
        _found(table, include_related=True)


@pytest.mark.parametrize("mode", ["auto", "local", "chunks"])
def test_an_annex_answers_for_its_contract(contracts: GraphRAG, mode: str) -> None:
    question = "What are the prices?"
    options: dict[str, Any] = {"mode": mode, "only": {"source": "b"}}
    context = contracts.retrieve(question, include_related=True, **options)
    assert {chunk.source for chunk in context.chunks} == {"b", "c"}
    documents = {document.source: document.links for document in context.documents}
    assert documents["c"] == ["annex of Contract B, taken over from Contract A"]
    answer = contracts.query(question, include_related=True, **options)
    assert answer.context is not None
    assert {chunk.source for chunk in answer.context.chunks} == {"b", "c"}


def test_a_suggestion_does_not_change_an_answer(contracts: GraphRAG) -> None:
    options: dict[str, Any] = {"only": {"source": "b"}, "include_related": True}
    assert _found(contracts, "b", **options) == "b c"
    contracts.relate_documents("b", "drops", "c")
    assert _found(contracts, "b", **options) == "b"


def test_facts_come_only_from_the_covered_documents(contracts: GraphRAG) -> None:
    _add(contracts, "x", "Contract X", "Contract X cites Contract A.")
    _add(contracts, "c", ANNEX, "Annex C cites Contract A.")

    def facts(**options: Any) -> set[tuple[str, ...]]:
        only = {"source": "b"}
        found = contracts.retrieve("Which papers?", only=only, **options).relations
        return {(hit.source_name, hit.rel_type) for hit in found}

    assert facts() == {(NEW, "ENDS")}
    assert facts(include_related=True) == {(NEW, "ENDS"), ("Annex C", "CITES")}


def test_the_list_says_from_which_contract_an_annex_comes(table: GraphRAG) -> None:
    documents = {d.source: d for d in table.list_documents(as_of=DAY)}
    assert documents["A"].annexes == [Annex(source="C")]
    assert documents["B"].annexes == [Annex(source="C", taken_over_from="A")]
