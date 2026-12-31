"""The values of a build of communities, and the pure rules for it.

A community is a group of things with many relations among each other.  A large one
is split into smaller ones, which gives several levels; level 0 is the highest.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

__all__ = [
    "Cluster",
    "CommunityBuildReport",
    "CommunityFacts",
    "CommunitySummary",
    "GraphRelation",
    "GraphThing",
    "StoredCommunity",
    "community_id",
    "facts_of",
    "kept_clusters",
    "weighted_edges",
]

# Characters of the facts of one community in a prompt.
_FACT_CHARS = 12_000
# Chunks that a stored community names.
_CHUNKS = 50


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Cluster(_Frozen):
    """A group of things that a detector has found.

    ``members`` are their keys.  ``parent`` is the position of the larger group that
    holds this one in the list of the detector, and ``None`` for a group of level 0.
    """

    members: tuple[str, ...]
    level: int
    parent: int | None = None


class GraphThing(_Frozen):
    """A thing with the chunks that mention it, as (chunk id, source)."""

    key: str
    name: str
    type: str = ""
    description: str = ""
    places: tuple[tuple[str, str], ...] = ()


class GraphRelation(_Frozen):
    """A relation between two things, with what supports it."""

    source: str
    rel_type: str
    target: str
    description: str = ""
    chunks: tuple[str, ...] = ()
    quotes: tuple[str, ...] = ()
    documents: tuple[str, ...] = ()


class CommunitySummary(_Frozen):
    """What a model says about one community."""

    title: str
    summary: str


class CommunityFacts(_Frozen):
    """What the model reads to summarize one community.

    ``parts`` are the summaries of the smaller communities in it.  ``entities`` and
    ``relations`` then only hold what no part covers.
    """

    entities: list[str] = Field(default_factory=list)
    relations: list[str] = Field(default_factory=list)
    quotes: list[str] = Field(default_factory=list)
    parts: list[CommunitySummary] = Field(default_factory=list)


class StoredCommunity(_Frozen):
    """A community as it is written to the graph."""

    id: str
    level: int
    title: str
    summary: str
    members: list[str]
    children: list[str] = Field(default_factory=list)
    chunks: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    embedding: list[float] | None = None


class CommunityBuildReport(_Frozen):
    """What a build has done, or what it would do.

    ``communities`` counts them by level.  ``model_calls`` is the number of summaries
    that the model has written; a dry run names the most that it would have to write.
    ``unconnected`` counts the things without a relation, which belong to no
    community, and ``failed_chunks`` the chunks whose things are missing.
    ``failed_summaries`` counts the communities that the model could not summarize and
    that are therefore left out.
    """

    communities: dict[int, int] = Field(default_factory=dict)
    model_calls: int = 0
    unconnected: int = 0
    failed_chunks: int = 0
    failed_summaries: int = 0
    dry_run: bool = False


def community_id(level: int, members: Iterable[str]) -> str:
    """Return the same id for the same group of things."""
    text = "\x1f".join([str(level), *sorted(members)])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def weighted_edges(
    relations: Iterable[GraphRelation],
) -> list[tuple[str, str, float]]:
    """Return one sorted edge for each pair of things, weighted by its chunks.

    A relation that a person has added has no chunk and counts as one.
    """
    chunks: dict[tuple[str, str], set[str]] = defaultdict(set)
    plain: dict[tuple[str, str], int] = defaultdict(int)
    for relation in relations:
        if relation.source == relation.target:
            continue
        first, second = sorted((relation.source, relation.target))
        chunks[first, second].update(relation.chunks)
        plain[first, second] += not relation.chunks
    return [
        (a, b, float(len(found) + plain[a, b]))
        for (a, b), found in sorted(chunks.items())
    ]


def kept_clusters(clusters: Sequence[Cluster], min_size: int) -> dict[int, Cluster]:
    """Return the clusters that are large enough for a summary, by their position."""
    return {
        position: cluster
        for position, cluster in enumerate(clusters)
        if len(cluster.members) >= min_size
    }


def facts_of(
    members: Collection[str],
    things: Mapping[str, GraphThing],
    relations: Sequence[GraphRelation],
    parts: Sequence[StoredCommunity],
) -> tuple[CommunityFacts, list[str], list[str]]:
    """Return the facts of a community, the chunks and the sources behind them.

    What the *parts* cover is not listed again.  Relations between two parts are.
    """
    inside = [r for r in relations if r.source in members and r.target in members]
    covered = [set(part.members) for part in parts]
    loose = sorted(set(members) - set().union(*covered, set()))
    between = [
        r
        for r in inside
        if not any(r.source in group and r.target in group for group in covered)
    ]
    entities = [_thing_line(things[key]) for key in loose]
    lines = [
        f"{things[r.source].name} {r.rel_type} {things[r.target].name}"
        + (f": {r.description}" if r.description else "")
        for r in between
    ]
    facts = CommunityFacts(
        entities=_fitting(entities),
        relations=_fitting(lines),
        quotes=_fitting(list(dict.fromkeys(q for r in between for q in r.quotes if q))),
        parts=[CommunitySummary(title=p.title, summary=p.summary) for p in parts],
    )
    places = [place for key in sorted(members) for place in things[key].places]
    chunks = dict.fromkeys(
        [c for r in inside for c in r.chunks] + [chunk for chunk, _ in places]
    )
    sources = {source for _, source in places}
    sources |= {document for r in inside for document in r.documents}
    return facts, list(chunks)[:_CHUNKS], sorted(sources)


def _thing_line(thing: GraphThing) -> str:
    kind = f" ({thing.type})" if thing.type else ""
    detail = f": {thing.description}" if thing.description else ""
    return f"{thing.name}{kind}{detail}"


def _fitting(lines: list[str]) -> list[str]:
    """Return the first *lines* that fit into a prompt."""
    size = 0
    for number, line in enumerate(lines):
        size += len(line)
        if size > _FACT_CHARS:
            return lines[:number]
    return lines
