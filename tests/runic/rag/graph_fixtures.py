"""A facade over the database under test, with fakes for every model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from runic.rag import GraphRAG, Ontology
from runic.rag.core.config import RagSettings
from runic.rag.core.domain import (
    Answer,
    Chunk,
    Citation,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    RetrievalContext,
)
from runic.rag.documents.chunking import BlockChunker
from runic.rag.extraction.resolution import TwoStageResolver
from runic.rag.retrieval.chunk_search import ChunkRetriever
from runic.rag.retrieval.reranking import RRFReranker
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

__all__ = ["MANUAL", "FakeSynthesizer", "build_rag", "read_names"]

MANUAL = """# Pump manual

## 1 People

Alice knows Bob and repairs the pump. For the pressure see section 2.

## 2 Pressure

The pump pressure is 16 bar. Carol checks it with Dan.
"""

_PAIRS = (("Alice", "Bob"), ("Carol", "Dan"), ("Erin", "Frank"), ("Bob", "Carol"))


def read_names(chunk: Chunk) -> Extraction:
    """Return the people in *chunk* and who knows whom."""
    pairs = [(a, b) for a, b in _PAIRS if f"{a} knows {b}" in chunk.text]
    pairs += [(a, b) for a, b in _PAIRS if f"{a} with {b}" in chunk.text]
    names = [
        n
        for n in ("Alice", "Bob", "Carol", "Dan", "Erin", "Frank", "Gina")
        if n in chunk.text
    ]
    return Extraction(
        entities=[ExtractedEntity(name=n, type="Person") for n in names],
        relations=[
            ExtractedRelation(source=a, target=b, rel_type="KNOWS") for a, b in pairs
        ],
    )


class FakeSynthesizer:
    """Cites every chunk of the context."""

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:  # noqa: ARG002
        """Return an answer without a model."""
        return Answer(
            text="yes",
            citations=[
                Citation(chunk_id=c.id, source=c.source, text=c.text)
                for c in context.chunks
            ],
            context=context,
        )


def build_rag(graph_driver: Any, tmp_path: Path, **overrides: Any) -> GraphRAG:
    """Return a facade with an empty graph.  *overrides* change the settings."""
    collaborators = {
        name: overrides.pop(name)
        for name in ("detector", "summarizer")
        if name in overrides
    }
    settings = RagSettings(
        **{
            "embedding": {"dim": 16},
            "cache_dir": str(tmp_path / "cache"),
            "chunking": {"size": 60},
            **rag_connection(graph_driver),
            **overrides,
        }
    )
    embedder = FakeEmbedder(16)
    store = GraphRAG.build_store(graph_driver, Ontology.default(), settings)
    rag = GraphRAG(
        store,
        ontology=Ontology.default(),
        chunker=BlockChunker(size=60),
        extractor=FakeExtractor(read_names),
        embedder=embedder,
        resolver=TwoStageResolver(settings),
        retrievers={},
        reranker=RRFReranker(),
        synthesizer=FakeSynthesizer(),
        settings=settings,
        chunk_search=ChunkRetriever(store, embedder, settings),
        **collaborators,
    )
    rag.bootstrap_schema()
    return rag
