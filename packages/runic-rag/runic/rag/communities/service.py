"""Builds the communities of a graph.

The build reads only the graph.  It finds the groups, lets a model summarize them
from the smallest level up, and makes the new ones visible when all are written.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from runic.rag.communities.domain import (
    CommunityBuildReport,
    CommunitySummary,
    StoredCommunity,
    community_id,
    facts_of,
    kept_clusters,
    weighted_edges,
)
from runic.rag.core.concurrency import ContentCache, parallel_map
from runic.rag.core.exceptions import ConfigError, ExtractionError
from runic.rag.versions.scope import Scope, as_day

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from runic.rag.communities.domain import (
        Cluster,
        CommunityFacts,
        GraphRelation,
        GraphThing,
    )
    from runic.rag.communities.ports import (
        CommunityDetector,
        CommunityStore,
        CommunitySummarizer,
    )
    from runic.rag.core.config import RagSettings

log = logging.getLogger(__name__)

__all__ = ["CommunityService"]


@dataclass(frozen=True)
class _Graph:
    """What a build reads.  An equal reading later means that nothing has changed."""

    things: list[GraphThing]
    relations: list[GraphRelation]


@dataclass(frozen=True)
class _Facts:
    facts: CommunityFacts
    chunks: list[str]
    sources: list[str]


class CommunityService:
    """Builds communities with the injected detector and summarizer.

    *embed* returns a vector for each text, by the text.
    """

    def __init__(
        self,
        store: CommunityStore,
        detector: CommunityDetector,
        summarizer: CommunitySummarizer,
        embed: Callable[[list[str]], dict[str, list[float]]],
        settings: RagSettings,
    ) -> None:
        self._store = store
        self._detector = detector
        self._summarizer = summarizer
        self._embed = embed
        self._settings = settings
        self._cache = ContentCache(settings.cache_dir)

    def build(self, *, dry_run: bool = False) -> CommunityBuildReport:
        """Find and summarize the communities; return what was done.

        With *dry_run* only the groups are found, and no model is asked.
        """
        graph = self._read()
        things = {t.key: t for t in graph.things}
        if not things:
            raise ConfigError(
                "The graph has no entities. Turn the extraction on and run "
                "'python -m runic.rag extract' first."
            )
        failed = self._store.failed_chunks()
        if failed:
            log.warning(
                "%d chunks have no entities and are not in any community", failed
            )
        relations = [
            r for r in graph.relations if r.source in things and r.target in things
        ]
        edges = weighted_edges(relations)
        settings = self._settings.communities
        clusters = self._detector.detect(edges, max_size=settings.max_size)
        kept = kept_clusters(clusters, settings.min_size)
        connected = {key for a, b, _ in edges for key in (a, b)}
        report = CommunityBuildReport(
            communities=dict(sorted(Counter(c.level for c in kept.values()).items())),
            model_calls=len(kept),
            unconnected=len(things) - len(connected),
            failed_chunks=failed,
            dry_run=dry_run,
        )
        if dry_run:
            return report
        summarized, calls = self._summarize(kept, things, relations)
        vectors = self._embed([_embedded(c) for c in summarized])
        # Checked after the last request to a model, because each one takes long.
        communities = self._still_there(summarized)
        shown = self._store.replace_communities(
            [
                c.model_copy(update={"embedding": vectors[_embedded(c)]})
                for c in communities
            ]
        )
        if not shown:
            log.warning(
                "The communities of this build are not used, because another build "
                "has finished or a document was removed meanwhile"
            )
        elif self._read() != graph:
            self._store.mark_communities_outdated()
        log.info("Built %d communities with %d model calls", len(communities), calls)
        levels = Counter(c.level for c in summarized)
        return report.model_copy(
            update={
                "communities": dict(sorted(levels.items())),
                "model_calls": calls,
                "failed_summaries": len(kept) - len(summarized),
            }
        )

    def _read(self) -> _Graph:
        """Read what the documents that are valid today support."""
        without = Scope.on(as_day(None), self._store.documents()).without
        return _Graph(
            self._store.community_things(without),
            self._store.community_relations(without),
        )

    def _still_there(self, communities: list[StoredCommunity]) -> list[StoredCommunity]:
        """Leave out what uses a document that was removed during the build."""
        documents = {d.source for d in self._store.documents()}
        ids = list(dict.fromkeys(key for c in communities for key in c.chunks))
        chunks = {chunk.id for chunk in self._store.get_chunks(ids)}
        return [
            c
            for c in communities
            if documents.issuperset(c.sources) and chunks.issuperset(c.chunks)
        ]

    def _summarize(
        self,
        kept: Mapping[int, Cluster],
        things: Mapping[str, GraphThing],
        relations: Sequence[GraphRelation],
    ) -> tuple[list[StoredCommunity], int]:
        """Summarize the groups from the lowest level up, one level at a time.

        A group without an answer is left out, and the group above it reads its facts.
        If no group gets an answer, the error of the last one is raised.
        """
        done: dict[int, StoredCommunity] = {}
        failure: ExtractionError | None = None
        calls = 0
        for level in sorted({c.level for c in kept.values()}, reverse=True):
            positions = [p for p, c in kept.items() if c.level == level]
            parts = {
                p: [done[i] for i, c in kept.items() if c.parent == p and i in done]
                for p in positions
            }
            read = [
                _Facts(*facts_of(set(kept[p].members), things, relations, parts[p]))
                for p in positions
            ]
            answers = parallel_map(
                self._summary, read, max_workers=self._settings.limits.concurrency
            )
            for position, found, answer in zip(positions, read, answers, strict=True):
                if isinstance(answer, ExtractionError):
                    log.warning(
                        "A community of level %d is left out: %s", level, answer
                    )
                    failure = answer
                    continue
                summary, asked = answer
                cluster = kept[position]
                calls += asked
                done[position] = StoredCommunity(
                    id=community_id(level, cluster.members),
                    level=level,
                    title=summary.title,
                    summary=summary.summary,
                    members=list(cluster.members),
                    children=[part.id for part in parts[position]],
                    chunks=found.chunks,
                    sources=found.sources,
                )
        if failure is not None and not done:
            raise failure
        return list(done.values()), calls

    def _summary(self, read: _Facts) -> tuple[CommunitySummary, bool] | ExtractionError:
        """Return the summary and whether the model was asked for it, or its error."""
        key = f"community|{self._summarizer.fingerprint}|{read.facts.model_dump_json()}"
        if (cached := self._cache.get(key)) is not None:
            return CommunitySummary.model_validate(cached), False
        try:
            summary = self._summarizer.summarize(read.facts)
        except ExtractionError as exc:
            return exc
        self._cache.set(key, summary.model_dump())
        return summary, True


def _embedded(community: StoredCommunity) -> str:
    return f"{community.title}\n{community.summary}"
