"""Tests for the pure part of the content layer: blocks, chunks and their nodes."""

from __future__ import annotations

import pytest

from runic.rag.adapters.chunking import BlockChunker, ParagraphChunker
from runic.rag.adapters.documents import parse_markdown
from runic.rag.config import RagSettings
from runic.rag.content import build_content, document_id, locate_chunks
from runic.rag.domain import Block, ParsedDocument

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
    return RagSettings(openai_api_key="sk-test", **changes)  # ty: ignore[invalid-argument-type]


def _document(*blocks: Block, source: str = "pump.pdf") -> ParsedDocument:
    return ParsedDocument(source=source, title="Pump PS-7", blocks=list(blocks))


def test_markdown_headings_become_the_path_of_a_block() -> None:
    document = parse_markdown(_MARKDOWN, source="pump.md")
    assert [block.headings for block in document.blocks] == [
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


def test_block_chunker_never_loses_a_word_of_a_long_line() -> None:
    words = [f"word{n}" for n in range(500)]
    chunks = BlockChunker(size=300).split_document(
        _document(Block(text=" ".join(words)))
    )
    assert " ".join(c.text for c in chunks).split() == words


def test_block_chunker_rejects_a_useless_size() -> None:
    with pytest.raises(ValueError, match="size"):
        BlockChunker(size=0)


def test_chunks_of_a_text_chunker_get_the_place_where_they_begin() -> None:
    document = _document(
        Block(text="First page. " * 30, page=1, headings=("A",)),
        Block(text="Second page. " * 30, page=2, headings=("B",)),
    )
    chunker = ParagraphChunker(_settings(chunk_size=60, chunk_overlap=0))
    text = "\n\n".join(block.text for block in document.blocks)
    chunks = locate_chunks(document, chunker.split(text, source=document.source))
    assert chunks[0].page == 1
    assert chunks[-1].page == 2
    assert chunks[-1].headings == ("B",)
    pages = [c.page or 0 for c in chunks]
    assert pages == sorted(pages)


def test_the_content_layer_links_every_chunk() -> None:
    document = _document(
        Block(text="Intro.", page=1),
        Block(text="Mount the pump.", headings=("2 Setup",), page=1),
        Block(text="Use oil B.", headings=("2 Setup", "2.1 Oil"), page=2),
    )
    layer = build_content(document, BlockChunker(size=200).split_document(document))
    root = document_id("pump.pdf")
    assert layer.document["id"] == root
    assert [s["path"] for s in layer.sections] == ["2 Setup", "2 Setup > 2.1 Oil"]
    assert [s["level"] for s in layer.sections] == [1, 2]
    assert [p["number"] for p in layer.pages] == [1, 2]
    edges = layer.edges
    chunks = [c.id for c in layer.chunks]
    assert [(e["a"], e["b"]) for e in edges["Chunk", "NEXT_CHUNK", "Chunk"]] == [
        (chunks[0], chunks[1]),
        (chunks[1], chunks[2]),
    ]
    # The first chunk stands under no heading, so it belongs to the document.
    assert [
        (e["a"], e["b"]) for e in edges["ContentDocument", "HAS_CHUNK", "Chunk"]
    ] == [(root, chunks[0])]
    assert len(edges["ContentPage", "HAS_CHUNK", "Chunk"]) == 3
    assert len(edges["ContentSection", "HAS_SECTION", "ContentSection"]) == 1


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
