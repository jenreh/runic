"""Communities of things: the build, its cache, and the questions about them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from runic.rag.communities.domain import (
    Cluster,
    CommunityFacts,
    CommunitySummary,
    StoredCommunity,
)
from runic.rag.communities.leiden import LeidenDetector
from runic.rag.core.exceptions import ConfigError, ExtractionError
from tests.runic.rag.fakes import FakeEmbedder
from tests.runic.rag.graph_fixtures import build_rag

pytestmark = pytest.mark.integration

_ON = {"enabled": True, "max_size": 4, "min_size": 2}


class FakeSummarizer:
    """Names a community after its people."""

    fingerprint = "fake|1"

    def __init__(self) -> None:
        self.asked: list[CommunityFacts] = []

    def summarize(self, facts: CommunityFacts) -> CommunitySummary:
        self.asked.append(facts)
        names = sorted(line.split(" (")[0] for line in facts.entities)
        names += [part.title for part in facts.parts]
        return CommunitySummary(title=" and ".join(names), summary=" ".join(names))


def _rag(graph_driver: Any, tmp_path: Any, **settings: Any) -> tuple[Any, Any]:
    summarizer = FakeSummarizer()
    settings.setdefault("communities", _ON)
    rag = build_rag(graph_driver, tmp_path, summarizer=summarizer, **settings)
    return rag, summarizer


def _ingest(rag: Any) -> None:
    rag.ingest_text("Alice knows Bob.", source="one.md")
    rag.ingest_text("Carol knows Dan.", source="two.md")


def _rows(driver: Any, cypher: str) -> list[list[Any]]:
    return [list(row) for row in driver.execute(cypher, {}).rows]


def _stored(driver: Any) -> list[list[Any]]:
    return _rows(
        driver,
        "MATCH (c:EntityCommunity) RETURN c.community_id AS id, c.title AS title "
        "ORDER BY id",
    )


def _stale(driver: Any) -> list[bool]:
    rows = _rows(driver, "MATCH (c:EntityCommunity) RETURN c.stale AS stale")
    return [bool(stale) for (stale,) in rows]


class _Interrupted:
    """A driver that calls *action* once, before the first statement with *text*."""

    def __init__(self, driver: Any, text: str, action: Callable[[], Any]) -> None:
        self._driver = driver
        self._text = text
        self._action: Callable[[], Any] | None = action

    def __getattr__(self, name: str) -> Any:
        return getattr(self._driver, name)

    def execute(self, cypher: str, params: dict[str, Any]) -> Any:
        if self._text in cypher and (action := self._action) is not None:
            self._action = None
            action()
        return self._driver.execute(cypher, params)


# ── The detector ────────────────────────────────────────────────────────────


def test_the_detector_splits_a_large_group_the_same_way_each_time() -> None:
    ring = [(f"a{i}", f"a{j}", 1.0) for i in range(6) for j in range(i + 1, 6)]
    other = [(f"b{i}", f"b{j}", 1.0) for i in range(6) for j in range(i + 1, 6)]
    edges = [*ring, *other, ("a0", "b0", 1.0)]

    first = LeidenDetector().detect(edges, max_size=4)
    second = LeidenDetector().detect(list(reversed(edges)), max_size=4)

    assert first == second
    assert all(isinstance(cluster, Cluster) for cluster in first)
    assert {len(c.members) for c in first if c.parent is None} == {6}


def test_the_detector_finds_nothing_without_relations() -> None:
    assert LeidenDetector().detect([], max_size=4) == []


# ── The build ───────────────────────────────────────────────────────────────


def test_two_builds_give_the_same_communities_and_pay_once(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, summarizer = _rag(graph_driver, tmp_path)
    _ingest(rag)
    rag.ingest_text("Gina is alone.", source="three.md")

    first = rag.build_communities()
    stored = _stored(graph_driver)
    second = rag.build_communities()

    assert first.communities == {0: 2}
    assert first.unconnected == 1
    assert first.model_calls == 2
    assert second.model_calls == 0
    assert len(summarizer.asked) == 2
    assert _stored(graph_driver) == stored
    assert sorted(title for _, title in stored) == ["Alice and Bob", "Carol and Dan"]
    assert _rows(
        graph_driver,
        "MATCH (:EntityCommunity)-[r:HAS_COMMUNITY_MEMBER]->(:Entity) "
        "RETURN count(r) AS n",
    ) == [[4]]


def test_a_dry_run_calls_no_model(graph_driver: Any, tmp_path: Any) -> None:
    rag, summarizer = _rag(graph_driver, tmp_path)
    _ingest(rag)

    report = rag.build_communities(dry_run=True)

    assert report.dry_run
    assert report.communities == {0: 2}
    assert report.model_calls == 2
    assert summarizer.asked == []
    assert _stored(graph_driver) == []


def test_the_summarizer_gets_things_relations_and_quotes(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, summarizer = _rag(graph_driver, tmp_path)
    rag.ingest_text("Alice knows Bob.", source="one.md")

    rag.build_communities()

    (facts,) = summarizer.asked
    assert facts.entities == ["Alice (Person)", "Bob (Person)"]
    assert facts.relations == ["Alice KNOWS Bob"]


def test_a_large_community_is_summarized_from_its_parts(
    graph_driver: Any, tmp_path: Any
) -> None:
    class TwoLevels:
        def detect(self, edges: Any, *, max_size: int) -> list[Cluster]:
            keys = sorted({k for a, b, _ in edges for k in (a, b)})
            return [
                Cluster(members=tuple(keys), level=0),
                Cluster(members=tuple(keys[:2]), level=1, parent=0),
                Cluster(members=tuple(keys[2:]), level=1, parent=0),
            ]

    rag, summarizer = _rag(graph_driver, tmp_path, detector=TwoLevels())
    _ingest(rag)

    report = rag.build_communities()

    assert report.communities == {0: 1, 1: 2}
    assert [bool(f.parts) for f in summarizer.asked] == [False, False, True]
    assert summarizer.asked[-1].entities == []
    assert _rows(
        graph_driver,
        "MATCH (:EntityCommunity)-[r:HAS_SUBCOMMUNITY]->(:EntityCommunity) "
        "RETURN count(r) AS n",
    ) == [[2]]


def test_an_outdated_document_is_left_out(graph_driver: Any, tmp_path: Any) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    rag.ingest_text("Alice knows Bob.", source="old.md")
    rag.ingest_text("Carol knows Dan.", source="new.md", replaces="old.md")

    rag.build_communities()

    assert [title for _, title in _stored(graph_driver)] == ["Carol and Dan"]


def test_a_stopped_build_changes_nothing_and_continues_from_the_cache(
    graph_driver: Any, tmp_path: Any
) -> None:
    class Stops(FakeSummarizer):
        def summarize(self, facts: CommunityFacts) -> CommunitySummary:
            if self.asked:
                raise RuntimeError("out of budget")
            return super().summarize(facts)

    rag = build_rag(
        graph_driver,
        tmp_path,
        summarizer=Stops(),
        communities=_ON,
        limits={"concurrency": 1},
    )
    _ingest(rag)
    with pytest.raises(RuntimeError):
        rag.build_communities()
    assert _stored(graph_driver) == []

    rag, summarizer = _rag(graph_driver, tmp_path)
    report = rag.build_communities()

    assert report.model_calls == 1
    assert len(_stored(graph_driver)) == 2


def test_the_build_needs_things(graph_driver: Any, tmp_path: Any) -> None:
    rag, _ = _rag(graph_driver, tmp_path, extractor={"enabled": False})
    _ingest(rag)

    with pytest.raises(ConfigError, match="extract"):
        rag.build_communities()


def test_without_the_setting_there_are_no_communities(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path, communities={"enabled": False})
    _ingest(rag)

    with pytest.raises(ConfigError, match="RUNIC_RAG_COMMUNITIES__ENABLED"):
        rag.build_communities()
    with pytest.raises(ConfigError, match="RUNIC_RAG_COMMUNITIES__ENABLED"):
        rag.query("Who knows whom?", mode="global")
    assert _stored(graph_driver) == []


# ── Questions ───────────────────────────────────────────────────────────────


def test_a_global_question_gets_summaries_and_cites_chunks(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)
    rag.build_communities()

    answer = rag.query("What do Alice and Bob do?", mode="global")

    context = answer.context
    assert context.communities[0].title == "Alice and Bob"
    assert not context.communities[0].outdated
    assert {c.source for c in context.chunks} == {"one.md", "two.md"}
    assert [c.chunk_id for c in answer.citations] == [c.id for c in context.chunks]
    graphs = rag.graphs(context)
    assert {"EntityCommunity", "Entity"} <= {n.kind for n in graphs.ontology.nodes}
    assert "HAS_COMMUNITY_MEMBER" in {e.type for e in graphs.ontology.edges}


@pytest.mark.parametrize(
    "argument",
    [
        {"only": {"source": "one.md"}},
        {"as_of": "2026-01-01"},
        {"include_outdated": True},
    ],
)
def test_a_global_question_cannot_choose_documents(
    graph_driver: Any, tmp_path: Any, argument: dict[str, Any]
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)

    with pytest.raises(ValueError, match="global"):
        rag.query("Who?", mode="global", **argument)


def test_a_new_document_marks_the_communities_as_outdated(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)
    rag.build_communities()
    rag.ingest_text("Erin knows Frank.", source="more.md")

    context = rag.retrieve("Alice", mode="global")

    assert all(c.outdated for c in context.communities)


def test_a_removed_document_takes_its_summaries_with_it(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)
    rag.build_communities()

    rag.remove_document("one.md")

    assert [title for _, title in _stored(graph_driver)] == ["Carol and Dan"]
    assert _rows(graph_driver, "MATCH (c:EntityCommunity) RETURN c.stale AS s") == [
        [True]
    ]


def test_a_summary_of_a_document_that_is_outdated_now_is_left_out(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)
    rag.build_communities()
    rag.ingest_text("Nothing new.", source="three.md", replaces="one.md")

    context = rag.retrieve("Alice and Carol", mode="global")

    assert [c.title for c in context.communities] == ["Carol and Dan"]
    assert {c.source for c in context.chunks} == {"two.md"}


def test_a_document_that_is_removed_during_a_build_stays_removed(
    graph_driver: Any, tmp_path: Any
) -> None:
    class Removes(FakeSummarizer):
        def summarize(self, facts: CommunityFacts) -> CommunitySummary:
            if not self.asked:
                rag.remove_document("one.md")
            return super().summarize(facts)

    rag = build_rag(
        graph_driver,
        tmp_path,
        summarizer=Removes(),
        communities=_ON,
        limits={"concurrency": 1},
    )
    _ingest(rag)

    rag.build_communities()

    assert [title for _, title in _stored(graph_driver)] == ["Carol and Dan"]
    assert _rows(graph_driver, "MATCH (c:EntityCommunity) RETURN c.stale AS s") == [
        [True]
    ]


def test_a_document_that_is_removed_before_the_embedding_stays_removed(
    graph_driver: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)
    embed_batch = FakeEmbedder.embed_batch

    def remove_first(self: FakeEmbedder, texts: list[str]) -> list[list[float]]:
        rag.remove_document("one.md")
        return embed_batch(self, texts)

    monkeypatch.setattr(FakeEmbedder, "embed_batch", remove_first)

    rag.build_communities()

    assert [title for _, title in _stored(graph_driver)] == ["Carol and Dan"]


def test_a_document_that_arrives_during_a_build_marks_it_as_outdated(
    graph_driver: Any, tmp_path: Any
) -> None:
    class Ingests(FakeSummarizer):
        def summarize(self, facts: CommunityFacts) -> CommunitySummary:
            if not self.asked:
                rag.ingest_text("Erin knows Frank.", source="more.md")
            return super().summarize(facts)

    rag = build_rag(
        graph_driver,
        tmp_path,
        summarizer=Ingests(),
        communities=_ON,
        limits={"concurrency": 1},
    )
    _ingest(rag)

    rag.build_communities()

    assert _stale(graph_driver) == [True, True]


def test_a_build_without_a_change_is_not_outdated(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)

    rag.build_communities()

    assert _stale(graph_driver) == [False, False]


def test_related_documents_mark_the_communities_as_outdated(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)

    rag.build_communities()
    rag.relate_documents("two.md", "replaces", "one.md")
    after_relating = _stale(graph_driver)
    rag.build_communities()
    rag.unrelate_documents("two.md", "replaces", "one.md")

    assert after_relating == [True, True]
    assert _stale(graph_driver) == [True]


# ── A build that does not go to plan ────────────────────────────────────────


class Refuses(FakeSummarizer):
    """Has no answer for a community with one of these people."""

    def __init__(self, *names: str) -> None:
        super().__init__()
        self._names = names

    def summarize(self, facts: CommunityFacts) -> CommunitySummary:
        if any(name in line for name in self._names for line in facts.entities):
            raise ExtractionError("content filter")
        return super().summarize(facts)


def test_a_community_without_an_answer_is_left_out(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag = build_rag(
        graph_driver, tmp_path, summarizer=Refuses("Alice"), communities=_ON
    )
    _ingest(rag)

    report = rag.build_communities()

    assert [title for _, title in _stored(graph_driver)] == ["Carol and Dan"]
    assert report.communities == {0: 1}
    assert report.model_calls == 1
    assert report.failed_summaries == 1


def test_without_any_answer_the_old_communities_stay(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)
    rag.build_communities()
    stored = _stored(graph_driver)
    refuses = Refuses("Alice", "Carol")
    refuses.fingerprint = "other|1"
    rag = build_rag(graph_driver, tmp_path, summarizer=refuses, communities=_ON)

    with pytest.raises(ExtractionError, match="content filter"):
        rag.build_communities()

    assert _stored(graph_driver) == stored


def test_a_build_that_another_one_overtakes_keeps_the_communities(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    other, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)
    rag._store._driver = _Interrupted(
        graph_driver, "MERGE (c)-[:HAS_COMMUNITY_MEMBER]", other.build_communities
    )

    rag.build_communities()

    titles = sorted(title for _, title in _stored(graph_driver))
    assert titles == ["Alice and Bob", "Carol and Dan"]
    assert len(other.retrieve("Alice", mode="global").communities) == 2


def test_the_embedder_adds_the_prefix_of_a_question(
    graph_driver: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    rag, _ = _rag(
        graph_driver, tmp_path, embedding={"dim": 16, "query_prefix": "query: "}
    )
    _ingest(rag)
    rag.build_communities()
    asked: list[str] = []
    embed = FakeEmbedder.embed

    def record(self: FakeEmbedder, text: str) -> list[float]:
        asked.append(text)
        return embed(self, text)

    monkeypatch.setattr(FakeEmbedder, "embed", record)

    rag.retrieve("Who is Alice?", mode="global")

    assert asked == ["Who is Alice?"]


# ── A removal at the same time as the last step of a build ──────────────────


def test_a_document_that_is_removed_before_the_write_leaves_no_summary(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    other, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)
    rag.build_communities()
    rag._store._driver = _Interrupted(
        graph_driver,
        "MERGE (c:EntityCommunity",
        lambda: other.remove_document("one.md"),
    )

    rag.build_communities()

    assert [title for _, title in _stored(graph_driver)] == ["Carol and Dan"]


def test_a_summary_that_is_written_during_a_removal_does_not_stay(
    graph_driver: Any, tmp_path: Any
) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    other, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)
    late = StoredCommunity(
        id="late",
        level=0,
        title="Alice and Bob",
        summary="Alice knows Bob.",
        members=[],
        sources=["one.md"],
        embedding=[1.0] * 16,
    )
    shown: list[bool] = []
    rag._store._driver = _Interrupted(
        graph_driver,
        "MATCH (n:Chunk {source: $source}) DETACH DELETE n",
        lambda: shown.append(other._store.replace_communities([late])),
    )

    rag.remove_document("one.md")

    assert shown == [True]
    assert _stored(graph_driver) == []


def test_the_communities_are_committed(graph_driver: Any, tmp_path: Any) -> None:
    rag, _ = _rag(graph_driver, tmp_path)
    _ingest(rag)

    rag.build_communities()
    rollback = getattr(graph_driver, "rollback", lambda: None)
    rollback()
    stored = _stored(graph_driver)
    rag.relate_documents("two.md", "annex_of", "one.md")
    rollback()

    assert len(stored) == 2
    assert _stale(graph_driver) == [True, True]
