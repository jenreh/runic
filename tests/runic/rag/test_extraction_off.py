"""An application can turn the extraction off, and the default pipeline is the same
with and without an ontology file.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from runic.rag import GraphRAG, Ontology
from runic.rag.core.config import RagSettings
from runic.rag.core.domain import Answer, ExtractedEntity, Extraction, RetrievalContext
from runic.rag.core.exceptions import ConfigError
from runic.rag.documents.chunking import BlockChunker, ParagraphChunker
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor
from tests.runic.rag.settings_helpers import grouped

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"
EXAMPLE = Path(__file__).parents[3] / "examples" / "rag" / "pump_station" / "manual.md"

MANUAL = f"""# Pump PS-7

The pump GB-7 stands in hall 7.

## 1 Safety

Switch it off. See section 2.1.

## 2 Data

### 2.1 Pressures

Table 1: Pressures

| Name | Bar |
| --- | --- |
{"\n".join(f"| valve {n} | {n} |" for n in range(80))}

![The pump from the side](pump.png)
"""

type Build = Callable[..., GraphRAG]


class _Echo:
    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        return Answer(text=query, context=context)


@pytest.fixture(params=[False, True], ids=["generic", "typed"])
def typed(request: pytest.FixtureRequest) -> bool:
    return request.param


@pytest.fixture
def make(graph_driver: Any, tmp_path: Path) -> Build:
    def make(*, typed: bool, **changes: Any) -> GraphRAG:
        parts = {k: changes.pop(k) for k in ("extractor",) if k in changes}
        settings = RagSettings(
            _env_file=None,
            embedding={"dim": 16, "api_key": "sk-test"},
            llm={"api_key": "sk-test"},
            cache_dir=str(tmp_path / "cache"),
            **rag_connection(graph_driver),
            **grouped(**changes),
        )
        rag = GraphRAG.with_defaults(
            graph_driver,
            settings=settings,
            ontology=Ontology.from_file(FILE) if typed else None,
            embedder=FakeEmbedder(16),
            synthesizer=_Echo(),
            **parts,
        )
        rag.bootstrap_schema()
        return rag

    return make


@pytest.fixture
def build(make: Build, typed: bool) -> Build:
    return partial(make, typed=typed)


@pytest.fixture
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let every attempt to get a chat model fail."""

    def fail(*_: Any, **__: Any) -> None:
        raise AssertionError("a chat model was asked for")

    monkeypatch.setattr("runic.rag.core.llm.build_chat_model", fail)


def rows(rag: GraphRAG, cypher: str) -> list[list[Any]]:
    return [list(r) for r in rag._store._driver.execute(cypher, {}).rows]  # noqa: SLF001


def structure(rag: GraphRAG) -> dict[str, list[list[Any]]]:
    """Return all nodes and edges except those of the entities."""
    labels = ("ContentDocument", "ContentSection", "ContentElement", "Chunk")
    nodes = {
        label: rows(rag, f"MATCH (n:{label}) RETURN n.id AS id ORDER BY id")
        for label in labels
    }
    edges = "MATCH (a)-[r:{0}]->(b) RETURN a.id AS a, b.id AS b ORDER BY a, b"
    kinds = (
        "HAS_SECTION",
        "HAS_ELEMENT",
        "HAS_CHUNK",
        "NEXT_SECTION",
        "NEXT_ELEMENT",
        "NEXT_CHUNK",
    )
    return nodes | {kind: rows(rag, edges.format(kind)) for kind in kinds}


def _read(chunk: Any) -> Extraction:
    if "GB-7" not in chunk.text:
        return Extraction()
    kind = "Equipment"
    return Extraction(entities=[ExtractedEntity(name="GB-7", type=kind, quote="GB-7")])


def _gearbox(chunk: Any, machine: str, hall: str) -> Extraction:
    if "stands in hall 7" not in chunk.text:
        return Extraction()
    return Extraction(
        entities=[
            ExtractedEntity(name="GB-7", type=machine, quote="GB-7"),
            ExtractedEntity(name="hall 7", type=hall, quote="hall 7"),
        ]
    )


def _read_gearbox(chunk: Any) -> Extraction:
    return _gearbox(chunk, "Product", "Location")


def _read_typed_gearbox(chunk: Any) -> Extraction:
    return _gearbox(chunk, "Equipment", "Room")


def things(rag: GraphRAG) -> list[list[Any]]:
    return rows(
        rag, "MATCH (e:Entity) RETURN e.name AS name, e.type AS type ORDER BY name"
    )


