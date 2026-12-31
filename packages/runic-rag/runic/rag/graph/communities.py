"""Reads and writes of the communities of things."""

from __future__ import annotations

import secrets
from collections import defaultdict
from itertools import batched, zip_longest
from typing import TYPE_CHECKING, Any

from runic.ogm import Session
from runic.rag.communities.domain import GraphRelation, GraphThing
from runic.rag.core.domain import CommunityHit
from runic.rag.core.values import value_without
from runic.rag.graph.chunks import STILL_READ

if TYPE_CHECKING:
    from collections.abc import Collection, Generator, Sequence

    from runic.rag.communities.domain import StoredCommunity

__all__ = ["CommunityReads"]

# Rows that one statement reads or writes.
_BATCH = 2000


class CommunityReads:
    """Reads and writes against one OGM driver, mixed into the graph store."""

    _driver: Any
    _dialect: Any

    def _all(self, statement: str, **params: Any) -> Generator[Any]:
        """Run a sorted *statement* in pages and yield its rows."""
        skip = 0
        while True:
            rows = self._driver.execute(
                f"{statement} SKIP {skip} LIMIT {_BATCH}", params
            ).rows
            yield from rows
            if len(rows) < _BATCH:
                return
            skip += _BATCH

    def community_things(self, without: Collection[str]) -> list[GraphThing]:
        """Return each thing, except those that only *without* documents mention."""
        places: dict[str, list[tuple[str, str]]] = defaultdict(list)
        hidden: set[str] = set()
        for key, chunk, source in self._all(
            "MATCH (c:Chunk)-[:MENTIONS]->(e:Entity) "
            "RETURN e.canonical_key AS key, c.id AS id, c.source AS source "
            "ORDER BY key, id"
        ):
            if source in without:
                hidden.add(str(key))
            else:
                places[str(key)].append((str(chunk), str(source)))
        return [
            GraphThing(
                key=str(key),
                name=str(name or ""),
                type=str(type_name or ""),
                description=str(
                    value_without(text, "description", stated, without) or ""
                ),
                places=tuple(places.get(str(key), ())),
            )
            for key, name, type_name, text, stated in self._all(
                "MATCH (e:Entity) RETURN e.canonical_key AS key, e.name AS name, "
                "e.type AS type, e.description AS description, "
                "e.value_sources AS stated ORDER BY key"
            )
            # A thing without a chunk comes from a person and stays.
            if str(key) in places or str(key) not in hidden
        ]

    def community_relations(self, without: Collection[str]) -> list[GraphRelation]:
        """Return each relation, except those that only *without* documents state."""
        rows = list(
            self._all(
                f"MATCH (a:Entity)-[r]->(b:Entity) WHERE {STILL_READ} "
                "RETURN a.canonical_key AS first, "
                "coalesce(r.rel_type, type(r)) AS rel, b.canonical_key AS second, "
                "coalesce(r.description, '') AS description, r.sources AS chunks, "
                "r.quotes AS quotes, r.documents AS documents, "
                "r.value_sources AS stated ORDER BY first, rel, second",
                without=list(without),
            )
        )
        excluded = self._chunks_of(without)
        found = []
        for first, rel, second, text, chunks, quotes, documents, stated in rows:
            kept = [
                (str(chunk), str(quote or ""))
                for chunk, quote in zip_longest(chunks or [], quotes or [])
                if chunk and chunk not in excluded
            ]
            found.append(
                GraphRelation(
                    source=str(first),
                    rel_type=str(rel),
                    target=str(second),
                    description=str(
                        value_without(text, "description", stated, without) or ""
                    ),
                    chunks=tuple(chunk for chunk, _ in kept),
                    quotes=tuple(quote for _, quote in kept if quote),
                    documents=tuple(
                        str(d) for d in documents or [] if d not in without
                    ),
                )
            )
        return found

    def _chunks_of(self, sources: Collection[str]) -> set[str]:
        if not sources:
            return set()
        rows = self._driver.execute(
            "MATCH (c:Chunk) WHERE c.source IN $sources RETURN c.id AS id",
            {"sources": list(sources)},
        ).rows
        return {str(row[0]) for row in rows}

    def failed_chunks(self) -> int:
        """Return the number of chunks whose extraction has failed."""
        rows = self._driver.execute(
            "MATCH (c:Chunk) WHERE c.extraction_status = 'failed' RETURN count(c) AS n",
            {},
        ).rows
        return int(rows[0][0])

    def replace_communities(self, communities: Sequence[StoredCommunity]) -> bool:
        """Write *communities* hidden, show them together and delete all others.

        Another build that finishes first deletes the hidden ones, and so does the
        removal of a document.  Then nothing is shown, and this returns False.

        A removal deletes the document first and then its communities.  Here they are
        written first and then compared with the documents.  So one of both always
        sees the other.
        """
        build = secrets.token_hex(8)
        expr = (
            self._dialect.vector_write("x.embedding")
            if self._dialect is not None
            else "x.embedding"
        )
        rows = [
            {**c.model_dump(), "key": f"{build}:{c.id}", "build": build}
            for c in communities
        ]
        with Session(self._driver) as session:
            for some in batched(rows, _BATCH, strict=False):
                batch = {"rows": list(some)}
                session.execute(
                    "UNWIND $rows AS x MERGE (c:EntityCommunity {id: x.key}) "
                    "SET c.community_id = x.id, c.level = x.level, c.title = x.title, "
                    "c.summary = x.summary, c.chunk_ids = x.chunks, "
                    "c.sources = x.sources, c.build = x.build, c.ready = false, "
                    f"c.stale = false, c.embedding = {expr}",
                    batch,
                )
                session.execute(
                    "UNWIND $rows AS x MATCH (c:EntityCommunity {id: x.key}) "
                    "UNWIND x.members AS member "
                    "MATCH (e:Entity {canonical_key: member}) "
                    "MERGE (c)-[:HAS_COMMUNITY_MEMBER]->(e)",
                    batch,
                )
            links = [
                {"up": row["key"], "down": f"{build}:{child}"}
                for row in rows
                for child in row["children"]
            ]
            for some in batched(links, _BATCH, strict=False):
                session.execute(
                    "UNWIND $rows AS x MATCH (a:EntityCommunity {id: x.up}), "
                    "(b:EntityCommunity {id: x.down}) MERGE (a)-[:HAS_SUBCOMMUNITY]->(b)",
                    {"rows": list(some)},
                )
        self.forget_removed_documents()
        with Session(self._driver) as session:
            # One statement switches, so a question sees the old ones or the new ones.
            switched = session.execute(
                "MATCH (own:EntityCommunity) WHERE own.build = $build "
                "WITH count(own) AS written WHERE written = $expected "
                "MATCH (c:EntityCommunity) SET c.ready = (c.build = $build) "
                "RETURN count(c) AS n",
                {"build": build, "expected": len(rows)},
            ).rows
            session.execute(
                "MATCH (c:EntityCommunity) WHERE c.ready = false DETACH DELETE c"
            )
        return not rows or bool(switched and switched[0][0])

    def forget_removed_documents(self) -> None:
        """Delete each community that uses a document or a chunk that is gone."""
        used = {
            str(key): ([str(s) for s in sources or []], [str(c) for c in chunks or []])
            for key, sources, chunks in self._all(
                "MATCH (c:EntityCommunity) RETURN c.id AS id, c.sources AS sources, "
                "c.chunk_ids AS chunks ORDER BY id"
            )
        }
        documents = self._existing(
            "ContentDocument",
            "source",
            {s for sources, _ in used.values() for s in sources},
        )
        chunks = self._existing(
            "Chunk", "id", {c for _, ids in used.values() for c in ids}
        )
        gone = [
            key
            for key, (sources, ids) in used.items()
            if not (documents.issuperset(sources) and chunks.issuperset(ids))
        ]
        if gone:
            with Session(self._driver) as session:
                session.execute(
                    "MATCH (c:EntityCommunity) WHERE c.id IN $gone DETACH DELETE c",
                    {"gone": gone},
                )

    def _existing(self, label: str, field: str, values: Collection[str]) -> set[str]:
        """Return those *values* that a node with *label* has in *field*."""
        found: set[str] = set()
        for some in batched(values, _BATCH, strict=False):
            rows = self._driver.execute(
                f"MATCH (n:{label}) WHERE n.{field} IN $some RETURN n.{field} AS value",
                {"some": list(some)},
            ).rows
            found.update(str(row[0]) for row in rows)
        return found

    def stored_communities(
        self,
    ) -> list[tuple[CommunityHit, list[float], list[str]]]:
        """Return each visible community with its embedding and its chunk ids."""
        rows = self._all(
            "MATCH (c:EntityCommunity) WHERE c.ready = true "
            "RETURN c.community_id AS id, c.level AS level, c.title AS title, "
            "c.summary AS summary, c.sources AS sources, c.stale AS stale, "
            "c.embedding AS embedding, c.chunk_ids AS chunks ORDER BY level, id"
        )
        return [
            (
                CommunityHit(
                    id=str(key),
                    level=int(level),
                    title=str(title or ""),
                    summary=str(summary or ""),
                    sources=[str(s) for s in sources or []],
                    outdated=bool(stale),
                ),
                list(embedding or []),
                [str(c) for c in chunks or []],
            )
            for key, level, title, summary, sources, stale, embedding, chunks in rows
        ]

    def mark_communities_outdated(self) -> None:
        """Mark all communities as older than the graph."""
        with Session(self._driver) as session:
            session.execute("MATCH (c:EntityCommunity) SET c.stale = true")
