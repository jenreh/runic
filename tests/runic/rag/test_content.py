"""Tests for the pure part of the content layer: blocks, chunks and their nodes."""

from __future__ import annotations

from typing import Any

import pytest

from runic.rag.core.config import RagSettings
from runic.rag.core.domain import Block, Chunk, ParsedDocument
from runic.rag.documents.chunking import BlockChunker, ParagraphChunker
from runic.rag.documents.content import (
    ContentLayer,
    build_content,
    document_id,
    embedding_text,
    locate_chunks,
)
from runic.rag.documents.parsing import parse_markdown
from tests.runic.rag.settings_helpers import grouped

_MARKDOWN = """# Pump station

Intro text.

## 2 Setup

Mount the pump.

### 2.1 Oil

Use oil B.

```
# not a heading
```
"""


def _settings(**changes: object) -> RagSettings:
    return RagSettings(**grouped(openai_api_key="sk-test", **changes))


def _document(*blocks: Block, source: str = "pump.pdf") -> ParsedDocument:
    return ParsedDocument(source=source, title="Pump PS-7", blocks=list(blocks))


def test_markdown_headings_become_the_path_of_a_block() -> None:
    document = parse_markdown(_MARKDOWN, source="pump.md")
    assert [block.headings for block in document.blocks if block.kind == "heading"] == [
        ("Pump station",),
        ("Pump station", "2 Setup"),
        ("Pump station", "2 Setup", "2.1 Oil"),
    ]
    assert document.title == "Pump station"
    assert "# not a heading" in document.blocks[-1].text


def test_block_chunker_keeps_page_section_and_order() -> None:
    document = _document(
        Block(text="Mount the pump.", headings=("2 Setup",), page=4),
        Block(text="Use oil B.", headings=("2.1 Oil",), page=5),
    )
    chunks = BlockChunker(size=200).split_document(document)
    assert [(c.seq, c.page, c.headings) for c in chunks] == [
        (0, 4, ("2 Setup",)),
        (1, 5, ("2 Setup", "2.1 Oil")),
    ]
    assert len({c.id for c in chunks}) == 2


def test_every_part_of_a_long_table_has_the_header() -> None:
    rows = "\n".join(f"P-{n} | {n} bar" for n in range(200))
    document = _document(Block(text=f"Pump | Pressure\n{rows}", kind="table"))
    chunks = BlockChunker(size=400).split_document(document)
    assert len(chunks) > 3
    assert all(c.text.startswith("Pump | Pressure\n") for c in chunks)
    assert sum(c.text.count(" bar") for c in chunks) == 200


def _long_table(**changes: Any) -> Block:
    rows = [f"P-{n} | {n}" for n in range(100)]
    fields: dict[str, Any] = {
        "text": "\n".join(["Pump | Pressure", "Tag | bar", *rows]),
        "kind": "table",
        "caption": "Table 1: Pressures",
        "header_lines": 2,
    }
    return Block(**fields | changes)


def test_every_part_of_a_long_table_has_the_caption_and_all_header_lines() -> None:
    chunks = BlockChunker(size=200).split_document(_document(_long_table()))
    head = "Table 1: Pressures\nPump | Pressure\nTag | bar\n"
    assert len(chunks) > 3
    assert all(c.text.startswith(head) for c in chunks)
    rows = [line for c in chunks for line in c.text.removeprefix(head).splitlines()]
    assert rows == [f"P-{n} | {n}" for n in range(100)]
    assert {(c.kind, c.blocks) for c in chunks} == {("table", (0,))}


def test_a_table_without_a_header_repeats_only_its_caption() -> None:
    table = _long_table(header_lines=0)
    chunks = BlockChunker(size=200).split_document(_document(table))
    assert all(c.text.startswith("Table 1: Pressures\n") for c in chunks)
    assert sum(c.text.count("Pump | Pressure") for c in chunks) == 1


def test_a_header_longer_than_a_chunk_is_not_repeated() -> None:
    table = _long_table(text="\n".join(["name | " * 60, *["P | 1"] * 50]), caption="")
    chunks = BlockChunker(size=200).split_document(_document(table))
    assert sum(c.text.count("name") for c in chunks) == 60
    assert all(len(c.text) <= 200 for c in chunks)


