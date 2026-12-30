"""The content layer in a real graph: writing, replacing and walking around a hit."""

from __future__ import annotations

from typing import Any

import pytest

from runic.ogm import Session, Vector, select
from runic.rag.core.config import RagSettings
from runic.rag.core.domain import Block, ParsedDocument
from runic.rag.documents.chunking import BlockChunker
from runic.rag.documents.content import build_content
from runic.rag.graph.store import GraphStore
from runic.rag.ontology.models import Chunk, ContentDocument
from tests._backends import rag_connection

pytestmark = pytest.mark.integration


@pytest.fixture
def store(graph_driver: Any) -> GraphStore:
    settings = RagSettings(
        embedding={"dim": 4, "api_key": "sk-test"},
        llm={"api_key": "sk-test"},
        **rag_connection(graph_driver),
    )
    graph = GraphStore(graph_driver, settings)
    graph.bootstrap_schema()
    return graph


def _write(store: GraphStore, *texts: str, source: str = "pump.pdf") -> list[str]:
    blocks = [
        Block(text=text, page=1 + n // 2, headings=("2 Setup",) if n else ())
        for n, text in enumerate(texts)
    ]
    return _write_blocks(store, *blocks, source=source)


def _write_blocks(
    store: GraphStore, *blocks: Block, source: str = "pump.pdf"
) -> list[str]:
    document = ParsedDocument(source=source, title="Pump PS-7", blocks=list(blocks))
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
    around = store.chunks_around([ids[1]], before=1, after=1)
    assert around == {ids[1]: ids[:3]}
    assert store.chunks_around([ids[1]], page=True) == {ids[1]: ids[:2]}
    assert store.chunks_around([ids[1]], section=True) == {ids[1]: ids[1:]}
    hit = store.get_chunks([ids[2]])[0]
    assert (hit.title, hit.section, hit.page) == ("Pump PS-7", "2 Setup", 2)
    assert store.document_titles() == ["Pump PS-7"]


def test_writing_twice_creates_nothing_new(store: GraphStore) -> None:
    _write(store, "zero", "one", "two")
    before = _count(store, "MATCH ()-[r]->() RETURN count(r)")
    _write(store, "zero", "one", "two")
    assert _count(store, "MATCH ()-[r]->() RETURN count(r)") == before
    assert _count(store, "MATCH (d:ContentDocument) RETURN count(d)") == 1


def test_the_structure_of_a_document_can_be_walked(store: GraphStore) -> None:
    def heading(*path: str) -> Block:
        return Block(text=path[-1], headings=path, kind="heading", page=1)

    table = Block(
        text="A | B",
        kind="table",
        headings=("1 Data",),
        page=1,
        caption="Table 1",
        bbox=(0, 0.25, 1, 0.5),
    )
    figure = Block(text="", kind="figure", headings=("1 Data",), page=1)
    _write_blocks(
        store,
        heading("1 Data"),
        table,
        figure,
        heading("2 Oil"),
        Block(text="Use oil B.", headings=("2 Oil",), page=2),
    )

    with Session(store._driver) as session:  # noqa: SLF001
        (document,) = session.scalars(select(ContentDocument))
        first, second = sorted(document.sections, key=lambda s: s.seq)
        assert first.following is not None
        assert second.previous is not None
        assert (first.following.title, second.previous.title) == ("2 Oil", "1 Data")
        assert (first.previous, second.following) == (None, None)
        elements = sorted(first.elements, key=lambda e: e.seq)
        assert [(e.kind, e.text, e.caption, e.page) for e in elements] == [
            ("table", "A | B", "Table 1", 1),
            ("figure", "", "", 1),
        ]
        assert [e.bbox for e in elements] == [[0.0, 0.25, 1.0, 0.5], None]
        first_element, second_element = elements
        assert [chunk.text for chunk in first_element.chunks] == ["Table 1\nA | B"]
        assert second_element.chunks == []
        assert second_element.previous is not None
        assert second_element.following is not None
        assert second_element.previous.id == first_element.id
        assert second_element.following.text == "Use oil B."


def test_removing_a_document_removes_all_its_nodes(store: GraphStore) -> None:
    _write(store, "zero", "one", "two")
    with store.writer() as writer:
        writer.remove_document("pump.pdf")
    assert _count(store, "MATCH (n) RETURN count(n)") == 0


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
