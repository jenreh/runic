"""The chunk search against a real graph (embedded FalkorDB by default)."""

from __future__ import annotations

from typing import Any

import pytest

from runic.ogm import Vector
from runic.rag.core.config import RagSettings
from runic.rag.graph.store import GraphStore
from runic.rag.ontology.models import Chunk
from runic.rag.retrieval.chunk_search import ChunkRetriever
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder
from tests.runic.rag.settings_helpers import grouped

pytestmark = pytest.mark.integration

# Invented texts. The names have the signs that broke the earlier search.
CHUNKS = {
    "pump-1": ("pump.md", "The pump station PS-7 stands in hall 7."),
    "pump-2": ("pump.md", "PS-7: LED blinks five times when the pressure is too low."),
    "pump-3": ("pump.md", "The housing of the pump has the protection class IP 65/67."),
    "fan-1": ("fan.md", "The fan FN50ZS-WF moves air. The housing is made of steel."),
    "fan-2": ("fan.md", "The fan FN50ZSX-WF is the larger model."),
    "gear-1": ("gear.md", "The gearbox needs new oil after 2000 hours."),
}


@pytest.fixture
def store(graph_driver: Any, tmp_path: Any) -> GraphStore:
    settings = RagSettings(
        embedding={"dim": 16, "api_key": "sk-test"},
        llm={"api_key": "sk-test"},
        cache_dir=str(tmp_path),
        **rag_connection(graph_driver),
    )
    graph = GraphStore(graph_driver, settings)
    graph.bootstrap_schema()
    embedder = FakeEmbedder(16)
    with graph.writer() as writer:
        for seq, (key, (source, text)) in enumerate(CHUNKS.items()):
            writer.add_chunk(
                Chunk(
                    id=key,
                    text=text,
                    source=source,
                    seq=seq,
                    embedding=Vector(embedder.embed(text)),
                )
            )
    return graph


def _retriever(store: GraphStore, **changes: Any) -> ChunkRetriever:
    settings = RagSettings(
        **grouped(embedding_dim=16, openai_api_key="sk-test", **changes)
    )
    return ChunkRetriever(store, FakeEmbedder(16), settings)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Where is FN50ZS-WF used?", "fan-1"),
        ("PS-7: LED blinks", "pump-2"),
        ("Which housing has IP 65/67?", "pump-3"),
        ("When does the gearbox need new oil?", "gear-1"),
    ],
)
def test_names_with_signs_are_found(
    store: GraphStore, question: str, expected: str
) -> None:
    ranked = _retriever(store).by_words(question)
    assert ranked[0] == expected


def test_any_word_is_enough(store: GraphStore) -> None:
    ranked = _retriever(store).by_words("Does a submarine have a gearbox?")
    assert ranked == ["gear-1"]


def test_a_question_without_words_finds_nothing_by_words(store: GraphStore) -> None:
    assert _retriever(store).by_words("?!") == []


def test_the_order_is_the_same_in_every_run(store: GraphStore) -> None:
    question = "Which housing does the fan or the pump have?"
    runs = {
        tuple(c.id for c in _retriever(store).retrieve(question, top_k=6).chunks)
        for _ in range(5)
    }
    assert len(runs) == 1


def test_scores_never_rise(store: GraphStore) -> None:
    hits = _retriever(store).retrieve("pump PS-7 housing", top_k=6).chunks
    scores = [hit.score for hit in hits]
    assert scores == sorted(scores, reverse=True)


def test_every_document_comes_first_without_a_title_in_the_question(
    store: GraphStore,
) -> None:
    hits = _retriever(store).retrieve("housing of the pump, fan or gearbox", top_k=3)
    assert {hit.source for hit in hits.chunks} == {"pump.md", "fan.md", "gear.md"}


def test_no_document_quota_when_there_are_more_documents_than_hits(
    store: GraphStore,
) -> None:
    hits = _retriever(store).retrieve(
        "Where does the pump station PS-7 stand?", top_k=2
    )
    assert hits.chunks[0].source == "pump.md"


def test_a_filter_limits_both_searches(store: GraphStore) -> None:
    hits = _retriever(store).retrieve("housing", top_k=6, only={"source": "fan.md"})
    assert {hit.source for hit in hits.chunks} == {"fan.md"}


def test_an_unknown_filter_is_an_error(store: GraphStore) -> None:
    with pytest.raises(ValueError, match="custommer"):
        _retriever(store).retrieve("housing", top_k=6, only={"custommer": "x"})


def test_the_portable_path_finds_the_same_first_hit(
    store: GraphStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from runic.rag.graph.dialects import _BRUTE_FORCE

    question = "Where is FN50ZS-WF used?"
    native = _retriever(store).by_words(question)
    monkeypatch.setattr(store, "_dialect", _BRUTE_FORCE)
    assert _retriever(store).by_words(question)[0] == native[0] == "fan-1"
    found = _retriever(store).retrieve(question, top_k=3).chunks
    assert "fan-1" in {hit.id for hit in found}


@pytest.mark.parametrize(
    "question", ["Who runs the pump station PS-7?", "PS-7: which alarm?", "PS-7 (new)"]
)
def test_a_whole_question_finds_an_entity(store: GraphStore, question: str) -> None:
    with store.writer() as writer:
        writer.upsert_entity("Equipment:ps 7", "PS-7", "Equipment", "", None)
        writer.upsert_entity("Equipment:fn", "FN50ZS-WF", "Equipment", "", None)
    hits = store.fulltext_search(label="Entity", prop="name", query=question, k=5)
    assert [hit.key for hit in hits] == ["Equipment:ps 7"]


def test_a_filter_finds_a_chunk_behind_many_closer_ones(store: GraphStore) -> None:
    """The index gives the nearest chunks of all documents, and then we filter."""
    asked = FakeEmbedder(16).embed("What has to be done after 2000 hours?")
    with store.writer() as writer:
        for seq in range(40):
            writer.add_chunk(
                Chunk(
                    id=f"big-{seq}",
                    text="The machine is loud.",
                    source="big.md",
                    seq=seq,
                    embedding=Vector(asked),
                )
            )
    found = store.chunks_by_vector(asked, k=2, only={"source": "gear.md"})
    assert found == ["gear-1"]


def test_a_question_is_embedded_once(store: GraphStore) -> None:
    """A list searches the chunks of each document with the same words."""
    asked: list[str] = []

    class Counting(FakeEmbedder):
        def embed(self, text: str) -> list[float]:
            asked.append(text)
            return super().embed(text)

    settings = RagSettings(
        embedding={"dim": 16, "api_key": "sk-test"}, llm={"api_key": "sk-test"}
    )
    search = ChunkRetriever(store, Counting(16), settings)
    for source in ("pump.md", "fan.md"):
        search.retrieve("housing", top_k=2, only={"source": source})
    assert asked == ["housing"]