def test_a_long_header_still_stands_above_at_least_one_row() -> None:
    header = " | ".join(["column"] * 20)
    table = _long_table(text="\n".join([header, *["P | 1"] * 50]), header_lines=1)
    chunks = BlockChunker(size=200).split_document(_document(table))
    head = f"Table 1: Pressures\n{header}\n"
    assert all(c.text.startswith(head) and "P | 1" in c.text for c in chunks)
    assert sum(c.text.count("P | 1") for c in chunks) == 50


# ── Paragraphs that share a chunk ───────────────────────────────────────────


def _split(*blocks: Block, size: int = 100) -> list[tuple[str, tuple[int, ...]]]:
    chunks = BlockChunker(size=size).split_document(_document(*blocks))
    return [(c.text, c.blocks) for c in chunks]


def _heading(*path: str, page: int | None = None) -> Block:
    return Block(text=path[-1], headings=path, kind="heading", page=page)


def test_short_paragraphs_of_a_section_share_a_chunk() -> None:
    assert _split(
        _heading("Safety"),
        Block(text="Switch it off.", headings=("Safety",)),
        Block(text="- wait\n- check", headings=("Safety",)),
    ) == [("Switch it off.\n\n- wait\n- check", (1, 2))]


def test_a_chunk_never_crosses_a_section_or_a_page() -> None:
    assert _split(
        Block(text="Intro.", page=1),
        _heading("A", page=1),
        Block(text="One.", headings=("A",), page=1),
        Block(text="Two.", headings=("A",), page=2),
        _heading("A", page=2),
        Block(text="Three.", headings=("A",), page=2),
        Block(text="Four.", headings=("A", "B"), page=2),
    ) == [
        ("Intro.", (0,)),
        ("One.", (2,)),
        ("Two.", (3,)),
        ("Three.", (5,)),
        ("Four.", (6,)),
    ]


def test_a_table_and_a_figure_have_chunks_of_their_own() -> None:
    assert _split(
        Block(text="Before."),
        Block(text="A | B\n1 | 2", kind="table", caption="Table 1"),
        Block(text="Between."),
        Block(text="", kind="figure", caption="The pump"),
        Block(text="After."),
    ) == [
        ("Before.", (0,)),
        ("Table 1\nA | B\n1 | 2", (1,)),
        ("Between.", (2,)),
        ("The pump", (3,)),
        ("After.", (4,)),
    ]


def test_a_figure_without_a_text_does_not_cut_the_text_around_it() -> None:
    logo = Block(text="", kind="figure")
    assert _split(Block(text="One."), logo, Block(text="Two.")) == [
        ("One.\n\nTwo.", (0, 2))
    ]


def test_text_that_is_at_most_half_longer_stays_whole() -> None:
    first, second = Block(text="a" * 70), Block(text="b" * 78)
    assert [blocks for _, blocks in _split(first, second)] == [(0, 1)]
    third = Block(text="c" * 10)
    assert [blocks for _, blocks in _split(first, second, third)] == [(0,), (1, 2)]


def test_a_paragraph_is_only_cut_if_it_is_much_too_long() -> None:
    paragraph = Block(text="word " * 28)
    longer = Block(text="more " * 40)
    parts = _split(Block(text="Begin."), paragraph, longer, Block(text="End."))
    assert parts[:2] == [("Begin.", (0,)), (("word " * 28).strip(), (1,))]
    assert [blocks for _, blocks in parts[2:]] == [(2,), (2,), (3,)]
    assert " ".join(text for text, _ in parts).split().count("more") == 40


def test_a_document_with_only_headings_has_no_chunk() -> None:
    assert _split(_heading("A"), _heading("A", "B")) == []


def test_block_chunker_never_loses_a_word_of_a_long_line() -> None:
    words = [f"word{n}" for n in range(500)]
    chunks = BlockChunker(size=300).split_document(
        _document(Block(text=" ".join(words)))
    )
    assert " ".join(c.text for c in chunks).split() == words


def test_block_chunker_rejects_a_useless_size() -> None:
    with pytest.raises(ValueError, match="size"):
        BlockChunker(size=0)


