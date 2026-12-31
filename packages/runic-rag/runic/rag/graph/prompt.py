"""Reads for the two graphs of an answer.

The structure graph goes from the chunks of an answer up to their documents, with
their neighbours, references and related documents.  The thing graph has the things
and relations of the answer, their types and the chunks that support them.
"""

from __future__ import annotations

from itertools import pairwise
from typing import TYPE_CHECKING, Any

from runic.rag.core.domain import GraphEdge, GraphNode, SmallGraph

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence

    from runic.rag.core.domain import CommunityHit, RelationHit

__all__ = ["PromptReads"]

# How much of the text of a chunk or an element names its node.
_NAME = 80
# The most chunks that are shown for one thing or relation.
_SUPPORT = 3
# Sections are nested only a few levels deep; this stops a broken graph.
_MAX_DEPTH = 20


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= _NAME else f"{line[: _NAME - 1]}…"


class _Graph:
    """Collects each node and edge once."""

    def __init__(self) -> None:
        self._nodes: dict[str, GraphNode] = {}
        self._edges: dict[tuple[str, str, str], GraphEdge] = {}

    def node(self, key: str, kind: str, name: str, **properties: Any) -> None:
        if key not in self._nodes:
            self._nodes[key] = GraphNode(
                id=key,
                kind=kind,
                name=name,
                properties={k: v for k, v in properties.items() if v is not None},
            )

    def edge(self, source: str, label: str, target: str, **properties: Any) -> None:
        # Two documents can have two relations of different kinds.
        self._edges.setdefault(
            (source, f"{label}|{properties.get('kind')}", target),
            GraphEdge(
                source=source,
                target=target,
                type=label,
                properties={k: v for k, v in properties.items() if v is not None},
            ),
        )

    def __contains__(self, key: str) -> bool:
        return key in self._nodes

    def built(self) -> SmallGraph:
        """Return the graph without edges that lead to no node."""
        return SmallGraph(
            nodes=list(self._nodes.values()),
            edges=[
                edge
                for edge in self._edges.values()
                if edge.source in self._nodes and edge.target in self._nodes
            ],
        )


