"""An ingestion goes on if the model fails for some chunks, and says so.

The extractors are the real ones, with and without an ontology file.  Only the model
is scripted, and the graph is real.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAuthenticationError,
    ModelHTTPError,
    ModelQuotaExceededError,
    ModelRateLimitError,
)

from runic.rag.core.concurrency import ContentCache
from runic.rag.core.config import RagSettings
from runic.rag.core.domain import Block, ParsedDocument, Subject
from runic.rag.core.exceptions import ConfigError
from runic.rag.documents.chunking import BlockChunker
from runic.rag.extraction.extractor import PydanticAIExtractor
from runic.rag.extraction.ontology_extractor import OntologyExtractor
from runic.rag.extraction.resolution import TwoStageResolver
from runic.rag.graph.store import GraphStore
from runic.rag.ingestion.service import IngestionReport, IngestionService
from runic.rag.ontology.file import load_ontology
from runic.rag.ontology.ontology import Ontology
from tests._backends import rag_connection
from tests.runic.rag.fakes import CUT_OFF, FakeEmbedder, ScriptedModel
from tests.runic.rag.settings_helpers import grouped

pytestmark = pytest.mark.integration

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"


def http_error(kind: Any, status: int) -> ModelHTTPError:
    return ModelHTTPError.for_category(
        kind, status_code=status, model_name="m", retry_after=0
    )


def thing(name: str) -> dict[str, Any]:
    kind = "Room" if name.startswith("hall") else "Equipment"
    return {"name": name, "type": kind, "quote": name, "attributes": []}


def stands(machine: str, hall: str) -> dict[str, Any]:
    return {
        "source": machine,
        "rel_type": "LOCATED_IN",
        "target": hall,
        "quote": f"{machine} stands in {hall}",
        "attributes": [],
    }


class Pump:
    """A model that finds "GB-1 stands in hall 1" and fails where it is told to.

    ``fails`` holds the steps that come before the right answer, by the name of a
    machine in the chunk.  ``always`` holds a step that comes every time.
    """

    def __init__(self) -> None:
        self.fails: dict[str, list[Any]] = {}
        self.always: dict[str, Any] = {}
        self.forgets: set[str] = set()
        self.model = ScriptedModel(choose=self._choose)

    @property
    def asked(self) -> list[str]:
        return self.model.asked

    def _choose(self, first: str, last: str) -> Any:
        facts = re.findall(r"(GB-\d+) stands in (hall \d+)", first)
        if "<names>" in last:
            forgotten = [hall for _, hall in facts if hall in last]
            return {"entities": [thing(h) for h in forgotten], "relations": []}
        for machine, _ in facts:
            if machine in self.always:
                return self.always[machine]
            if steps := self.fails.get(machine):
                return steps.pop(0)
        names = [n for n in dict.fromkeys(sum(facts, ())) if n not in self.forgets]
        return {
            "entities": [thing(name) for name in names],
            "relations": [stands(*fact) for fact in facts],
        }


type Build = Callable[..., tuple[IngestionService, GraphStore]]


@pytest.fixture(params=["generic", "typed"])
def build(request: pytest.FixtureRequest, graph_driver: Any, tmp_path: Path) -> Build:
    def make(pump: Pump, **changes: Any) -> tuple[IngestionService, GraphStore]:
        fields: dict[str, Any] = {
            "embedding_dim": 16,
            "openai_api_key": "sk-test",
            "cache_dir": str(tmp_path / "cache"),
            "gleaning_passes": 0,
            "concurrency": 1,
            **rag_connection(graph_driver),
        }
        settings = RagSettings(_env_file=None, **grouped(**{**fields, **changes}))
        typed = request.param == "typed"
        spec = load_ontology(FILE)
        agent = pump.model.agent()
        ontology = (
            Ontology.from_spec(spec)
            if typed
            else Ontology.from_types(["Equipment", "Room"])
        )
        store = GraphStore(
            graph_driver,
            settings,
            schema_models=ontology.schema_models(),
            typed_relations=typed,
        )
        store.bootstrap_schema()
        service = IngestionService(
            store,
            BlockChunker(size=400),
            OntologyExtractor(settings, spec, agent=agent)
            if typed
            else PydanticAIExtractor(settings, agent=agent),
            FakeEmbedder(16),
            TwoStageResolver(settings),
            settings=settings,
            ontology=ontology,
        )
        return service, store

    return make


def station(*numbers: int, source: str = "station.pdf", more: str = "") -> Any:
    """Return a document with one page and thus one chunk for each machine."""
    blocks = [
        Block(
            text=f"GB-{n} stands in hall {n}.{more}",
            page=page,
            headings=(f"{page} Machines",),
        )
        for page, n in enumerate(numbers, 1)
    ]
    return ParsedDocument(source=source, title="Station", blocks=blocks)


def rows(store: GraphStore, cypher: str) -> list[list[Any]]:
    return [list(row) for row in store._driver.execute(cypher, {}).rows]  # noqa: SLF001


def placed(store: GraphStore) -> list[list[Any]]:
    """Return which machine stands in which hall."""
    return rows(
        store,
        "MATCH (a:Entity)-[r]->(b:Entity) "
        "RETURN a.name AS machine, b.name AS hall ORDER BY machine",
    )


def statuses(store: GraphStore) -> list[str]:
    found = rows(
        store, "MATCH (c:Chunk) RETURN c.extraction_status AS s, c.seq AS n ORDER BY n"
    )
    return [status for status, _ in found]


def test_each_failure_once_loses_no_fact(build: Build) -> None:
    pump = Pump()
    pump.fails = {
        "GB-1": [http_error(ModelRateLimitError, 429)],
        "GB-2": [{"entities": "GB-2"}],
        "GB-3": [CUT_OFF],
    }
    pump.forgets = {"hall 4"}
    service, store = build(pump)
    long = " It was painted green in spring." * 8
    report = service.ingest_parsed(station(1, 2, 3, 4, more=long))
    assert report.complete
    assert report.failed == []
    assert placed(store) == [[f"GB-{n}", f"hall {n}"] for n in (1, 2, 3, 4)]
    assert statuses(store) == ["done"] * 4
    assert store.find_gaps() == {}


def test_a_new_document_is_stored_without_the_facts_of_a_failed_chunk(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    pump = Pump()
    pump.always = {"GB-2": ContentFilterError("refused by the provider")}
    service, store = build(pump)
    with caplog.at_level(logging.WARNING):
        report = service.ingest_parsed(station(1, 2, 3))
    assert not report.complete
    assert report.chunks == 3
    (failed,) = report.failed
    assert failed.source == "station.pdf"
    assert "refused by the provider" in failed.reason
    assert rows(store, f"MATCH (c:Chunk {{id: '{failed.chunk_id}'}}) RETURN c.seq") == [
        [1]
    ]
    assert placed(store) == [["GB-1", "hall 1"], ["GB-3", "hall 3"]]
    assert statuses(store) == ["done", "failed", "done"]
    assert rows(store, "MATCH (c:Chunk) WHERE c.embedding IS NULL RETURN count(c)") == [
        [0]
    ]
    assert store.find_gaps() == {"chunks whose extraction failed": 1}
    assert failed.chunk_id in caplog.text


def test_a_failed_chunk_leaves_the_complete_old_version(build: Build) -> None:
    pump = Pump()
    service, store = build(pump)
    service.ingest_parsed(station(1, 2))
    pump.always = {"GB-4": ContentFilterError("refused")}
    report = service.ingest_parsed(station(3, 4))
    assert report.old_version_kept
    assert not report.complete
    assert (report.chunks, report.entities, len(report.failed)) == (0, 0, 1)
    assert placed(store) == [["GB-1", "hall 1"], ["GB-2", "hall 2"]]

    # The next try only reads the chunk that failed, and then replaces the document.
    pump.always, before = {}, len(pump.asked)
    assert service.ingest_parsed(station(3, 4)).complete
    assert len(pump.asked) == before + 1
    assert placed(store) == [["GB-3", "hall 3"], ["GB-4", "hall 4"]]


def test_an_incomplete_version_can_be_replaced(build: Build) -> None:
    pump = Pump()
    pump.always = {"GB-1": ContentFilterError("refused")}
    service, store = build(pump)
    service.ingest_parsed(station(1, 2))
    report = service.ingest_parsed(station(1, 3))
    assert not report.old_version_kept
    assert placed(store) == [["GB-3", "hall 3"]]
    assert statuses(store) == ["failed", "done"]


def test_a_chunk_stays_done_if_the_same_text_fails_later(build: Build) -> None:
    pump = Pump()
    pump.always = {"GB-1": ContentFilterError("refused")}
    service, store = build(pump)
    service._extraction._cache = ContentCache(None)  # noqa: SLF001
    service.ingest_parsed(station(1, 2))
    pump.always = {"GB-2": ContentFilterError("refused")}
    service.ingest_parsed(station(1, 2))
    assert statuses(store) == ["done", "done"]
    assert placed(store) == [["GB-1", "hall 1"], ["GB-2", "hall 2"]]


def test_a_wrong_key_stores_nothing_and_stops(build: Build) -> None:
    pump = Pump()
    pump.always = {"GB-1": http_error(ModelAuthenticationError, 401)}
    service, store = build(pump)
    with pytest.raises(ConfigError, match="key"):
        service.ingest_parsed(station(1, 2, 3))
    assert len(pump.asked) == 1
    assert rows(store, "MATCH (n) RETURN count(n)") == [[0]]


def test_a_wrong_key_stops_the_other_workers_too(build: Build) -> None:
    pump = Pump()
    wrong = http_error(ModelAuthenticationError, 401)
    pump.always = {f"GB-{n}": wrong for n in range(1, 41)}
    service, _ = build(pump, concurrency=2)
    with pytest.raises(ConfigError):
        service.ingest_parsed(station(*range(1, 41)))
    assert len(pump.asked) <= 2


def test_a_used_up_quota_stops_the_calls(build: Build) -> None:
    pump = Pump()
    pump.always = {"GB-2": http_error(ModelQuotaExceededError, 429)}
    service, store = build(pump)
    report = service.ingest_parsed(station(1, 2, 3))
    assert [("quota" in failed.reason) for failed in report.failed] == [True, True]
    assert len(pump.asked) == 2
    assert placed(store) == [["GB-1", "hall 1"]]


def test_a_used_up_budget_stops_the_calls(build: Build) -> None:
    pump = Pump()
    # One request embeds the chunks, and one reads the first of them.
    service, store = build(pump, max_llm_calls=2)
    report = service.ingest_parsed(station(1, 2, 3))
    assert [("budget" in failed.reason) for failed in report.failed] == [True, True]
    assert len(pump.asked) == 1
    # What was paid for is stored, although the names still needed a request.
    assert placed(store) == [["GB-1", "hall 1"]]


def test_wrong_answers_count_for_the_budget_too(build: Build) -> None:
    pump = Pump()
    pump.fails = {"GB-1": [{"entities": "GB-1"}, {"entities": "GB-1"}]}
    service, _ = build(pump, max_llm_calls=4)
    report = service.ingest_parsed(station(1, 2, 3))
    assert len(pump.asked) == 3
    assert len(report.failed) == 2


def test_a_relation_without_its_entity_is_reported(build: Build) -> None:
    pump = Pump()
    service, store = build(pump)
    lost = {**stands("GB-1", "hall 9"), "quote": "GB-1"}
    answer = {"entities": [thing("GB-1")], "relations": [lost]}
    pump.always = {"GB-1": answer}
    report = service.ingest_parsed(station(1))
    assert report.complete
    assert placed(store) == []
    (left,) = report.left_out
    assert left.reason == "relation with an end that was not found"
    assert left.item == "GB-1 LOCATED_IN hall 9"


def test_an_end_in_another_spelling_is_found(build: Build) -> None:
    pump = Pump()
    service, store = build(pump)
    halls = [thing("GB-1"), thing("hall 1")]
    pump.always = {"GB-1": {"entities": halls, "relations": [stands("gb 1", "Hall 1")]}}
    assert service.ingest_parsed(station(1)).left_out == []
    assert placed(store) == [["GB-1", "hall 1"]]


def test_a_document_in_which_the_model_finds_nothing_is_a_warning(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    pump = Pump()
    pump.always = {"GB-1": {"entities": [], "relations": []}}
    service, _ = build(pump)
    with caplog.at_level(logging.WARNING):
        assert service.ingest_parsed(station(1)).complete
    assert "station.pdf" in caplog.text
    assert "found nothing" in caplog.text


def test_the_document_knows_what_it_is_about(build: Build) -> None:
    service, store = build(Pump())
    subject = Subject(name="Station", aliases=("the plant",))
    service.ingest_parsed(station(1), subject=subject)
    ((stored,),) = rows(
        store, "MATCH (d:ContentDocument) RETURN d.extraction_subject AS s"
    )
    assert Subject.model_validate_json(stored) == subject


def test_a_report_without_a_failed_chunk_is_complete() -> None:
    assert IngestionReport().complete


# -- Reading the missing chunks later -----------------------------------------------


def edges(store: GraphStore) -> list[list[Any]]:
    return rows(
        store,
        "MATCH (c:Chunk)-[:MENTIONS]->(e:Entity) "
        "RETURN c.seq AS n, e.name AS name ORDER BY n, name",
    )


def test_a_failed_chunk_is_read_later_without_the_file(build: Build) -> None:
    pump = Pump()
    pump.always = {"GB-2": ContentFilterError("refused")}
    service, store = build(pump)
    service.ingest_parsed(station(1, 2))
    pump.always, before = {}, len(pump.asked)

    report = service.extract_missing()
    assert report.complete
    assert (report.chunks, report.entities, report.relations) == (1, 2, 1)
    assert len(pump.asked) == before + 1
    # The model sees the chapter, as during an ingestion.
    assert "2 Machines" in pump.asked[-1]
    assert placed(store) == [["GB-1", "hall 1"], ["GB-2", "hall 2"]]
    assert edges(store) == [[0, "GB-1"], [0, "hall 1"], [1, "GB-2"], [1, "hall 2"]]
    assert statuses(store) == ["done", "done"]
    assert store.find_gaps() == {}

    # Nothing is left to read, and the same file changes nothing.
    assert service.extract_missing() == IngestionReport()
    service.ingest_parsed(station(1, 2))
    assert len(pump.asked) == before + 1
    assert statuses(store) == ["done", "done"]


def test_a_graph_without_entities_is_completed(build: Build) -> None:
    pump = Pump()
    service, store = build(pump, extraction=False)
    subject = Subject(name="Station", aliases=("the plant",))
    service.ingest_parsed(station(1, 2, source="a"), subject=subject)
    service.ingest_parsed(station(3, source="b"))
    assert pump.asked == []

    report = service.extract_missing()
    assert report.complete
    assert report.chunks == 3
    assert placed(store) == [[f"GB-{n}", f"hall {n}"] for n in (1, 2, 3)]
    assert set(statuses(store)) == {"done"}


def test_the_model_gets_the_same_question_as_during_an_ingestion(build: Build) -> None:
    subject = Subject(name="Station", aliases=("the plant",))
    pump = Pump()
    service, _ = build(pump)
    service._extraction._cache = ContentCache(None)  # noqa: SLF001
    service.ingest_parsed(station(1), subject=subject)
    service.remove_document("station.pdf")
    service, _ = build(pump, extraction=False)
    service._extraction._cache = ContentCache(None)  # noqa: SLF001
    service.ingest_parsed(station(1), subject=subject)
    service.extract_missing()
    first, second = pump.asked
    assert first == second


def test_a_chunk_that_fails_again_stays_in_the_report(build: Build) -> None:
    pump = Pump()
    service, store = build(pump, extraction=False)
    service.ingest_parsed(station(1, 2))
    pump.always = {"GB-2": ContentFilterError("refused")}
    report = service.extract_missing()
    assert [failed.reason for failed in report.failed] == [report.failed[0].reason]
    assert "refused" in report.failed[0].reason
    assert statuses(store) == ["done", "failed"]
    assert placed(store) == [["GB-1", "hall 1"]]


def test_a_used_up_quota_leaves_the_other_documents(build: Build) -> None:
    pump = Pump()
    service, store = build(pump, extraction=False)
    for number, source in enumerate("abc", 1):
        service.ingest_parsed(station(number, source=source))
    pump.always = {"GB-2": http_error(ModelQuotaExceededError, 429)}
    report = service.extract_missing()
    assert len(pump.asked) == 2
    assert [failed.source for failed in report.failed] == ["b", "c"]
    assert all("quota" in failed.reason for failed in report.failed)
    found = rows(
        store,
        "MATCH (c:Chunk) RETURN c.source AS s, c.extraction_status AS e ORDER BY s",
    )
    assert found == [["a", "done"], ["b", "failed"], ["c", "off"]]


def test_two_versions_of_an_ontology_are_not_mixed(build: Build) -> None:
    pump = Pump()
    pump.always = {"GB-2": ContentFilterError("refused")}
    service, store = build(pump)
    service.ingest_parsed(station(1, 2))
    rows(store, "MATCH (d:ContentDocument) SET d.ontology_version = 'old' RETURN d.id")
    pump.always, before = {}, len(pump.asked)
    (failed,) = service.extract_missing().failed
    assert "Ingest the document again" in failed.reason
    assert len(pump.asked) == before
    assert statuses(store) == ["done", "failed"]


def test_a_document_without_any_entity_takes_the_new_version(build: Build) -> None:
    pump = Pump()
    service, store = build(pump, extraction=False)
    service.ingest_parsed(station(1))
    version = "MATCH (d:ContentDocument) RETURN d.ontology_version AS v"
    current = rows(store, version)
    rows(store, "MATCH (d:ContentDocument) SET d.ontology_version = 'old' RETURN d.id")
    assert service.extract_missing().complete
    assert rows(store, version) == current
    assert placed(store) == [["GB-1", "hall 1"]]


def test_a_wrong_key_stops_the_later_reading_too(build: Build) -> None:
    pump = Pump()
    service, store = build(pump, extraction=False)
    service.ingest_parsed(station(1, 2))
    pump.always = {"GB-1": http_error(ModelAuthenticationError, 401)}
    with pytest.raises(ConfigError, match="key"):
        service.extract_missing()
    assert statuses(store) == ["off", "off"]


def test_only_a_whole_document_without_entities_is_a_warning(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    pump = Pump()
    pump.always = {"GB-2": ContentFilterError("refused")}
    service, _ = build(pump)
    service.ingest_parsed(station(1, 2))
    pump.always = {"GB-2": {"entities": [], "relations": []}}
    caplog.clear()
    assert service.extract_missing().complete
    assert "found nothing" not in caplog.text
