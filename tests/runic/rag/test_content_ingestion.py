"""The content layer is written for every document, also without an ontology file."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from runic.rag.core.concurrency import ContentCache
from runic.rag.core.config import RagSettings
from runic.rag.core.domain import Block, ExtractedEntity, Extraction, ParsedDocument
from runic.rag.documents.chunking import BlockChunker, ParagraphChunker
from runic.rag.extraction.resolution import TwoStageResolver
from runic.rag.graph.store import GraphStore
from runic.rag.ingestion.service import IngestionService
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

pytestmark = pytest.mark.integration


@pytest.fixture
def built(graph_driver: Any, tmp_path: Path) -> tuple[IngestionService, GraphStore]:
    settings = RagSettings(
        embedding={"dim": 16, "api_key": "sk-test"},
        llm={"api_key": "sk-test"},
        cache_dir=str(tmp_path / "cache"),
        chunking={"size": 40, "overlap": 0},
        **rag_connection(graph_driver),
    )
    store = GraphStore(graph_driver, settings)
    store.bootstrap_schema()

    def read(chunk: Any) -> Extraction:
        names = [n for n in ("Alice", "Berlin") if n in chunk.text]
        return Extraction(
            entities=[ExtractedEntity(name=n, type="Person") for n in names]
        )

    service = IngestionService(
        store,
        ParagraphChunker(settings),
        FakeExtractor(read),
        FakeEmbedder(16),
        TwoStageResolver(settings),
        settings=settings,
    )
    return service, store


def _rows(store: GraphStore, cypher: str) -> list[list[Any]]:
    return [list(row) for row in store._driver.execute(cypher, {}).rows]  # noqa: SLF001


def test_plain_text_gets_a_document_and_neighbours(built: Any) -> None:
    service, store = built
    report = service.ingest("\n\n".join(["Alice likes tea. " * 8] * 3), source="doc1")
    assert report.chunks > 1
    assert _rows(store, "MATCH (d:ContentDocument) RETURN d.source") == [["doc1"]]
    assert _rows(store, "MATCH (:Chunk)-[r:NEXT_CHUNK]->(:Chunk) RETURN count(r)") == [
        [report.chunks - 1]
    ]


def test_markdown_gets_sections(built: Any, tmp_path: Path) -> None:
    service, store = built
    path = tmp_path / "guide.md"
    path.write_text(
        "# Guide\n\n"
        + "Alice is here. " * 12
        + "\n\n## City\n\n"
        + "Berlin is big. " * 12
    )
    service.ingest_document(path)
    paths = _rows(store, "MATCH (s:ContentSection) RETURN s.path ORDER BY s.seq")
    assert paths == [["Guide"], ["Guide > City"]]
    last = _rows(
        store, "MATCH (c:Chunk) RETURN c.section_path ORDER BY c.seq DESC LIMIT 1"
    )
    assert last == [["Guide > City"]]


_MANUAL = f"""# Pump PS-7

Intro.

## 1 Safety

Switch it off. See section 2.1.

## 2 Data

### 2.1 Pressures

Table 1: Pressures

| Name | Bar |
| --- | --- |
{"\n".join(f"| valve {n} | {n} |" for n in range(80))}

![The pump from the side](pump.png)

## 2 Data