class PromptReads:
    """Reads against one OGM driver, mixed into the graph store."""

    _driver: Any

    def _read(self, statement: str, **params: Any) -> list[Any]:
        return list(self._driver.execute(statement, params).rows)

    # ── Structure ───────────────────────────────────────────────────────────

    def structure_graph(self, ids: Sequence[str]) -> SmallGraph:
        """Return the structure around the chunks *ids* that are in the graph."""
        graph = _Graph()
        used = self._add_chunk_nodes(graph, ids, used=True)
        if not used:
            return SmallGraph()
        self._add_neighbours(graph, used)
        parts = self._add_references(graph, used)
        self._add_parents(graph, used, parts)
        self._add_related(graph)
        return graph.built()

    def _add_chunk_nodes(
        self, graph: _Graph, ids: Sequence[str], *, used: bool
    ) -> list[str]:
        rows = self._read(
            "MATCH (c:Chunk) WHERE c.id IN $ids "
            "RETURN c.id AS id, c.text AS text, c.source AS source, c.page AS page",
            ids=list(ids),
        )
        for key, text, source, page in rows:
            graph.node(
                str(key),
                "Chunk",
                _short(str(text or "")),
                used=used,
                source=source,
                page=page,
            )
        found = {str(row[0]) for row in rows}
        return [key for key in dict.fromkeys(ids) if key in found]

    def _add_neighbours(self, graph: _Graph, used: list[str]) -> None:
        pairs = [
            (str(a), str(b))
            for a, b in self._read(
                "MATCH (a:Chunk)-[:NEXT_CHUNK]->(b:Chunk) "
                "WHERE a.id IN $ids OR b.id IN $ids "
                "RETURN a.id AS first, b.id AS second",
                ids=used,
            )
        ]
        others = sorted({key for pair in pairs for key in pair} - set(used))
        self._add_chunk_nodes(graph, others, used=False)
        for first, second in pairs:
            graph.edge(first, "NEXT_CHUNK", second)

    def _add_references(self, graph: _Graph, used: list[str]) -> list[str]:
        """Add the parts that the text of *used* names, and return their ids."""
        rows = self._read(
            "MATCH (c:Chunk)-[r:CROSS_REFERENCES]->(p) WHERE c.id IN $ids "
            "RETURN c.id AS id, p.id AS part, r.quote AS quote",
            ids=used,
        )
        for chunk, part, quote in rows:
            graph.edge(str(chunk), "CROSS_REFERENCES", str(part), quote=quote)
        return sorted({str(row[1]) for row in rows})

    def _add_parents(
        self, graph: _Graph, used: list[str], referenced: list[str]
    ) -> None:
        """Add the elements, sections and documents above the chunks and parts."""
        # A chunk of a part hangs below it, so its document needs no edge to it.
        placed: set[str] = set()
        holders: set[str] = set()
        for label in ("ContentElement", "ContentSection", "ContentDocument"):
            rows = self._read(
                f"MATCH (p:{label})-[:HAS_CHUNK]->(c:Chunk) WHERE c.id IN $ids "
                "RETURN p.id AS parent, c.id AS child",
                ids=used,
            )
            for parent, child in rows:
                holders.add(str(parent))
                if label != "ContentDocument" or str(child) not in placed:
                    graph.edge(str(parent), "HAS_CHUNK", str(child))
            placed |= {str(child) for _, child in rows}
        level = sorted(holders | set(referenced))
        for _ in range(_MAX_DEPTH):
            if not level:
                return
            self._add_part_nodes(graph, level)
            level = self._add_upwards(graph, level)

    def _add_part_nodes(self, graph: _Graph, ids: list[str]) -> None:
        for key, kind, text, caption, page in self._read(
            "MATCH (p:ContentElement) WHERE p.id IN $ids "
            "RETURN p.id AS id, p.kind AS kind, p.text AS text, "
            "p.caption AS caption, p.page AS page",
            ids=ids,
        ):
            name = _short(str(caption or text or kind))
            graph.node(str(key), "ContentElement", name, type=kind, page=page)
        for key, title, path in self._read(
            "MATCH (p:ContentSection) WHERE p.id IN $ids "
            "RETURN p.id AS id, p.title AS title, p.path AS path",
            ids=ids,
        ):
            graph.node(str(key), "ContentSection", str(title or ""), path=path)
        for key, title, source in self._read(
            "MATCH (p:ContentDocument) WHERE p.id IN $ids "
            "RETURN p.id AS id, p.title AS title, p.source AS source",
            ids=ids,
        ):
            graph.node(str(key), "ContentDocument", str(title or ""), source=source)

    def _add_upwards(self, graph: _Graph, ids: list[str]) -> list[str]:
        """Add what holds the sections and elements *ids*, and return their ids."""
        parents: set[str] = set()
        for label, relation in (
            ("ContentSection", "HAS_ELEMENT"),
            ("ContentDocument", "HAS_ELEMENT"),
            ("ContentSection", "HAS_SECTION"),
            ("ContentDocument", "HAS_SECTION"),
        ):
            for parent, child in self._read(
                f"MATCH (p:{label})-[:{relation}]->(c) WHERE c.id IN $ids "
                "RETURN p.id AS parent, c.id AS child",
                ids=ids,
            ):
                graph.edge(str(parent), relation, str(child))
                parents.add(str(parent))
        return sorted(key for key in parents if key not in graph)

    def _add_related(self, graph: _Graph) -> None:
        documents = [n.id for n in graph.built().nodes if n.kind == "ContentDocument"]
        rows = self._read(
            "MATCH (a:ContentDocument)-[r:RELATED_DOCUMENT]->(b:ContentDocument) "
            "WHERE a.id IN $ids OR b.id IN $ids "
            "RETURN a.id AS first, b.id AS second, r.kind AS kind, r.review AS review",
            ids=documents,
        )
        others = {str(key) for row in rows for key in row[:2]} - set(documents)
        self._add_part_nodes(graph, sorted(others))
        for first, second, kind, review in rows:
            graph.edge(
                str(first), "RELATED_DOCUMENT", str(second), kind=kind, review=review
            )

    # ── Things ──────────────────────────────────────────────────────────────

    def thing_graph(
        self,
        keys: Sequence[str],
        relations: Sequence[RelationHit],
        communities: Sequence[CommunityHit],
        *,
        chunks: Sequence[str],
        sources: Collection[str],
        parents: Callable[[str], list[str]],
    ) -> SmallGraph:
        """Return the things of an answer with their types and supporting chunks.

        *chunks* are those of the answer.  A thing that none of them mentions is
        shown with chunks of the documents in *sources*.  *parents* gives a type and
        all types above it, from the special to the general one.
        """
        graph = _Graph()
        members = self._add_communities(graph, communities)
        ends = [key for r in relations for key in (r.source_key, r.target_key)]
        wanted = list(dict.fromkeys([*keys, *ends, *(key for _, key in members)]))
        found = self._add_things(graph, wanted, parents)
        for community, key in members:
            graph.edge(community, "HAS_COMMUNITY_MEMBER", key)
        for hit in relations:
            graph.edge(
                hit.source_key,
                hit.rel_type,
                hit.target_key,
                description=hit.description or None,
            )
        self._add_support(graph, found, list(chunks), set(sources))
        return graph.built()

    def _add_communities(
        self, graph: _Graph, communities: Sequence[CommunityHit]
    ) -> list[tuple[str, str]]:
        """Add the communities and return (node of a community, key of a member)."""
        for hit in communities:
            graph.node(
                f"community:{hit.id}",
                "EntityCommunity",
                hit.title,
                level=hit.level,
                summary=hit.summary,
            )
        if not communities:
            return []
        rows = self._read(
            "MATCH (c:EntityCommunity)-[:HAS_COMMUNITY_MEMBER]->(e:Entity) "
            "WHERE c.community_id IN $ids AND c.ready = true "
            "RETURN c.community_id AS id, e.canonical_key AS key",
            ids=[hit.id for hit in communities],
        )
        return sorted((f"community:{key}", str(member)) for key, member in rows)

    def _add_things(
        self,
        graph: _Graph,
        keys: list[str],
        parents: Callable[[str], list[str]],
    ) -> list[str]:
        rows = self._read(
            "MATCH (e:Entity) WHERE e.canonical_key IN $keys "
            "RETURN e.canonical_key AS key, e.name AS name, e.type AS type",
            keys=keys,
        )
        for key, name, type_name in rows:
            graph.node(str(key), "Entity", str(name or ""), type=type_name)
            if not type_name:
                continue
            chain = parents(str(type_name))
            for each in chain:
                graph.node(f"type:{each}", "EntityType", each)
            graph.edge(str(key), "HAS_TYPE", f"type:{chain[0]}")
            for lower, upper in pairwise(chain):
                graph.edge(f"type:{lower}", "SUBTYPE_OF", f"type:{upper}")
        return [str(row[0]) for row in rows]

    def _add_support(
        self, graph: _Graph, keys: list[str], used: list[str], sources: set[str]
    ) -> None:
        rows = self._read(
            "MATCH (c:Chunk)-[:MENTIONS]->(e:Entity) WHERE e.canonical_key IN $keys "
            "RETURN e.canonical_key AS key, c.id AS id, c.source AS source "
            "ORDER BY key, source, id",
            keys=keys,
        )
        mentions: dict[str, list[tuple[str, str]]] = {}
        for key, chunk, source in rows:
            mentions.setdefault(str(key), []).append((str(chunk), str(source)))
        shown: dict[str, list[str]] = {}
        for key, places in mentions.items():
            here = [chunk for chunk, _ in places if chunk in used]
            other = [chunk for chunk, source in places if source in sources]
            shown[key] = (here or other)[:_SUPPORT]
        self._add_chunk_nodes(
            graph, sorted({c for chunks in shown.values() for c in chunks}), used=False
        )
        for key, chunks in shown.items():
            for chunk in chunks:
                graph.edge(chunk, "MENTIONS", key)