def _located(document: ParsedDocument, size: int, overlap: int = 0) -> list[Chunk]:
    chunker = ParagraphChunker(_settings(chunk_size=size, chunk_overlap=overlap))
    text = "\n\n".join(block.full_text for block in document.blocks)
    return locate_chunks(document, chunker.split(text, source=document.source))


def _chunks(*texts: str) -> list[Chunk]:
    return [
        Chunk(id=str(n), text=text, seq=n, source="x") for n, text in enumerate(texts)
    ]


def test_chunks_of_a_text_chunker_get_the_place_where_they_begin() -> None:
    document = _document(
        Block(text="First page. " * 30, page=1, headings=("A",)),
        Block(text="Second page. " * 30, page=2, headings=("B",)),
    )
    chunks = _located(document, size=60)
    assert chunks[0].page == 1
    assert chunks[-1].page == 2
    assert chunks[-1].headings == ("B",)
    pages = [c.page or 0 for c in chunks]
    assert pages == sorted(pages)


def test_a_chunk_of_a_text_chunker_knows_its_first_and_its_last_block() -> None:
    document = _document(
        Block(text="The oil is in the oil tank."),
        _heading("oil", page=2),
        Block(text="Use oil B.", headings=("oil",), page=2),
        Block(text="", kind="figure"),
        Block(text="1 | 2", kind="table", caption="Table 1", headings=("oil",)),
        Block(text="The end.", headings=("oil",)),
    )
    texts = [
        "The oil is in the oil tank.",
        "oil\n\nUse oil B.\n\nTable 1\n1 | 2",
        "The end.",
    ]
    chunks = locate_chunks(document, _chunks(*texts))
    assert [(c.blocks, c.kind, c.page, c.headings) for c in chunks] == [
        ((0,), "text", None, ()),
        ((1, 2, 4), "text", 2, ("oil",)),
        ((5,), "text", None, ("oil",)),
    ]


@pytest.mark.parametrize("overlap", [0, 20])
def test_no_block_is_left_without_a_chunk(overlap: int) -> None:
    texts = [f"Step {n}. " + "Turn the key. " * (n % 5) for n in range(60)]
    document = _document(*[Block(text=text) for text in texts])
    chunks = _located(document, size=50, overlap=overlap)
    assert {position for c in chunks for position in c.blocks} == set(range(60))
    for chunk in chunks:
        assert all(texts[n].split()[1] in chunk.text for n in chunk.blocks[1:])


def test_a_chunker_that_changes_the_text_still_finds_the_place() -> None:
    document = _document(
        Block(text="One."),
        Block(text="Two."),
        Block(text="Three."),
        Block(text="Four."),
    )
    texts = ["One.", "Two.\nNOTE\nThree.", "nothing of it", ""]
    chunks = _chunks(*texts)
    located = locate_chunks(document, chunks)
    assert [c.blocks for c in located] == [(0,), (1, 2), (1,), (1,)]
    assert locate_chunks(_document(), chunks)[0].blocks == ()


def _layer(*blocks: Block, size: int = 200) -> ContentLayer:
    document = _document(*blocks)
    return build_content(document, BlockChunker(size=size).split_document(document))


def _edges(layer: ContentLayer, *edge: str) -> list[tuple[str, str]]:
    """Return the ends of all edges of one kind, without the id of the document."""
    rows = [
        (row["a"], row["b"])
        for (source, name, target), found in layer.edges.items()
        for row in found
        if (source.removeprefix("Content"), name, target.removeprefix("Content"))
        == edge
    ]
    root = document_id("pump.pdf")
    return [(a.removeprefix(root), b.removeprefix(root)) for a, b in rows]


def test_the_content_layer_links_every_chunk() -> None:
    layer = _layer(
        Block(text="Intro.", page=1),
        Block(text="Mount the pump.", headings=("2 Setup",), page=1),
        Block(text="Use oil B.", headings=("2 Setup", "2.1 Oil"), page=2),
    )
    assert layer.document["id"] == document_id("pump.pdf")
    assert [s["path"] for s in layer.sections] == ["2 Setup", "2 Setup > 2.1 Oil"]
    assert [s["level"] for s in layer.sections] == [1, 2]
    assert [p["number"] for p in layer.pages] == [1, 2]
    assert _edges(layer, "Chunk", "NEXT_CHUNK", "Chunk") == [
        ("-c0", "-c1"),
        ("-c1", "-c2"),
    ]
    # The first chunk stands under no heading, so it belongs to the document.
    assert _edges(layer, "Document", "HAS_CHUNK", "Chunk") == [("", "-c0")]
    assert _edges(layer, "Page", "HAS_CHUNK", "Chunk") == [
        ("-p1", "-c0"),
        ("-p1", "-c1"),
        ("-p2", "-c2"),
    ]
    assert _edges(layer, "Section", "HAS_SECTION", "Section") == [("-s0", "-s1")]


