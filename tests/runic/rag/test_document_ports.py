"""Tests for :meth:`IngestionService.ingest_document` and the reader it uses.

They need no database, no network and no model.  A fake store records the writes.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from runic.rag.core.domain import Block, Chunk, ParsedDocument, Subject
from runic.rag.core.exceptions import ReadingError
from runic.rag.documents.chunking import (
    _ID_TEXT_PREFIX,
    BlockChunker,
    _chunk_id,
)
from runic.rag.extraction.resolution import TwoStageResolver
from runic.rag.ingestion.service import IngestionReport, IngestionService
from tests.runic.rag.fakes import CloudReader, FakeEmbedder, FakeExtractor
from tests.runic.rag.settings_helpers import changed

if TYPE_CHECKING:
    from runic.rag.core.config import RagSettings
    from runic.rag.core.ports import (
        GraphStore,
    )
    from runic.rag.documents.ports import (
        Chunker,
        DocumentReader,
    )
    from runic.rag.extraction.ports import (
        Extractor,
    )


# ── Pipeline doubles (mirroring tests.runic.rag.test_ingestion) ──────────────────


class _RecordingWriter:
    """In-memory writer recording every staged chunk/entity."""

    def __init__(self) -> None:
        self.chunks: dict[str, object] = {}
        self.entities: dict[str, tuple[str, str, str]] = {}

    def add_chunk(self, chunk_node: object) -> None:
        self.chunks[cast("Any", chunk_node).id] = chunk_node

    def upsert_entity(
        self,
        key: str,
        name: str,
        type: str,  # noqa: A002 - mirrors port signature
        description: str,
        embedding: list[float] | None,  # noqa: ARG002 - unused here
        *,
        source: str = "",  # noqa: ARG002 - unused here
    ) -> None:
        self.entities[key] = (name, type, description)

    def relate(
        self,
        src_key: str,
        rel_type: str,
        dst_key: str,
        description: str,
        confidence: float,
        *,
        source_chunk: str,
        source: str = "",
    ) -> None:  # pragma: no cover - no relations in these fakes
        return None

    def mention(self, chunk_id: str, entity_key: str) -> None:
        return None


class _FakeStore:
    """Minimal GraphStore double: vector_search returns nothing (no dedup)."""

    def __init__(self) -> None:
        self.writer_recorder = _RecordingWriter()

    def bootstrap_schema(self) -> None:  # pragma: no cover - unused here
        return None

    def writer(self) -> _FakeStore:
        return self

    def __enter__(self) -> _RecordingWriter:
        return self.writer_recorder

    def __exit__(self, *exc: object) -> None:
        return None

    def vector_search(self, **_kwargs: object) -> list[Any]:
        return []


class _SentinelChunker:
    """Fails if it is used, because an empty document has nothing to cut."""

    def split(
        self, text: str, *, source: str
    ) -> list[Chunk]:  # pragma: no cover - must not run
        raise AssertionError("text Chunker.split must not be called for documents")


def _service(
    settings: RagSettings,
    store: _FakeStore,
    *,
    chunker: object,
    reader: DocumentReader | None = None,
) -> IngestionService:
    """Build an IngestionService over the fake store."""
    return IngestionService(
        store=cast("GraphStore", store),
        chunker=cast("Chunker", chunker),
        extractor=cast("Extractor", FakeExtractor({})),
        embedder=FakeEmbedder(settings.embedding.dim),
        resolver=TwoStageResolver(settings),
        settings=settings,
        reader=reader,
    )


# ── ingest_document ──────────────────────────────────────────────────────────────

_PAGE = "<h1>Pump</h1><h2>1 Safety</h2><p>Switch it off.</p>"


@pytest.fixture
def page(tmp_path: Path) -> Path:
    path = tmp_path / "pump.html"
    path.write_text(_PAGE, encoding="utf-8")
    return path


def test_ingest_document_asks_the_given_reader(
    rag_settings: RagSettings, page: Path
) -> None:
    store, reader = _FakeStore(), CloudReader()
    service = _service(
        rag_settings, store, chunker=BlockChunker(size=500), reader=reader
    )

    assert service.ingest_document(page).chunks == 1
    assert reader.calls == 1
    nodes = [cast("Any", node) for node in store.writer_recorder.chunks.values()]
    assert [(n.text, n.section_path, n.page, n.source) for n in nodes] == [
        ("Switch it off.", "Pump > 1 Safety", 1, str(page)),
    ]


def test_a_document_can_have_another_source_than_its_path(
    rag_settings: RagSettings, tmp_path: Path
) -> None:
    upload = tmp_path / "tmp8x1.html"
    upload.write_text("<h2>1 Safety</h2><p>Switch it off.</p>", encoding="utf-8")
    store = _FakeStore()
    service = _service(rag_settings, store, chunker=BlockChunker(size=500))

    service.ingest_document(upload, source="manuals/pump.html")

    (node,) = [cast("Any", node) for node in store.writer_recorder.chunks.values()]
    assert (node.source, node.title) == ("manuals/pump.html", "pump")
    assert (node.section_path, node.text) == ("1 Safety", "Switch it off.")


def test_ingest_document_reads_with_docling_by_default(
    rag_settings: RagSettings, page: Path
) -> None:
    store = _FakeStore()
    service = _service(rag_settings, store, chunker=BlockChunker(size=500))

    assert service.ingest_document(page).chunks == 1


def test_ingest_document_reads_an_unchanged_file_only_once(
    rag_settings: RagSettings, page: Path
) -> None:
    reader = CloudReader()
    for _ in range(2):
        service = _service(
            rag_settings, _FakeStore(), chunker=BlockChunker(size=500), reader=reader
        )
        service.ingest_document(page)

    assert reader.calls == 1


def test_a_file_that_cannot_be_read_changes_nothing(
    rag_settings: RagSettings, tmp_path: Path
) -> None:
    store = _FakeStore()
    service = _service(rag_settings, store, chunker=_SentinelChunker())

    with pytest.raises(ReadingError, match=r"gone\.pdf"):
        service.ingest_document(tmp_path / "gone.pdf")
    assert store.writer_recorder.chunks == {}


class _OldSplitter(_SentinelChunker):
    """Cuts the blocks of a document, but does not say which ones it used."""

    def split_document(self, document: ParsedDocument) -> list[Chunk]:
        return [
            Chunk(id=f"c{n}", text=block.text, seq=n, source=document.source)
            for n, block in enumerate(document.blocks)
        ]


def test_a_splitter_that_names_no_blocks_gets_them_from_the_text(
    rag_settings: RagSettings,
) -> None:
    service = _service(rag_settings, _FakeStore(), chunker=_OldSplitter())
    blocks = [Block(text="One.", page=1), Block(text="Two.", page=2, headings=("A",))]
    chunks = service._split(ParsedDocument(source="a.pdf", blocks=blocks))
    assert [(c.blocks, c.page, c.headings) for c in chunks] == [
        ((0,), 1, ()),
        ((1,), 2, ("A",)),
    ]


# ── _ingest_chunks empty guard ──────────────────────────────────────────────────


def test_ingest_chunks_empty_guard_touches_nothing(
    rag_settings: RagSettings, tmp_path: Path
) -> None:
    """An empty chunk list returns a zero report without any store interaction."""
    settings = changed(rag_settings, cache_dir=str(tmp_path))
    store = _FakeStore()
    service = _service(settings, store, chunker=_SentinelChunker())

    report = service._ingest_chunks(
        ParsedDocument(source="empty"), [], Subject(name="empty")
    )

    assert report == IngestionReport()
    assert store.writer_recorder.chunks == {}
    assert store.writer_recorder.entities == {}


def test_chunk_id_prefix_constant_is_64() -> None:
    """Pin the formula of the id (source|seq|text[:64]), because graphs hold it."""
    assert _ID_TEXT_PREFIX == 64
    text = "z" * 200
    assert _chunk_id("s", 3, text) == _chunk_id("s", 3, text[:64])