Alice wrote this chapter again.
"""


@pytest.mark.parametrize("by_blocks", [True, False])
def test_a_file_becomes_the_whole_structure(
    built: Any, tmp_path: Path, by_blocks: bool
) -> None:
    service, store = built
    if by_blocks:
        service._chunker = BlockChunker(size=300)  # noqa: SLF001
    path = tmp_path / "manual.md"
    path.write_text(_MANUAL, encoding="utf-8")
    service.ingest_document(path)

    sections = (
        "MATCH (s:ContentSection) RETURN s.path AS path, s.seq AS seq ORDER BY seq"
    )
    assert [name for name, _ in _rows(store, sections)] == [
        "Pump PS-7",
        "Pump PS-7 > 1 Safety",
        "Pump PS-7 > 2 Data",
        "Pump PS-7 > 2 Data > 2.1 Pressures",
        "Pump PS-7 > 2 Data",
    ]
    elements = (
        "MATCH (s:ContentSection)-[:HAS_ELEMENT]->(e:ContentElement) "
        "RETURN s.seq AS section, e.kind AS kind, e.caption AS caption, e.seq AS seq "
        "ORDER BY seq"
    )
    assert [row[:3] for row in _rows(store, elements)] == [
        [0, "text", ""],
        [1, "text", ""],
        [3, "table", "Table 1: Pressures"],
        [3, "figure", "The pump from the side"],
        [4, "text", ""],
    ]
    count = "MATCH (a:{0})-[r:{1}]->(b:{0}) RETURN count(r) AS n"
    assert _rows(store, count.format("ContentSection", "NEXT_SECTION")) == [[2]]
    assert _rows(store, count.format("ContentElement", "NEXT_ELEMENT")) == [[4]]
    assert _rows(store, "MATCH (:Chunk)-[m:MENTIONS]->(e) RETURN count(m)") == [[1]]
    assert store.find_gaps() == {}
    if by_blocks:
        parts = _rows(store, "MATCH (c:Chunk {kind: 'table'}) RETURN c.text")
        head = "Table 1: Pressures\nName | Bar\n"
        assert len(parts) > 1
        assert all(text.startswith(head) for (text,) in parts)
        assert _rows(store, "MATCH (c:Chunk) WHERE c.seq = 0 RETURN c.text") == [
            ["Intro."]
        ]

    everything = "MATCH (n) OPTIONAL MATCH (n)-[r]->() RETURN count(n), count(r)"
    before = _rows(store, everything)
    service.ingest_document(path)
    assert _rows(store, everything) == before


def test_changed_text_with_the_same_source_replaces_the_old_text(built: Any) -> None:
    service, store = built
    service.ingest("Alice lives in Berlin.", source="doc1")
    service.ingest("Alice moved.", source="doc1")
    assert _rows(store, "MATCH (c:Chunk) RETURN c.text") == [["Alice moved."]]
    assert _rows(store, "MATCH (e:Entity) RETURN e.name") == [["Alice"]]


def test_a_document_without_text_leaves_the_graph_empty(built: Any) -> None:
    service, store = built
    assert service.ingest("  ", source="doc1").chunks == 0
    assert _rows(store, "MATCH (n) RETURN count(n)") == [[0]]


def test_another_model_does_not_get_the_cached_extraction(built: Any) -> None:
    service, _ = built
    calls: list[str] = []

    class Extractor:
        fingerprint = "model-1"

        def extract(self, chunk: Any, *, entity_types: list[str]) -> Extraction:
            calls.append(self.fingerprint)
            return Extraction()

    extractor = Extractor()
    service._extraction._extractor = extractor  # noqa: SLF001
    service.ingest("Alice", source="a")
    service.ingest("Alice", source="a")
    extractor.fingerprint = "model-2"
    service.ingest("Alice", source="a")
    assert calls == ["model-1", "model-2"]


def test_a_failed_reading_keeps_the_old_text(
    built: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, store = built
    service.ingest("Alice lives in Berlin.", source="doc1")
    embedder = service._embedder  # noqa: SLF001
    embed = embedder.embed_batch

    def fail_at_the_things(texts: list[str]) -> list[list[float]]:
        if "Alice" in texts:
            raise RuntimeError("503")
        return embed(texts)

    monkeypatch.setattr(embedder, "embed_batch", fail_at_the_things)
    service._cache = ContentCache(None)  # noqa: SLF001
    with pytest.raises(RuntimeError, match="503"):
        service.ingest("Alice moved.", source="doc1")
    assert _rows(store, "MATCH (c:Chunk) RETURN c.text") == [["Alice lives in Berlin."]]


def test_an_emptied_document_is_removed(built: Any) -> None:
    service, store = built
    service.ingest("Alice lives in Berlin.", source="doc1")
    service.ingest(" ", source="doc1")
    assert _rows(store, "MATCH (n) RETURN count(n)") == [[0]]


def test_a_new_version_does_not_use_the_key_of_a_removed_thing(built: Any) -> None:
    """The resolver runs before the old version goes, because it can ask a model."""
    service, store = built
    key = "MATCH (e:Entity) RETURN e.canonical_key"
    service.ingest("Alice lives in Berlin.", source="doc1")
    old = [name for (name,) in _rows(store, key) if "alice" in name]

    class Resolver(TwoStageResolver):
        def find_duplicate(self, *_: Any, **__: Any) -> str | None:
            return old[0]

    service._resolver = Resolver(service._settings)  # noqa: SLF001
    service._extraction._extractor = FakeExtractor(  # noqa: SLF001
        lambda _: Extraction(entities=[ExtractedEntity(name="Bob", type="Person")])
    )
    service.ingest("Bob lives here.", source="doc1")
    ((new,),) = _rows(store, key)
    assert "bob" in new


class _Recorder(FakeEmbedder):
    """Keeps every text that it embeds."""

    def __init__(self) -> None:
        super().__init__(16)
        self.texts: list[str] = []

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        self.texts += texts
        return super().embed_batch(texts)


@pytest.mark.parametrize(
    ("context", "expected"),
    [
        ("title_and_section", "guide\nCity\nBerlin is big."),
        ("section", "City\nBerlin is big."),
        ("none", "Berlin is big."),
    ],
)
def test_the_setting_decides_what_is_embedded(
    built: Any, context: Any, expected: str
) -> None:
    service, store = built
    service._settings.embedding.context = context  # noqa: SLF001
    service._embedder = embedder = _Recorder()  # noqa: SLF001
    service._chunker = BlockChunker()  # noqa: SLF001
    block = Block(text="Berlin is big.", headings=("City",))
    document = ParsedDocument(source="g.md", title="guide", blocks=[block])
    service.ingest_parsed(document)
    assert expected in embedder.texts
    assert _rows(store, "MATCH (c:Chunk) RETURN c.text") == [["Berlin is big."]]


def test_another_context_for_the_embedding_replaces_the_document(built: Any) -> None:
    service, store = built
    hashes = []
    for context in ("title_and_section", "title_and_section", "section"):
        service._settings.embedding.context = context  # noqa: SLF001
        service.ingest("Alice likes tea.", source="doc1")
        hashes += _rows(store, "MATCH (d:ContentDocument) RETURN d.text_hash")
    assert hashes[0] == hashes[1] != hashes[2]


def test_a_version_and_dates_need_no_ontology(built: Any, tmp_path: Path) -> None:
    service, store = built
    path = tmp_path / "manual.txt"
    path.write_text("Alice likes tea.", encoding="utf-8")
    metadata = {
        "product": "PS-7",
        "version": "2",
        "language": "en",
        "valid_from": "2026-05-01",
        "valid_to": "2027-04-30",
        "colour": "red",
    }
    report = service.ingest_document(path, metadata=metadata)
    fields = "x.product, x.version, x.language, x.valid_from, x.valid_to"
    for label in ("ContentDocument", "Chunk"):
        assert _rows(store, f"MATCH (x:{label}) RETURN {fields}") == [
            ["PS-7", "2", "en", "2026-05-01", "2027-04-30"]
        ]
    assert [item.item for item in report.left_out] == ["colour = red"]


def test_a_text_can_have_metadata_too(built: Any) -> None:
    service, store = built
    service.ingest("Alice likes tea.", source="note", metadata={"version": "2"})
    assert _rows(store, "MATCH (c:Chunk) RETURN c.version") == [["2"]]
    service.ingest("Alice likes tea.", source="note")
    assert _rows(store, "MATCH (c:Chunk) RETURN c.version") == [[None]]
