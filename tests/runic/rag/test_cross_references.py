"""References inside one document, and the chapters of its sections."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from runic.rag.core.config import RagSettings
from runic.rag.core.domain import Block, Extraction, ParsedDocument
from runic.rag.documents.chunking import BlockChunker
from runic.rag.documents.content import ContentLayer, build_content, document_id
from runic.rag.facade import GraphRAG
from runic.rag.ontology.ontology import Ontology
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor


def _heading(*path: str) -> Block:
    return Block(kind="heading", text=path[-1], headings=path)


def _text(text: str, *path: str) -> Block:
    return Block(text=text, headings=path)


def _table(caption: str, *path: str, page: int | None = None) -> Block:
    return Block(
        kind="table", text="Name\nvalve", caption=caption, headings=path, page=page
    )


def _document(*blocks: Block) -> ParsedDocument:
    return ParsedDocument(source="pump.pdf", title="Pump", blocks=list(blocks))


def _layer(*blocks: Block) -> ContentLayer:
    document = _document(*blocks)
    return build_content(document, BlockChunker(size=200).split_document(document))


def _references(layer: ContentLayer) -> list[tuple[str, str, str]]:
    """Return (chunk, target, quote) of each reference, without the document id."""
    root = document_id("pump.pdf")
    return [
        (row["a"].removeprefix(root), row["b"].removeprefix(root), row["quote"])
        for (_, edge, _), rows in layer.edges.items()
        for row in rows
        if edge == "CROSS_REFERENCES"
    ]


def _left_out(layer: ContentLayer) -> list[str]:
    return [item.reason for item in layer.left_out]


SAFETY, DATA = "1 Safety", "2 Data"


def test_sections_tables_and_figures_know_their_number() -> None:
    layer = _layer(
        _heading(SAFETY),
        _text("Switch it off.", SAFETY),
        _heading("Contact"),
        _table("Table 3: Valves", "Contact"),
        Block(kind="figure", text="", caption="Fig. 2: Pump", headings=("Contact",)),
    )
    assert [row["number"] for row in layer.sections] == ["1", None]
    assert [row["number"] for row in layer.elements] == [None, "3", "2"]


def test_a_chunk_leads_to_the_parts_that_it_names() -> None:
    layer = _layer(
        _heading(SAFETY),
        _text("See section 2, Table 3 and Fig. 2.", SAFETY),
        _heading(DATA),
        _text("16 bar.", DATA),
        _table("Table 3: Valves", DATA),
        Block(kind="figure", text="", caption="Fig. 2: Pump", headings=(DATA,)),
    )
    quote = "See section 2, Table 3 and Fig. 2."
    assert _references(layer) == [
        ("-c0", "-s1", quote),
        ("-c0", "-e2", quote),
        ("-c0", "-e3", quote),
    ]
    assert layer.left_out == []


def test_a_chunk_leads_to_a_part_only_once() -> None:
    layer = _layer(
        _heading(SAFETY),
        _text("Open it, see section 2. Close it, see section 2.", SAFETY),
        _heading(DATA),
        _text("16 bar.", DATA),
    )
    assert _references(layer) == [("-c0", "-s1", "Open it, see section 2.")]


def test_a_chunk_does_not_lead_to_its_own_place() -> None:
    layer = _layer(
        _heading(DATA), _text("This is section 2.", DATA), _table("Table 1: A", DATA)
    )
    assert _references(layer) == []
    assert layer.left_out == []


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("See section 7.", "this document has no such part"),
        ("See section 2.", "several parts of this document have this number"),
        ("See section 1 of the manual.", "the part belongs to another document"),
        ("See § 1.", "this document has no such part"),
    ],
)
def test_only_the_one_target_that_fits_is_linked(text: str, reason: str) -> None:
    layer = _layer(
        _text(text),
        _heading(SAFETY),
        _text("Switch it off.", SAFETY),
        _heading(DATA),
        _text("16 bar.", DATA),
        _heading(DATA),
        _text("17 bar.", DATA),
    )
    assert _references(layer) == []
    assert [(i.reason, i.item, i.chunk_id) for i in layer.left_out] == [
        (reason, text, layer.chunks[0].id)
    ]


def test_a_part_of_a_document_that_is_named_is_not_left_out() -> None:
    """The reference leads to the other document, and its quote names the section."""
    layer = _layer(_text("See section 1 of Contract B."), _heading(SAFETY))
    assert _references(layer) == []
    assert layer.left_out == []
    ((name),) = layer.names
    assert name.name == "Contract B"
    assert name.places == {layer.chunks[0].id: "See section 1 of Contract B."}


def test_a_table_that_goes_on_is_one_target() -> None:
    layer = _layer(
        _text("See Table 1."),
        _table("Table 1: Valves", page=1),
        _table("Table 1: Valves", page=2),
    )
    assert [target for _, target, _ in _references(layer)] == ["-e1"]


def test_an_own_annex_is_a_section_and_no_other_document() -> None:
    annex = "Annex A: Prices"
    layer = _layer(
        _text("See Annex A and Annex B."), _heading(annex), _text("7 EUR.", annex)
    )
    assert [target for _, target, _ in _references(layer)] == ["-s0"]
    assert [name.name for name in layer.names] == ["Annex B"]


# ── Chapters ────────────────────────────────────────────────────────────────


def _chapters(*paths: tuple[str, ...]) -> list[str]:
    layer = _layer(*(_heading(*path) for path in paths), _text("The end."))
    titles = {row["id"]: row["title"] for row in layer.sections}
    return [titles[row["chapter_id"]] for row in layer.sections]


def test_each_section_knows_its_chapter() -> None:
    paths = [("A",), ("A", "A1"), ("A", "A1", "A11"), ("B",), ("B", "B1")]
    assert _chapters(*paths) == ["A", "A", "A", "B", "B"]


def test_a_single_top_heading_is_no_chapter() -> None:
    paths = [("T",), ("T", "A"), ("T", "A", "A1"), ("T", "B")]
    assert _chapters(*paths) == ["T", "A", "A", "B"]


def test_a_single_heading_without_others_is_a_chapter() -> None:
    assert _chapters(("T",)) == ["T"]


# ── In the graph ────────────────────────────────────────────────────────────


@pytest.mark.integration
def test_references_are_written_with_their_quote(
    graph_driver: Any, tmp_path: Path
) -> None:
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
    )
    rag.bootstrap_schema()
    document = _document(
        _heading(SAFETY),
        _text("See section 2 and Table 3, not section 9.", SAFETY),
        _heading(DATA),
        _table("Table 3: Valves", DATA),
    )
    for _ in range(2):
        report = rag.ingest_parsed(document)
        rows = graph_driver.execute(
            "MATCH (c:Chunk)-[r:CROSS_REFERENCES]->(t) "
            "RETURN c.seq AS seq, t.number AS number, r.quote AS quote ORDER BY number",
            {},
        ).rows
        quote = "See section 2 and Table 3, not section 9."
        assert [list(row) for row in rows] == [[0, "2", quote], [0, "3", quote]]
        assert [item.reason for item in report.left_out] == [
            "this document has no such part"
        ]
    changed = document.model_copy(update={"blocks": document.blocks[2:]})
    rag.ingest_parsed(changed)
    count = "MATCH ()-[r:CROSS_REFERENCES]->() RETURN count(r) AS n"
    assert graph_driver.execute(count, {}).rows[0][0] == 0
