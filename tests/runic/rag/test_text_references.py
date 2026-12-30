"""References from the text of one document to another one.

The contracts are invented.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from runic.rag.core.config import RagSettings
from runic.rag.core.domain import (
    Answer,
    Block,
    DocumentName,
    DocumentRelation,
    Extraction,
    ParsedDocument,
    RetrievalContext,
    StoredDocument,
)
from runic.rag.facade import GraphRAG
from runic.rag.ontology.ontology import Ontology
from runic.rag.versions.relations import FoundRelations, find_relations
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

TODAY = date(2026, 12, 30)
SEVERAL = "several documents in the graph have this title"
NO_DOCUMENT = "no document in the graph has this title"


def _is(kind: str, target: str, **more: Any) -> DocumentRelation:
    return DocumentRelation(kind=kind, target=target, **more)


def _doc(
    source: str, title: str, *relations: DocumentRelation, **metadata: Any
) -> StoredDocument:
    return StoredDocument(
        source=source,
        title=title,
        relations=[r for r in relations if r.review == "confirmed"],
        rejected=[r for r in relations if r.review == "rejected"],
        metadata=metadata,
    )


def _name(name: str, kind: Any = "name", chunk: str = "c1") -> DocumentName:
    return DocumentName(name=name, kind=kind, places={chunk: f"see {name}"})


def _find(
    documents: list[StoredDocument], *names: DocumentName, said_by: str = "x"
) -> FoundRelations:
    return find_relations(documents, names={said_by: names}, today=TODAY)


def _targets(found: FoundRelations, said_by: str = "x") -> list[str]:
    return [r.target for r in found.relations[said_by] if r.kind == "references"]


# ── Which document a name means ─────────────────────────────────────────────


def test_a_name_leads_to_the_document_with_this_title() -> None:
    found = _find([_doc("x", "Letter"), _doc("b", "Contract B")], _name("contract  B"))
    assert found.relations["x"] == [
        _is(
            "references",
            "b",
            method="text",
            quotes=["see contract  B"],
            sources=["c1"],
        )
    ]
    assert found.missing_for("x") == []


def test_all_places_of_one_document_are_one_relation() -> None:
    found = _find(
        [_doc("x", "Letter"), _doc("b", "Contract B")],
        _name("Contract B", chunk="c2"),
        _name("Contract B", "title", chunk="c1"),
    )
    ((relation),) = found.relations["x"]
    assert relation.sources == ["c1", "c2"]


def test_a_name_without_a_document_is_missing() -> None:
    found = _find([_doc("x", "Letter")], _name("Contract B"), _name("Annex A"))
    assert found.relations["x"] == []
    assert found.missing_for("x") == ["Contract B", "Annex A"]
    assert found.left_out == {}


def test_nobody_waits_for_a_standard_or_an_old_title() -> None:
    found = _find(
        [_doc("x", "Letter")], _name("ISO 9001", "standard"), _name("Old", "title")
    )
    assert found.missing_for("x") == []
    ((left_out),) = found.left_out["x"]
    assert (left_out.reason, left_out.item) == (NO_DOCUMENT, "ISO 9001")
    assert left_out.chunk_id == "c1"


def test_a_standard_in_the_graph_is_a_document() -> None:
    documents = [_doc("x", "Letter"), _doc("i", "ISO 9001")]
    assert _targets(_find(documents, _name("ISO 9001", "standard"))) == ["i"]


def test_a_document_does_not_refer_to_itself() -> None:
    documents = [_doc("x", "Annex C to Contract A"), _doc("y", "Annex C")]
    found = _find(documents, _name("Annex C"), _name("Annex C to Contract A"))
    assert _targets(found) == []
    assert found.missing_for("x") == []


def test_a_short_name_means_an_annex_of_this_document_first() -> None:
    documents = [
        _doc("x", "Contract X"),
        _doc("own", "Annex A to Contract X"),
        _doc("other", "Annex A"),
    ]
    assert _targets(_find(documents, _name("Annex A"))) == ["own"]
    assert _targets(_find([documents[0], documents[2]], _name("Annex A"))) == ["other"]


def test_an_annex_can_be_named_with_its_contract() -> None:
    documents = [
        _doc("x", "Letter"),
        _doc("b", "Contract B"),
        _doc("a", "Annex A - Prices to Contract B"),
        _doc("c", "Annex A to Contract C"),
    ]
    found = _find(documents, _name("Annex A to Contract B"))
    assert _targets(found) == ["a"]
    found = _find(documents[:2], _name("Annex A to Contract B"))
    assert found.missing_for("x") == ["Annex A to Contract B"]


@pytest.mark.parametrize(
    ("start", "target"), [("2026-01-01", "b2"), ("2027-06-01", "b1")]
)
def test_of_several_versions_the_valid_one_counts(start: str, target: str) -> None:
    documents = [
        _doc("x", "Letter"),
        _doc("b1", "Contract B"),
        _doc("b2", "Contract B", _is("replaces", "b1"), valid_from=start),
    ]
    assert _targets(_find(documents, _name("Contract B"))) == [target]


def test_the_valid_version_of_an_annex_counts() -> None:
    documents = [
        _doc("x", "Contract X"),
        _doc("a1", "Annex A", _is("annex_of", "x")),
        _doc("a2", "Annex A", _is("replaces", "a1")),
        _doc("other", "Annex A"),
    ]
    assert _targets(_find(documents, _name("Annex A"))) == ["a2"]


def test_different_documents_with_one_title_are_not_guessed() -> None:
    documents = [
        _doc("x", "Letter"),
        _doc("b1", "Contract B"),
        _doc("b2", "Contract B"),
    ]
    found = _find(documents, _name("Contract B"))
    assert _targets(found) == []
    assert [(i.reason, i.item) for i in found.left_out["x"]] == [
        (SEVERAL, "Contract B")
    ]
    assert found.missing_for("x") == []


def test_a_reference_exists_beside_another_relation() -> None:
    documents = [_doc("x", "Paper", _is("annex_of", "b")), _doc("b", "Contract B")]
    found = _find(documents, _name("Contract B"))
    assert [r.kind for r in found.relations["x"]] == ["annex_of", "references"]


def test_a_reference_goes_away_with_its_text() -> None:
    old = _is("references", "b", method="text", quotes=["q"], sources=["c1"])
    found = _find([_doc("x", "Letter", old), _doc("b", "Contract B")])
    assert found.relations["x"] == []


def test_a_rejected_reference_does_not_come_back() -> None:
    no = _is("references", "b", review="rejected")
    documents = [_doc("x", "Letter", no), _doc("b", "Contract B")]
    assert _find(documents, _name("Contract B")).relations["x"] == [no]


def test_a_stated_reference_stays_stated() -> None:
    documents = [_doc("x", "Letter", _is("references", "b")), _doc("b", "Contract B")]
    ((relation),) = _find(documents, _name("Contract B")).relations["x"]
    assert (relation.method, relation.sources) == ("stated", ["c1"])


# ── In the graph ────────────────────────────────────────────────────────────


class _Echo:
    """A synthesizer that only returns what it was given."""

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        return Answer(text=query, context=context)


type Add = Callable[..., Any]


@pytest.fixture
def rag(graph_driver: Any, tmp_path: Path) -> GraphRAG:
    settings = RagSettings(
        _env_file=None,
        embedding={"dim": 16, "api_key": "sk-test"},
        llm={"api_key": "sk-test"},
        cache_dir=str(tmp_path / "cache"),
        **rag_connection(graph_driver),
    )
    rag = GraphRAG.with_defaults(
        graph_driver,
        settings=settings,
        ontology=Ontology.default(),
        extractor=FakeExtractor(lambda _: Extraction()),
        embedder=FakeEmbedder(16),
        synthesizer=_Echo(),
    )
    rag.bootstrap_schema()
    return rag


def _add(rag: GraphRAG, source: str, title: str, *texts: str, **more: Any) -> Any:
    blocks = [Block(text=text, page=n) for n, text in enumerate(texts, 1)]
    document = ParsedDocument(source=source, title=title, blocks=blocks)
    return rag.ingest_parsed(document, **more)


def _edges(rag: GraphRAG) -> list[tuple[Any, ...]]:
    rows = rag._store._driver.execute(  # noqa: SLF001
        "MATCH (a:ContentDocument)-[r:RELATED_DOCUMENT]->(b:ContentDocument) "
        "RETURN a.source AS source, r.kind AS kind, b.source AS target, "
        "r.method AS method, r.quotes AS quotes",
        {},
    ).rows
    return sorted((*row[:4], list(row[4] or [])) for row in rows)


def _listed(rag: GraphRAG) -> dict[str, StoredDocument]:
    return {document.source: document for document in rag.list_documents()}


QUOTE = "Die Preise gelten gemäß Vertrag B."
EDGE = ("x", "references", "b", "text", [QUOTE])


@pytest.mark.integration
def test_a_reference_waits_for_its_document(rag: GraphRAG) -> None:
    """Success criterion 8 of the concept."""
    report = _add(rag, "x", "Brief", QUOTE)
    assert report.missing_documents == ["Vertrag B"]
    assert _listed(rag)["x"].missing == ["Vertrag B"]
    assert _edges(rag) == []

    _add(rag, "b", "Vertrag B", "Ein Preis.")
    assert _edges(rag) == [EDGE]
    ((relation),) = _listed(rag)["x"].relations
    chunk = rag._store._driver.execute(  # noqa: SLF001
        "MATCH (c:Chunk {source: 'x'}) RETURN c.id AS id", {}
    ).rows[0][0]
    assert relation.sources == [chunk]
    assert _listed(rag)["x"].missing == []

    _add(rag, "b", "Vertrag B", "Ein anderer Preis.")
    assert _edges(rag) == [EDGE]
    assert all(document.valid for document in rag.list_documents())

    rag.remove_document("b")
    assert _edges(rag) == []
    assert _listed(rag)["x"].missing == ["Vertrag B"]


@pytest.mark.integration
def test_a_referenced_document_stays_outdated(rag: GraphRAG) -> None:
    _add(rag, "b1", "Vertrag B1", "Ein Preis.")
    _add(rag, "b2", "Vertrag B2", "Ein Preis.", replaces="b1")
    _add(rag, "x", "Brief", "Siehe Vertrag B1.")
    states = {source: document.valid for source, document in _listed(rag).items()}
    assert states == {"b1": False, "b2": True, "x": True}


@pytest.mark.integration
def test_the_title_of_a_new_document_is_searched_in_all_texts(rag: GraphRAG) -> None:
    first, second = "Lies die Prüfanweisung Süd.", "Die PRÜFANWEISUNG Süd gilt."
    _add(rag, "x", "Brief", first, "Etwas anderes.", second)
    assert _edges(rag) == []
    assert _listed(rag)["x"].missing == []
    _add(rag, "p", "Prüfanweisung Süd", "Prüfe alles.")
    assert _edges(rag) == [("x", "references", "p", "text", [first, second])]
    # A document that comes later finds the title too.
    _add(rag, "y", "Notiz", first)
    assert ("y", "references", "p", "text", [first]) in _edges(rag)


@pytest.mark.integration
def test_a_longer_title_takes_the_place_of_a_shorter_one(rag: GraphRAG) -> None:
    _add(rag, "m", "Pump Manual", "Text.")
    _add(rag, "x", "Letter", "The Pump Manual 2 says it.")
    assert [edge[2] for edge in _edges(rag)] == ["m"]
    _add(rag, "m2", "Pump Manual 2", "Text.")
    assert [edge[:3] for edge in _edges(rag)] == [("x", "references", "m2")]


@pytest.mark.integration
def test_a_changed_text_has_new_references(rag: GraphRAG) -> None:
    _add(rag, "b", "Vertrag B", "Ein Preis.")
    _add(rag, "c", "Vertrag C", "Ein Preis.")
    _add(rag, "x", "Brief", "Siehe Vertrag B.")
    _add(rag, "x", "Brief", "Siehe Vertrag C.")
    assert [edge[:3] for edge in _edges(rag)] == [("x", "references", "c")]
    _add(rag, "x", "Brief", "Nichts.")
    assert _edges(rag) == []


@pytest.mark.integration
def test_the_same_file_again_changes_nothing(rag: GraphRAG) -> None:
    for _ in range(2):
        _add(rag, "b", "Vertrag B", "Ein Preis.")
        _add(rag, "x", "Brief", QUOTE)
        assert _edges(rag) == [EDGE]


@pytest.mark.integration
def test_a_table_and_a_section_of_another_document_lead_to_it(rag: GraphRAG) -> None:
    quote = "Es gilt Abschnitt 4.2 des Vertrags B."
    _add(rag, "b", "Vertrag B", "Ein Preis.")
    report = _add(rag, "x", "Brief", quote)
    assert _edges(rag) == [("x", "references", "b", "text", [quote])]
    assert report.left_out == []


@pytest.mark.integration
def test_a_question_can_follow_references_and_names_the_successor(
    rag: GraphRAG,
) -> None:
    _add(rag, "b1", "Vertrag B1", "Ein Preis.")
    _add(rag, "b2", "Vertrag B2", "Ein Preis.", replaces="b1")
    _add(rag, "x", "Brief", "Siehe Vertrag B1.")
    context = rag.retrieve("Preis", mode="chunks")
    links = {document.source: document.links for document in context.documents}
    assert links["x"] == ["mentions Vertrag B1 (replaced by b2)"]
    context = rag.retrieve(
        "Preis",
        mode="chunks",
        only={"source": "b2"},
        include_related=["references", "replaces"],
        include_outdated=True,
    )
    assert {chunk.source for chunk in context.chunks} == {"b1", "b2"}


@pytest.mark.integration
def test_a_rejected_reference_stays_away(rag: GraphRAG) -> None:
    _add(rag, "b", "Vertrag B", "Ein Preis.")
    _add(rag, "x", "Brief", QUOTE)
    assert rag.unrelate_documents("x", "references", "b")
    _add(rag, "x", "Brief", QUOTE, "Noch etwas.")
    assert _edges(rag) == []