def test_paragraphs_tables_and_figures_are_elements_in_reading_order() -> None:
    box = (0.1, 0.2, 0.9, 0.3)
    layer = _layer(
        Block(text="Intro.", page=1),
        _heading("Data", page=2),
        Block(text="A | B", kind="table", caption="Table 1", bbox=box, page=2),
        Block(text="", kind="figure", headings=("Data",), page=2),
        Block(text=" "),
    )
    source = "pump.pdf"
    root = document_id(source)
    assert layer.elements == [
        {
            "id": f"{root}-e{n}",
            "kind": kind,
            "text": text,
            "caption": caption,
            "number": "1" if caption else None,
            "page": page,
            "bbox": bbox,
            "description": "",
            "described_by": None,
            "seq": n,
            "source": source,
        }
        for n, (kind, text, caption, page, bbox) in enumerate(
            [
                ("text", "Intro.", "", 1, None),
                ("table", "A | B", "Table 1", 2, list(box)),
                ("figure", "", "", 2, None),
            ]
        )
    ]
    assert _edges(layer, "Element", "NEXT_ELEMENT", "Element") == [
        ("-e0", "-e1"),
        ("-e1", "-e2"),
    ]
    # The table has no heading of its own, so it belongs to the document.
    assert _edges(layer, "Document", "HAS_ELEMENT", "Element") == [
        ("", "-e0"),
        ("", "-e1"),
    ]
    assert _edges(layer, "Section", "HAS_ELEMENT", "Element") == [("-s0", "-e2")]


def test_paragraphs_and_chunks_are_many_to_many() -> None:
    layer = _layer(Block(text="One."), Block(text="Two."), Block(text="a b " * 150))
    assert _edges(layer, "Element", "HAS_CHUNK", "Chunk") == [
        ("-e0", "-c0"),
        ("-e1", "-c0"),
        ("-e2", "-c1"),
        ("-e2", "-c2"),
        ("-e2", "-c3"),
    ]
    assert len(_edges(layer, "Document", "HAS_CHUNK", "Chunk")) == 4


def test_two_sections_with_the_same_title_are_two_nodes() -> None:
    layer = _layer(
        _heading("Pump"),
        _heading("Pump", "Oil"),
        Block(text="Oil of the pump.", headings=("Pump", "Oil")),
        _heading("Pump"),
        _heading("Pump", "Oil"),
        Block(text="Oil of the other pump.", headings=("Pump", "Oil")),
        _heading("Empty"),
    )
    assert [(s["title"], s["level"], s["seq"]) for s in layer.sections] == [
        ("Pump", 1, 0),
        ("Oil", 2, 1),
        ("Pump", 1, 2),
        ("Oil", 2, 3),
        ("Empty", 1, 4),
    ]
    assert _edges(layer, "Section", "HAS_SECTION", "Section") == [
        ("-s0", "-s1"),
        ("-s2", "-s3"),
    ]
    assert _edges(layer, "Section", "HAS_CHUNK", "Chunk") == [
        ("-s1", "-c0"),
        ("-s3", "-c1"),
    ]


def test_sections_under_the_same_heading_follow_each_other() -> None:
    layer = _layer(
        _heading("A"),
        _heading("A", "A1"),
        _heading("A", "A2"),
        _heading("B"),
        _heading("B", "B1"),
    )
    assert _edges(layer, "Section", "NEXT_SECTION", "Section") == [
        ("-s1", "-s2"),
        ("-s0", "-s3"),
    ]


