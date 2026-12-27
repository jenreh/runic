"""The content layer in a real graph: writing, replacing and walking around a hit."""

from __future__ import annotations

from typing import Any

import pytest

from runic.ogm import Vector
from runic.rag.adapters.chunking import BlockChunker
from runic.rag.config import RagSettings
from runic.rag.content import build_content
from runic.rag.domain import Block, ParsedDocument
from runic.rag.models import Chunk
from runic.rag.store import GraphStore

pytestmark = pytest.mark.integration


@pytest.fixture
def store(graph_driver: Any) -> GraphStore:
    settings = RagSettings(
        embedding_dim=4, backend="falkordb", openai_api_key="sk-test"
    )
    graph = GraphStore(graph_driver, settings)
    graph.bootstrap_schema()
    return graph


def _write(store: GraphStore, *texts: str, source: str = "pump.pdf") -> list[str]:
    document = ParsedDocument(
        source=source,
        title="Pump PS-7",
        blocks=[
            Block(text=text, page=1 + n // 2, headings=("2 Setup",) if n else ())
            for n, text in enumerate(texts)
        ],
    )
    chunks = BlockChunker(size=200).split_document(document)
    layer = build_content(document, chunks)
    with store.writer() as writer:
        for chunk in chunks:
            writer.add_chunk(
                Chunk(
                    id=chunk.id,
                    text=chunk.text,
                    source=chunk.source,
                    seq=chunk.seq,
                    title=chunk.title,
                    section_path=" > ".join(chunk.headings),
                    page=chunk.page,
                    embedding=Vector([1.0, 0.0, 0.0, 0.0]),
                )
            )
        writer.write_content(layer)
    return [chunk.id for chunk in chunks]


def _count(store: GraphStore, cypher: str) -> int:
    return store._driver.execute(cypher, {}).rows[0][0]  # noqa: SLF001


def test_a_hit_leads_to_its_neighbours_page_and_section(store: GraphStore) -> None:
    ids = _write(store, "zero", "one", "two", "three")
    around = store.passages_around([ids[1]], before=1, after=1)
    assert around == {ids[1]: ids[:3]}
    assert store.passages_around([ids[1]], page=True) == {ids[1]: ids[:2]}
    assert store.passages_around([ids[1]], section=True) == {ids[1]: ids[1:]}
    hit = store.get_passages([ids[2]])[0]
    assert (hit.title, hit.section, hit.page) == ("Pump PS-7", "2 Setup", 2)
    assert store.document_titles() == ["Pump PS-7"]


def test_writing_twice_creates_nothing_new(store: GraphStore) -> None:
    _write(store, "zero", "one", "two")
    before = _count(store, "MATCH ()-[r]->() RETURN count(r)")
    _write(store, "zero", "one", "two")
    assert _count(store, "MATCH ()-[r]->() RETURN count(r)") == before
    assert _count(store, "MATCH (d:ContentDocument) RETURN count(d)") == 1


def test_removing_a_document_keeps_what_another_document_supports(
    store: GraphStore,
) -> None:
    first = _write(store, "PS-7 stands in hall 7.", "PS-7 needs oil B.")
    second = _write(store, "PS-7 stands in hall 7.", source="list.pdf")
    with store.writer() as writer:
        for key in ("pump", "hall", "oil"):
            writer.upsert_entity(key, key, "Thing", "", None)
        for chunk, keys in (
            (first[0], ("pump", "hall")),
            (first[1], ("pump", "oil")),
            (second[0], ("pump", "hall")),
        ):
            for key in keys:
                writer.mention(chunk, key)
        for chunk in (first[0], second[0]):
            writer.relate("pump", "STANDS_IN", "hall", "", 1.0, source_chunk=chunk)
        writer.relate("pump", "NEEDS", "oil", "", 1.0, source_chunk=first[1])

    with store.writer() as writer:
        writer.remove_document("pump.pdf")

    assert {e.name for e in store.get_entities(["pump", "hall", "oil"])} == {
        "pump",
        "hall",
    }
    rows = store._driver.execute(  # noqa: SLF001
        "MATCH ()-[r:RELATES_TO]->() RETURN r.rel_type, r.sources", {}
    ).rows
    assert rows == [["STANDS_IN", [second[0]]]]
    assert _count(store, "MATCH (c:Chunk {source: 'pump.pdf'}) RETURN count(c)") == 0
    assert _count(store, "MATCH (s:ContentSection) RETURN count(s)") == 0


def test_removing_a_document_keeps_an_entity_that_nobody_ever_mentioned(
    store: GraphStore,
) -> None:
    _write(store, "zero")
    with store.writer() as writer:
        writer.upsert_entity("by-hand", "by hand", "Thing", "", None)
        writer.remove_document("pump.pdf")
    assert store.get_entities(["by-hand"])
