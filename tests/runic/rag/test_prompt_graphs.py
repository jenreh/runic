"""The two graphs behind an answer: the structure of the text and the things in it."""

from __future__ import annotations

from typing import Any

import pytest

from runic.rag.core.domain import PromptGraphs, RetrievalContext, SmallGraph
from tests.runic.rag.graph_fixtures import MANUAL, build_rag

pytestmark = pytest.mark.integration


@pytest.fixture
def rag(graph_driver: Any, tmp_path: Any) -> Any:
    return build_rag(graph_driver, tmp_path)


def _kinds(graph: SmallGraph) -> set[str]:
    return {node.kind for node in graph.nodes}


def _types(graph: SmallGraph) -> set[str]:
    return {edge.type for edge in graph.edges}


def _connected(graph: SmallGraph) -> bool:
    known = {node.id for node in graph.nodes}
    return all(e.source in known and e.target in known for e in graph.edges)


def _asked(rag: Any, tmp_path: Any) -> tuple[RetrievalContext, PromptGraphs]:
    path = tmp_path / "manual.md"
    path.write_text(MANUAL, encoding="utf-8")
    rag.ingest_document(path, source="manual.md")
    context = rag.retrieve("Alice pump pressure", mode="chunks")
    return context, rag.graphs(context)


def test_the_structure_goes_from_the_chunks_up_to_the_document(
    rag: Any, tmp_path: Any
) -> None:
    context, graphs = _asked(rag, tmp_path)
    structure = graphs.structure

    assert {"Chunk", "ContentElement", "ContentSection", "ContentDocument"} <= _kinds(
        structure
    )
    assert {"HAS_CHUNK", "HAS_ELEMENT", "HAS_SECTION", "NEXT_CHUNK"} <= _types(
        structure
    )
    assert "CROSS_REFERENCES" in _types(structure)
    assert _connected(structure)
    used = {n.id for n in structure.nodes if n.properties.get("used")}
    assert used == {chunk.id for chunk in context.chunks}
    assert graphs.missing == []


def test_the_ontology_graph_shows_things_their_types_and_their_chunks(
    rag: Any, tmp_path: Any
) -> None:
    context, graphs = _asked(rag, tmp_path)
    ontology = graphs.ontology

    assert {"Entity", "EntityType", "Chunk"} <= _kinds(ontology)
    assert {"HAS_TYPE", "MENTIONS", "KNOWS"} <= _types(ontology)
    assert _connected(ontology)
    names = {n.name for n in ontology.nodes if n.kind == "Entity"}
    assert names == {"Alice", "Bob"}
    assert context.relations


def test_a_related_document_is_in_the_structure(rag: Any, tmp_path: Any) -> None:
    rag.ingest_text("The old contract.", source="old.md")
    rag.ingest_text("The new contract of Alice.", source="new.md", replaces="old.md")
    context = rag.retrieve("new contract", mode="chunks")

    structure = rag.graphs(context).structure

    edges = [e for e in structure.edges if e.type == "RELATED_DOCUMENT"]
    assert [e.properties["kind"] for e in edges] == ["replaces"]
    assert _connected(structure)


def test_a_replaced_chunk_is_reported_as_missing(rag: Any, tmp_path: Any) -> None:
    context, _ = _asked(rag, tmp_path)
    rag.remove_document("manual.md")

    graphs = rag.graphs(context)

    assert graphs.missing == [chunk.id for chunk in context.chunks]
    assert graphs.structure.nodes == []
    assert graphs.ontology.nodes == []


def test_without_the_extraction_the_second_graph_is_empty(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag = build_rag(graph_driver, tmp_path, extractor={"enabled": False})
    _, graphs = _asked(rag, tmp_path)

    assert graphs.structure.nodes
    assert graphs.ontology == SmallGraph()
