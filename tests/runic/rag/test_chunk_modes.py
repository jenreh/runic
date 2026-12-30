"""How every query mode uses the chunks, against a real graph without a network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from runic.rag.adapters import (
    BlockChunker,
    ChunkRetriever,
    LocalRetriever,
    RRFReranker,
    TwoStageResolver,
)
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
from runic.rag.facade import GraphRAG
from runic.rag.ontology.ontology import Ontology
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor
from tests.runic.rag.settings_helpers import grouped

pytestmark = pytest.mark.integration

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"

# Invented texts. Each one is longer than half the size, so each gets its own chunk.
FILLER = " The text goes on with some words that say nothing about it." * 4
GEARBOX = [
    "The gearbox GB-7 was built in 2019.",
    "GB-7 stands in hall 7 next to the door.",
    "The oil of the gearbox must be changed after 2000 hours.",
    "The shaft of GB-7 is made of S235JR.",
]
PUMP = ["The pump P-3 moves water.", "P-3 stands in hall 9."]


class _Echo:
    """A synthesizer that only returns what it was given."""

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        return Answer(text=query, context=context)


def _read(chunk: Chunk) -> Extraction:
    types = {"GB-7": "Equipment", "P-3": "Equipment", "hall 7": "Room"}
    types |= {"hall 9": "Room"}
    names = [name for name in types if name in chunk.text]
    rooms = [name for name in names if types[name] == "Room"]
    return Extraction(
        entities=[ExtractedEntity(name=n, type=types[n], quote=n) for n in names],
        relations=[
            ExtractedRelation(source=n, target=room, rel_type="LOCATED_IN", quote=n)
            for room in rooms
            for n in names
            if n != room
        ],
    )


def _document(source: str, title: str, texts: list[str], **more: Any) -> ParsedDocument:
    blocks = [
        Block(text=text + FILLER, page=page, headings=("1 Setup",))
        for page, text in enumerate(texts, start=1)
    ]
    return ParsedDocument(source=source, title=title, blocks=blocks, **more)


@pytest.fixture
def build(graph_driver: Any, tmp_path: Path) -> Any:
    def make(*, chunks: bool = True, **changes: Any) -> GraphRAG:
        settings = RagSettings(
            embedding={"dim": 16, "api_key": "sk-test"},
            llm={"api_key": "sk-test"},
            cache_dir=str(tmp_path),
            **grouped(**changes),
            **rag_connection(graph_driver),
        )
        ontology = Ontology.from_file(FILE)
        embedder = FakeEmbedder(16)
        store = GraphRAG.build_store(graph_driver, ontology, settings)
        rag = GraphRAG(
            store,
            ontology=ontology,
            chunker=BlockChunker(size=400),
            extractor=FakeExtractor(_read),
            embedder=embedder,
            resolver=TwoStageResolver(settings),
            retrievers={"local": LocalRetriever(store, embedder, settings)},
            chunk_search=ChunkRetriever(store, embedder, settings, filters=["customer"])
            if chunks
            else None,
            reranker=RRFReranker(),
            synthesizer=_Echo(),
            settings=settings,
        )
        rag.bootstrap_schema()
        rag.ingest_parsed(
            _document("gb7.pdf", "GB-7", GEARBOX, metadata={"customer": "Acme"})
        )
        rag.ingest_parsed(
            _document("p3.pdf", "P-3", PUMP, metadata={"customer": "Bolt"})
        )
        return rag

    return make


def _context(rag: GraphRAG, question: str, **options: Any) -> RetrievalContext:
    context = rag.query(question, **options).context
    assert context is not None
    return context


@pytest.mark.parametrize("mode", ["auto", "local", "hybrid", "chunks"])
def test_every_mode_finds_a_chunk_without_any_entity(build: Any, mode: str) -> None:
    context = _context(build(), "When must the oil be changed?", mode=mode)
    assert any("2000 hours" in chunk.text for chunk in context.chunks)


def test_the_best_hit_comes_with_its_neighbours_in_reading_order(build: Any) -> None:
    rag = build(context_hits=1, top_chunks=1, chunks_per_document=0)
    context = _context(rag, "When must the oil be changed?", mode="chunks")
    assert [chunk.page for chunk in context.chunks] == [2, 3, 4]


def test_no_neighbours_when_they_are_turned_off(build: Any) -> None:
    rag = build(context_hits=0, top_chunks=1, chunks_per_document=0)
    context = _context(rag, "When must the oil be changed?", mode="chunks")
    assert [chunk.page for chunk in context.chunks] == [3]


def test_a_section_can_be_the_context(build: Any) -> None:
    rag = build(
        context_hits=1, context_section=True, top_chunks=1, chunks_per_document=0
    )
    context = _context(rag, "When must the oil be changed?", mode="chunks")
    assert [chunk.page for chunk in context.chunks] == [1, 2, 3, 4]


def test_no_chunk_is_shown_twice(build: Any) -> None:
    context = _context(build(), "Where does GB-7 stand?", mode="chunks")
    ids = [chunk.id for chunk in context.chunks]
    assert len(ids) == len(set(ids))


def test_the_facts_of_the_hits_have_names(build: Any) -> None:
    context = _context(build(), "Where does GB-7 stand?", mode="chunks")
    facts = {(r.source_name, r.rel_type, r.target_name) for r in context.relations}
    assert ("GB-7", "LOCATED_IN", "hall 7") in facts


def test_the_number_of_facts_is_limited(build: Any) -> None:
    context = _context(build(max_facts=1), "Where do GB-7 and P-3 stand?")
    assert len(context.relations) == 1


def test_no_fact_is_shown_twice(build: Any) -> None:
    context = _context(build(), "Where does GB-7 stand?", mode="local")
    facts = [(r.source_key, r.rel_type, r.target_key) for r in context.relations]
    assert len(facts) == len(set(facts)) == 2


def test_a_filter_keeps_other_documents_out(build: Any) -> None:
    context = _context(build(), "Where does it stand?", only={"customer": "Bolt"})
    assert {chunk.source for chunk in context.chunks} == {"p3.pdf"}
    assert {r.source_name for r in context.relations} == {"P-3"}
    assert context.entities == []


def test_a_filter_needs_the_chunk_search(build: Any) -> None:
    with pytest.raises(ValueError, match="chunk search"):
        build(chunks=False).query("Where?", only={"source": "p3.pdf"})


def test_without_the_chunk_search_nothing_changes(build: Any) -> None:
    context = _context(build(chunks=False), "Where does GB-7 stand?", mode="local")
    assert context.entities
    assert all("hours" not in chunk.text for chunk in context.chunks)


def test_a_document_can_be_removed(build: Any) -> None:
    rag = build()
    assert rag.remove_document("p3.pdf") == 2
    context = _context(rag, "Where does P-3 stand?", mode="chunks")
    assert {chunk.source for chunk in context.chunks} == {"gb7.pdf"}
