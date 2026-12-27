"""The content layer is written for every document, also without an ontology file."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from runic.rag.adapters.chunking import ParagraphChunker
from runic.rag.adapters.resolution import TwoStageResolver
from runic.rag.concurrency import ContentCache
from runic.rag.config import RagSettings
from runic.rag.domain import ExtractedEntity, Extraction
from runic.rag.services.ingestion import IngestionService
from runic.rag.store import GraphStore
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

pytestmark = pytest.mark.integration


@pytest.fixture
def built(graph_driver: Any, tmp_path: Path) -> tuple[IngestionService, GraphStore]:
    settings = RagSettings(
        embedding_dim=16,
        backend="falkordb",
        openai_api_key="sk-test",
        cache_dir=str(tmp_path / "cache"),
        chunk_size=40,
        chunk_overlap=0,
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
    service._extractor = extractor  # noqa: SLF001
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
    service._extractor = FakeExtractor(  # noqa: SLF001
        lambda _: Extraction(entities=[ExtractedEntity(name="Bob", type="Person")])
    )
    service.ingest("Bob lives here.", source="doc1")
    ((new,),) = _rows(store, key)
    assert "bob" in new
