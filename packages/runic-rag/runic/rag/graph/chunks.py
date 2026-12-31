"""Reads of the content layer: chunks, their neighbours and their facts.

:class:`ChunkReads` is the part of the graph store that searches the
``Chunk`` nodes directly and walks from a hit to what belongs to it, e.g. the
chunk before and after it, its page, its section and the relations that were
read in it.

Every word of a question is looked up on its own.  No sign can then change the
meaning of the query, any word may match, and the document frequency of each
word is known, so a rare word counts more than a common one.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from runic.cypher import property_ref
from runic.rag.core.domain import ChunkHit, RelationHit
from runic.rag.core.text import content_words, rarity
from runic.rag.core.values import value_without
from runic.rag.core.vectors import cosine_score
from runic.rag.graph.dialects import _Dialect, _is_index_missing

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

log = logging.getLogger(__name__)

__all__ = [
    "RELATION_COLUMNS",
    "STILL_READ",
    "ChunkReads",
    "chunk_filter",
    "relation_hit",
]

# What a relation ``(a)-[r]->(b)`` is shown with.  Every column has an alias,
# because Apache AGE names the columns of the result after it.
RELATION_COLUMNS = (
    "a.canonical_key AS sk, a.name AS sn, a.type AS st, "
    "coalesce(r.rel_type, type(r)) AS rel, coalesce(r.description, '') AS description, "
    "b.canonical_key AS tk, b.name AS tn, b.type AS tt, b.value AS tv, "
    "r.documents AS documents, r.value_sources AS stated, "
    "b.value_sources AS target_stated"
)

# Whether a document that is not in ``$without`` has the relation ``r``.  One without
# documents comes from a person.
STILL_READ = (
    "(size($without) = 0 OR size(coalesce(r.documents, [])) = 0 OR "
    "size([d IN coalesce(r.documents, []) WHERE NOT d IN $without]) > 0)"
)

# A filter is applied after the index search, so the search must go wider.  If too
# few hits are left even then, all chunks of the filter are compared.
_FILTER_FACTOR = 8

_NEIGHBOURS = {
    "before": "MATCH (c:Chunk)<-[:NEXT_CHUNK*1..{n}]-(o:Chunk)",
    "after": "MATCH (c:Chunk)-[:NEXT_CHUNK*1..{n}]->(o:Chunk)",
    "page": "MATCH (c:Chunk)<-[:HAS_CHUNK]-(:ContentPage)-[:HAS_CHUNK]->(o:Chunk)",
    "section": (
        "MATCH (c:Chunk)<-[:HAS_CHUNK]-(:ContentSection)-[:HAS_CHUNK]->(o:Chunk)"
    ),
}

# What a reference can lead to: a part with a text of its own, or else what is in it.
_PARTS = (
    "(p:ContentElement)",
    "(p:ContentSection)",
    "(p:ContentSection)-[:HAS_SECTION]->(:ContentSection)",
    "(p:ContentSection)-[:HAS_SECTION]->(:ContentSection)"
    "-[:HAS_SECTION]->(:ContentSection)",
)


def relation_hit(row: Sequence[Any], without: Collection[str] = ()) -> RelationHit:
    """Build a hit from a row with :data:`RELATION_COLUMNS`.

    It has nothing that only the documents in *without* state.
    """
    documents = dict.fromkeys(str(d) for d in row[9] or [])
    description = value_without(row[4], "description", row[10], without)
    value = value_without(row[8], "value", row[11], without)
    return RelationHit(
        source_key=str(row[0]),
        source_name=str(row[1] or ""),
        source_type=str(row[2] or ""),
        rel_type=str(row[3] or ""),
        description=str(description or ""),
        target_key=str(row[5]),
        target_name=str(row[6] or ""),
        target_type=str(row[7] or ""),
        target_value=str(value or ""),
        documents=[document for document in documents if document not in without],
    )


def chunk_filter(
    variable: str, only: Mapping[str, Any] | None, without: Collection[str] = ()
) -> tuple[str, dict[str, Any]]:
    """Build the WHERE clause and the parameters for a filter on chunks.

    A chunk must have the values in *only*, and its document must not be in *without*.
    """
    tests: list[str] = []
    params: dict[str, Any] = {}
    for number, (name, value) in enumerate((only or {}).items()):
        tests.append(f"{property_ref(variable, name)} = $only_{number}")
        params[f"only_{number}"] = value
    if without:
        tests.append(f"NOT {variable}.source IN $without")
        params["without"] = list(without)
    return (" WHERE " + " AND ".join(tests) if tests else ""), params


class ChunkReads:
    """Chunk search and graph context, mixed into the graph store."""

    _driver: Any
    _dialect: _Dialect | None

    # ── Search ──────────────────────────────────────────────────────────────

    def chunks_by_words(
        self,
        words: Sequence[str],
        *,
        k: int,
        only: Mapping[str, Any] | None = None,
        without: Collection[str] = (),
    ) -> dict[str, str]:
        """Return the *k* chunks that hold the rarest *words*, as id → text.

        The text starts with the section path, because a heading often holds the
        word that the chunk itself leaves out.
        """
        if not words:
            return {}
        if self._dialect is None or self._dialect.fulltext_proc is None:
            return self._scan_words(words, k, only, without)
        try:
            return self._index_words(words, k, only, without)
        except Exception as exc:  # noqa: BLE001 - classify before degrading
            if not _is_index_missing(exc):
                raise
            log.warning(
                "Fulltext index for Chunk missing; reading all chunks instead "
                "(did you call bootstrap_schema?): %s",
                exc,
            )
            return self._scan_words(words, k, only, without)

    def _index_words(
        self,
        words: Sequence[str],
        k: int,
        only: Mapping[str, Any] | None,
        without: Collection[str],
    ) -> dict[str, str]:
        dialect = self._dialect
        assert dialect is not None  # narrowed by the caller  # noqa: S101
        total = self._driver.execute("MATCH (c:Chunk) RETURN count(c) AS n", {})
        count = int(total.rows[0][0]) if total.rows else 0
        proc = dialect.fulltext_proc("Chunk")
        where, params = chunk_filter("node", only, without)
        if "$k" in proc:
            params["k"] = max(1, count)
        weights: dict[str, float] = defaultdict(float)
        for word in words:
            result = self._driver.execute(
                f"{proc}{where} RETURN node.id AS id", {**params, "q": word}
            )
            found = {str(row[0]) for row in result.rows if row[0] is not None}
            for key in found:
                weights[key] += rarity(max(count, len(found)), len(found))
        best = sorted(weights, key=lambda key: (-weights[key], key))[:k]
        result = self._driver.execute(
            "MATCH (c:Chunk) WHERE c.id IN $ids "
            "RETURN c.id AS id, c.section_path AS section, c.text AS text",
            {"ids": best},
        )
        return {str(row[0]): f"{row[1] or ''}\n{row[2] or ''}" for row in result.rows}

    def _scan_words(
        self,
        words: Sequence[str],
        k: int,
        only: Mapping[str, Any] | None,
        without: Collection[str],
    ) -> dict[str, str]:
        """Read all chunks and compare the words in Python (every backend)."""
        where, params = chunk_filter("c", only, without)
        result = self._driver.execute(
            f"MATCH (c:Chunk){where} "
            "RETURN c.id AS id, c.section_path AS section, c.text AS text",
            params,
        )
        texts = {str(row[0]): f"{row[1] or ''}\n{row[2] or ''}" for row in result.rows}
        asked = set(words)
        holds = {key: asked & set(content_words(text)) for key, text in texts.items()}
        holders = {
            word: sum(word in found for found in holds.values()) for word in asked
        }
        weights = {
            key: sum(rarity(len(texts), holders[word]) for word in sorted(found))
            for key, found in holds.items()
            if found
        }
        best = sorted(weights, key=lambda key: (-weights[key], key))[:k]
        return {key: texts[key] for key in best}

    def chunks_by_vector(
        self,
        query_vec: Sequence[float],
        *,
        k: int,
        only: Mapping[str, Any] | None = None,
        without: Collection[str] = (),
    ) -> list[str]:
        """Return the ids of the *k* chunks closest in meaning, best first."""
        if self._dialect is None or not self._dialect.native_vector:
            return self._scan_vectors(query_vec, k, only, without)
        where, params = chunk_filter("node", only, without)
        wide = k * _FILTER_FACTOR if where else k
        proc = self._dialect.vector_proc("Chunk", "embedding", wide)
        params["q"] = list(query_vec)
        if "$k" in proc:
            params["k"] = wide
        try:
            result = self._driver.execute(
                f"{proc}{where} RETURN node.id AS id, score AS score", params
            )
        except Exception as exc:  # noqa: BLE001 - classify before degrading
            if not _is_index_missing(exc):
                raise
            log.warning(
                "Vector index for Chunk missing; comparing all chunks instead "
                "(did you call bootstrap_schema?): %s",
                exc,
            )
            return self._scan_vectors(query_vec, k, only, without)
        normalize = self._dialect.normalize
        scored = [(-normalize(row[1]), str(row[0])) for row in result.rows if row[0]]
        if where and len(scored) < k:
            # Closer chunks of other documents took the places in the index search.
            return self._scan_vectors(query_vec, k, only, without)
        return [key for _, key in sorted(scored)][:k]

    def _scan_vectors(
        self,
        query_vec: Sequence[float],
        k: int,
        only: Mapping[str, Any] | None,
        without: Collection[str],
    ) -> list[str]:
        where, params = chunk_filter("c", only, without)
        result = self._driver.execute(
            f"MATCH (c:Chunk){where} RETURN c.id AS id, c.embedding AS embedding",
            params,
        )
        scored = [
            (-cosine_score(query_vec, list(row[1])), str(row[0]))
            for row in result.rows
            if row[0] is not None and row[1] is not None
        ]
        return [key for _, key in sorted(scored)][:k]

    # ── From a chunk to what belongs to it ──────────────────────────────────

    def get_chunks(self, ids: Sequence[str]) -> list[ChunkHit]:
        """Read chunks by id, in the order of *ids*."""
        if not ids:
            return []
        result = self._driver.execute(
            "MATCH (c:Chunk) WHERE c.id IN $ids "
            "RETURN c.id AS id, c.text AS text, c.source AS source, c.seq AS seq, "
            "c.title AS title, c.section_path AS section, c.page AS page, "
            "c.own_text AS own_text",
            {"ids": list(ids)},
        )
        found = {
            str(row[0]): ChunkHit(
                id=str(row[0]),
                text=str(row[1] or ""),
                source=str(row[2] or ""),
                score=1.0,
                seq=int(row[3] or 0),
                title=str(row[4] or ""),
                section=str(row[5] or ""),
                page=None if row[6] is None else int(row[6]),
                own_text=None if row[7] is None else str(row[7]),
            )
            for row in result.rows
        }
        return [found[key] for key in dict.fromkeys(ids) if key in found]

    def document_titles(self) -> list[str]:
        """Return the titles of all documents in the graph."""
        result = self._driver.execute(
            "MATCH (d:ContentDocument) RETURN DISTINCT d.title AS title", {}
        )
        return sorted(str(row[0]) for row in result.rows if row[0])

    def chunks_around(
        self,
        ids: Sequence[str],
        *,
        before: int = 0,
        after: int = 0,
        page: bool = False,
        section: bool = False,
        chapter: bool = False,
        document: bool = False,
    ) -> dict[str, list[str]]:
        """Return each chunk together with its neighbours, in reading order."""
        near: dict[str, set[str]] = {key: {key} for key in ids}
        steps = {"before": before, "after": after, "page": page, "section": section}
        for name, wanted in steps.items():
            if not wanted or not ids:
                continue
            pattern = _NEIGHBOURS[name].format(n=int(wanted))
            result = self._driver.execute(
                f"{pattern} WHERE c.id IN $ids RETURN c.id AS id, o.id AS other",
                {"ids": list(ids)},
            )
            for key, other in result.rows:
                near[str(key)].add(str(other))
        if chapter and ids:
            self._add_chapters(near)
        if document and ids:
            self._add_documents(near)
        order = self._places(sorted(set().union(*near.values(), ())))
        return {
            key: sorted((o for o in others if o in order), key=order.__getitem__)
            for key, others in near.items()
        }

    def _add_chapters(self, near: dict[str, set[str]]) -> None:
        """Add all chunks of the chapter of each chunk in *near*."""
        chapters = self._pairs(
            "MATCH (c:Chunk)<-[:HAS_CHUNK]-(s:ContentSection) "
            "WHERE c.id IN $ids AND s.chapter_id IS NOT NULL "
            "RETURN c.id AS id, s.chapter_id AS other",
            sorted(near),
        )
        chunks = self._pairs(
            "MATCH (s:ContentSection)-[:HAS_CHUNK]->(o:Chunk) "
            "WHERE s.chapter_id IN $ids RETURN s.chapter_id AS id, o.id AS other",
            sorted(set().union(*chapters.values(), ())),
        )
        for key, found in chapters.items():
            near[key].update(*(chunks[chapter] for chapter in found))

    def _add_documents(self, near: dict[str, set[str]]) -> None:
        """Add all chunks of the document of each chunk in *near*."""
        sources = self._pairs(
            "MATCH (c:Chunk) WHERE c.id IN $ids RETURN c.id AS id, c.source AS other",
            sorted(near),
        )
        chunks = self._pairs(
            "MATCH (o:Chunk) WHERE o.source IN $ids "
            "RETURN o.source AS id, o.id AS other",
            sorted(set().union(*sources.values(), ())),
        )
        for key, found in sources.items():
            near[key].update(*(chunks[source] for source in found))

    def referenced_chunks(
        self, ids: Sequence[str], *, without: Collection[str] = ()
    ) -> dict[str, list[str]]:
        """Return the chunks that each of *ids* refers to, in reading order.

        A section without a text of its own stands for the sections in it.  Another
        document is only its first chunk, and none if it is in *without*.
        """
        if not ids:
            return {}
        parts = self._pairs(
            "MATCH (c:Chunk)-[:CROSS_REFERENCES]->(p) WHERE c.id IN $ids "
            "RETURN c.id AS id, p.id AS other",
            ids,
        )
        wanted = sorted(set().union(*parts.values(), ()))
        texts: dict[str, set[str]] = defaultdict(set)
        for pattern in _PARTS:
            missing = [part for part in wanted if not texts[part]]
            texts |= self._pairs(
                f"MATCH {pattern}-[:HAS_CHUNK]->(o:Chunk) WHERE p.id IN $ids "
                "RETURN p.id AS id, o.id AS other",
                missing,
            )
        found = {
            key: set().union(*(texts[part] for part in named))
            for key, named in parts.items()
        }
        for key, first in self._first_of_documents(ids, without):
            found.setdefault(key, set()).add(first)
        order = self._places(sorted(set().union(*found.values(), ())))
        return {
            key: sorted((o for o in others if o in order), key=order.__getitem__)
            for key, others in found.items()
        }

    def _first_of_documents(
        self, ids: Sequence[str], without: Collection[str]
    ) -> list[tuple[str, str]]:
        """Return the first chunk of each document that one of *ids* names."""
        rows = self._driver.execute(
            "MATCH (c:Chunk) WHERE c.id IN $ids "
            "WITH collect(DISTINCT c.source) AS sources "
            "MATCH (a:ContentDocument)-[r:RELATED_DOCUMENT]->(b:ContentDocument) "
            "WHERE a.source IN sources AND r.kind = 'references' "
            "AND NOT b.source IN $without "
            "RETURN r.sources AS chunks, b.source AS target",
            {"ids": list(ids), "without": list(without)},
        ).rows
        named = [
            (str(key), str(target))
            for chunks, target in rows
            for key in chunks or []
            if key in ids
        ]
        chunks = self._pairs(
            "MATCH (o:Chunk) WHERE o.source IN $ids "
            "RETURN o.source AS id, o.id AS other",
            sorted({target for _, target in named}),
        )
        order = self._places(sorted(set().union(*chunks.values(), ())))
        return [
            (key, min(chunks[target], key=order.__getitem__))
            for key, target in named
            if chunks[target]
        ]

    def _pairs(self, statement: str, ids: Sequence[str]) -> dict[str, set[str]]:
        """Run a *statement* with the columns id and other for *ids*, if there are any."""
        found: dict[str, set[str]] = defaultdict(set)
        if ids:
            for key, other in self._driver.execute(statement, {"ids": list(ids)}).rows:
                found[str(key)].add(str(other))
        return found

    def _places(self, ids: Sequence[str]) -> dict[str, tuple[str, int, str]]:
        """Return a key for each of *ids* that sorts them in reading order."""
        if not ids:
            return {}
        rows = self._driver.execute(
            "MATCH (c:Chunk) WHERE c.id IN $ids "
            "RETURN c.id AS id, c.source AS source, c.seq AS seq",
            {"ids": list(ids)},
        ).rows
        return {
            str(key): (str(source), int(seq or 0), str(key))
            for key, source, seq in rows
        }

    def facts_of_chunks(
        self,
        ids: Sequence[str],
        *,
        limit: int,
        only_here: bool = False,
        relations: Sequence[str] = (),
        without: Collection[str] = (),
    ) -> list[RelationHit]:
        """Return relations of the things that *ids* mention.

        Relations that were read in one of the chunks come first.  With
        *only_here* no other relation is returned, e.g. because a filter must
        not be left through a thing that several documents share.  *relations*
        names the only relations to return; an empty list allows all.  What only the
        documents in *without* state is left out.
        """
        if not ids or limit < 1:
            return []
        read_here = "size([s IN sources WHERE s IN $ids])"
        where = f"WHERE {read_here} > 0 " if only_here else ""
        result = self._driver.execute(
            "MATCH (c:Chunk)-[:MENTIONS]->(a:Entity)-[r]->(b:Entity) "
            "WHERE c.id IN $ids AND (size($types) = 0 OR type(r) IN $types) "
            f"AND {STILL_READ} WITH DISTINCT a, r, b "
            "WITH a, r, b, coalesce(r.sources, [coalesce(r.source_chunk, '')]) "
            f"AS sources {where}"
            f"WITH a, r, b, {read_here} AS here, size(sources) AS weight "
            f"RETURN {RELATION_COLUMNS}, here AS here, weight AS weight "
            "ORDER BY here DESC, weight DESC, sk, rel, tk "
            f"LIMIT {int(limit)}",
            {"ids": list(ids), "types": list(relations), "without": list(without)},
        )
        return [relation_hit(row, without) for row in result.rows]