def test_without_heading_blocks_the_path_says_which_section_it_is() -> None:
    layer = _layer(
        Block(text="One.", headings=("A",)),
        Block(text="Two.", headings=("B", "C")),
        Block(text="Three.", headings=("A",)),
    )
    assert [s["path"] for s in layer.sections] == ["A", "B", "B > C"]
    assert _edges(layer, "Section", "HAS_CHUNK", "Chunk") == [
        ("-s0", "-c0"),
        ("-s2", "-c1"),
        ("-s0", "-c2"),
    ]


def test_a_chunk_belongs_to_every_section_and_page_of_its_blocks() -> None:
    document = _document(
        Block(text="One.", headings=("A",), page=1),
        _heading("B", page=1),
        Block(text="Two.", headings=("B",), page=2),
        _heading("C", page=2),
    )
    (chunk,) = _located(document, size=100)
    layer = build_content(document, [chunk])
    assert _edges(layer, "Section", "HAS_CHUNK", "Chunk") == [
        ("-s0", chunk.id),
        ("-s1", chunk.id),
    ]
    assert _edges(layer, "Page", "HAS_CHUNK", "Chunk") == [
        ("-p1", chunk.id),
        ("-p2", chunk.id),
    ]


def test_a_chunk_without_blocks_belongs_to_the_section_of_its_headings() -> None:
    chunk = Chunk(id="c", text="x", seq=0, source="x", headings=("A",), page=3)
    layer = build_content(_document(), [chunk])
    assert _edges(layer, "Section", "HAS_CHUNK", "Chunk") == [("-s0", "c")]
    assert _edges(layer, "Page", "HAS_CHUNK", "Chunk") == [("-p3", "c")]


def test_the_hash_changes_with_the_text_and_with_the_version() -> None:
    one = _document(Block(text="Use oil B."))
    two = _document(Block(text="Use oil C."))
    chunker = BlockChunker(size=200)

    def digest(document: ParsedDocument, version: str = "") -> object:
        layer = build_content(
            document, chunker.split_document(document), version=version
        )
        return layer.document["text_hash"]

    assert digest(one) == digest(one)
    assert digest(one) != digest(two)
    assert digest(one) != digest(one, version="0.2.0")


def test_the_hash_changes_with_the_blocks_too() -> None:
    def digest(*blocks: Block) -> object:
        return _layer(*blocks).document["text_hash"]

    one = Block(text="One.\n\nTwo.")
    assert digest(one) != digest(Block(text="One."), Block(text="Two."))
    assert digest(one) != digest(one, Block(text="", kind="figure"))
    assert digest(one) != digest(one, _heading("Empty"))


# ── The text for the embedding ──────────────────────────────────────────────


def _chunk(*headings: str, title: str = "Pump PS-7") -> Chunk:
    return Chunk(
        id="c", text="16 bar", seq=0, source="p", title=title, headings=headings
    )


def test_the_embedding_knows_the_document_and_the_chapter() -> None:
    chunk = _chunk("2 Data", "2.1 Pressures")
    assert embedding_text(chunk) == "Pump PS-7\n2 Data > 2.1 Pressures\n16 bar"
    assert chunk.text == "16 bar"


@pytest.mark.parametrize("first", ["Pump PS-7", "pump  ps-7"])
def test_a_first_heading_that_is_the_title_is_not_embedded_twice(first: str) -> None:
    assert embedding_text(_chunk(first, "2 Data")) == "Pump PS-7\n2 Data\n16 bar"
    assert embedding_text(_chunk(first)) == "Pump PS-7\n16 bar"


def test_only_the_first_heading_can_be_the_title() -> None:
    text = embedding_text(_chunk("Overview", "Pump PS-7"))
    assert text == "Pump PS-7\nOverview > Pump PS-7\n16 bar"


def test_the_embedding_can_have_less_context() -> None:
    chunk = _chunk("Pump PS-7", "2 Data")
    assert embedding_text(chunk, "section") == "Pump PS-7 > 2 Data\n16 bar"
    assert embedding_text(chunk, "none") == "16 bar"


def test_a_chunk_without_a_place_is_embedded_as_it_is() -> None:
    assert embedding_text(_chunk(title="")) == "16 bar"


def test_the_hash_knows_the_version_of_the_structure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _layer(Block(text="a")).document["text_hash"]
    monkeypatch.setattr("runic.rag.documents.content.STRUCTURE_VERSION", "next")
    assert _layer(Block(text="a")).document["text_hash"] != before