@pytest.mark.integration
def test_the_structure_is_the_same_without_a_model(
    build: Build, no_model: None, tmp_path: Path
) -> None:
    path = tmp_path / "manual.md"
    path.write_text(MANUAL, encoding="utf-8")
    rag = build(extraction=False)
    report = rag.ingest_document(path)
    assert report.complete
    assert report.chunks > 3
    assert (report.entities, report.left_out) == (0, [])
    without = structure(rag)
    assert all(without.values())
    assert rows(rag, "MATCH (c:Chunk) RETURN DISTINCT c.extraction_status") == [["off"]]
    assert rag.find_gaps() == {}

    rag.remove_document(str(path))
    assert rows(rag, "MATCH (n) RETURN count(n)") == [[0]]
    rag = build(extractor=FakeExtractor(_read))
    assert rag.ingest_document(path).entities == 1
    assert structure(rag) == without


@pytest.mark.integration
def test_a_later_ingestion_with_the_extraction_completes_the_document(
    build: Build, tmp_path: Path
) -> None:
    path = tmp_path / "manual.md"
    path.write_text(MANUAL, encoding="utf-8")
    extractor = FakeExtractor(_read)
    build(extraction=False, extractor=extractor).ingest_document(path)
    rag = build(extractor=extractor)
    created = rows(rag, "MATCH (d:ContentDocument) RETURN d.text_hash")
    assert rag.ingest_document(path).entities == 1
    assert rows(rag, "MATCH (d:ContentDocument) RETURN d.text_hash") == created
    assert rows(rag, "MATCH (c:Chunk) RETURN DISTINCT c.extraction_status") == [
        ["done"]
    ]
    # Turning it off again takes nothing away.
    build(extraction=False, extractor=extractor).ingest_document(path)
    assert rows(rag, "MATCH (c:Chunk) RETURN DISTINCT c.extraction_status") == [
        ["done"]
    ]
    assert rows(rag, "MATCH (e:Entity) RETURN e.name") == [["GB-7"]]


@pytest.mark.integration
def test_a_question_only_searches_the_chunks(build: Build, no_model: None) -> None:
    rag = build(extraction=False)
    rag.ingest_text("The pump GB-7 stands in hall 7.", source="a")
    # A broad question would else ask a model for its keywords or for a plan.
    answer = rag.query("Give me a summary of everything about the pump GB-7")
    assert answer.context is not None
    assert [c.text for c in answer.context.chunks] == [
        "The pump GB-7 stands in hall 7."
    ]


def test_the_default_chunker_and_number_of_chunks(typed: bool) -> None:
    settings = RagSettings(
        _env_file=None,
        llm={"api_key": "sk-test"},
        embedding={"api_key": "sk-test"},
        chunking={"size": 700},
    )
    assert settings.retrieval.top_chunks == 20
    ontology = Ontology.from_file(FILE) if typed else None
    rag = GraphRAG.with_defaults(object(), settings=settings, ontology=ontology)
    chunker = rag._ingestion._chunker  # noqa: SLF001
    assert isinstance(chunker, BlockChunker)
    # The ontology file has its own size.
    assert chunker._size == (400 if typed else 700)  # noqa: SLF001


def test_another_chunker_can_be_chosen(rag_settings: RagSettings) -> None:
    chunker = ParagraphChunker(rag_settings)
    rag = GraphRAG.with_defaults(object(), settings=rag_settings, chunker=chunker)
    assert rag._ingestion._chunker is chunker  # noqa: SLF001


@pytest.mark.integration
def test_an_ontology_can_be_added_later(make: Build) -> None:
    generic = make(typed=False, chunk_size=400, extractor=FakeExtractor(_read_gearbox))
    generic.ingest_document(EXAMPLE)
    before = structure(generic)
    assert things(generic) == [["GB-7", "Product"], ["hall 7", "Location"]]

    typed = make(typed=True, extractor=FakeExtractor(_read_typed_gearbox))
    typed.ingest_document(EXAMPLE)
    assert things(typed) == [["GB-7", "Equipment"], ["hall 7", "Room"]]
    assert structure(typed) == before


@pytest.mark.integration
def test_the_facade_reads_the_missing_chunks(build: Build) -> None:
    extractor = FakeExtractor(_read)
    build(extraction=False, extractor=extractor).ingest_text("GB-7 runs.", source="a")
    rag = build(extractor=extractor)
    assert rag.extract_missing().entities == 1
    assert things(rag) == [["GB-7", "Equipment"]]


def test_a_store_that_does_not_know_the_missing_chunks(
    rag_settings: RagSettings,
) -> None:
    rag = GraphRAG.with_defaults(object(), settings=rag_settings)
    ingestion: Any = rag._ingestion  # noqa: SLF001
    ingestion._store = object()
    with pytest.raises(ConfigError, match="store"):
        rag.extract_missing()
