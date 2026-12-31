"""Writes of the content layer and of typed facts, and the removal of a document.

:class:`ContentWrites` is mixed into the unit of work of the graph store.  All
statements work on batches of rows and MERGE, so writing a document twice
changes nothing.

Labels, relation types and field names come from the checked ontology file and
never from a model.  Everything that a model wrote is passed as a parameter.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from itertools import batched
from typing import TYPE_CHECKING, Any

from runic.cypher import escape_identifier, property_ref
from runic.rag.core.text import plain_name
from runic.rag.core.values import value_sources
from runic.rag.graph.values import ValueWrites

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from runic.ogm import Session
    from runic.rag.documents.content import ContentLayer
    from runic.rag.extraction.facts import Fact, GraphFacts, Thing

__all__ = ["ContentWrites"]

_BATCH = 500
# All nodes of a document know its source.  The document itself goes last, so an
# interrupted removal can be repeated.
_DOCUMENT_LABELS = (
    "Chunk",
    "ContentElement",
    "ContentSection",
    "ContentPage",
    "ContentDocument",
)


class ContentWrites(ValueWrites):
    """Batched MERGE statements against one OGM session."""

    _session: Session
    _vector_expr: str
    _multi_label: bool

    def write_content(self, layer: ContentLayer) -> None:
        """MERGE the document with everything in it, and link its chunks.

        The chunks themselves are written with ``add_chunk`` before.
        """
        self._merge_nodes("ContentDocument", [layer.document])
        self._merge_nodes("ContentSection", layer.sections)
        self._merge_nodes("ContentElement", layer.elements)
        self._merge_nodes("ContentPage", layer.pages)
        for (source, edge, target), rows in layer.edges.items():
            properties = sorted(rows[0].keys() - {"a", "b"})
            fields = f" SET {_assignments('r', properties)}" if properties else ""
            self._run_rows(
                f"MATCH (a:{escape_identifier(source)} {{id: x.a}}), "
                f"(b:{escape_identifier(target)} {{id: x.b}}) "
                f"MERGE (a)-[r:{escape_identifier(edge)}]->(b){fields}",
                rows,
            )

    def write_facts(
        self,
        facts: GraphFacts,
        vectors: dict[str, list[float]],
        *,
        source: str,
        version: str,
        model: str,
    ) -> None:
        """MERGE typed things and relations with their metadata and sources.

        *vectors* holds the embedding of each thing by its key.
        """
        stamp = {
            "now": datetime.now(UTC).isoformat(timespec="seconds"),
            "source": source,
            "version": version,
            "model": model,
        }
        things: dict[tuple[str, ...], list[Thing]] = defaultdict(list)
        for thing in facts.things:
            things[thing.labels].append(thing)
        for labels, group in things.items():
            self._merge_things(labels, group, vectors, stamp)
        self._run_rows(
            "MATCH (c:Chunk {id: x.chunk}), (e:Entity {canonical_key: x.key}) "
            "MERGE (c)-[m:MENTIONS]->(e) SET m.quote = x.quote, m.method = x.method",
            [
                {
                    "chunk": m.chunk_id,
                    "key": m.key,
                    "quote": m.quote,
                    "method": m.method,
                }
                for m in facts.mentions
            ],
        )
        relations: dict[str, list[Fact]] = defaultdict(list)
        for fact in facts.relations:
            relations[fact.rel_type].append(fact)
        for rel_type, facts_of_type in relations.items():
            self._merge_relations(rel_type, facts_of_type, stamp)

    def _merge_things(
        self,
        labels: tuple[str, ...],
        things: list[Thing],
        vectors: dict[str, list[float]],
        stamp: dict[str, Any],
    ) -> None:
        # A value of another document stays when this one does not have it.
        names = sorted({name for thing in things for name in thing.fields})
        # A description that only repeats the name does not replace a better one,
        # and the method and the embedding belong to the description.
        self._run_rows(
            "MERGE (e:Entity {canonical_key: x.key}) "
            "WITH x, e, x.bare AND coalesce(e.description, '') <> '' AS keep "
            "SET e.name = x.name, e.type = coalesce(e.type, x.type), "
            "e.description = CASE WHEN keep THEN e.description ELSE x.description END, "
            "e.method = CASE WHEN keep THEN e.method ELSE x.method END, "
            "e.aliases = coalesce(e.aliases, []) + "
            "[a IN x.aliases WHERE NOT a IN coalesce(e.aliases, [])], "
            "e.model = CASE WHEN keep THEN e.model "
            "WHEN x.method = 'model' THEN $model END, "
            "e.ontology_version = $version, "
            "e.review = coalesce(e.review, 'open'), "
            "e.created_at = coalesce(e.created_at, $now), e.updated_at = $now, "
            "e.embedding = CASE WHEN keep OR x.vec IS NULL THEN e.embedding "
            f"ELSE {self._vector_expr.replace('$vec', 'x.vec')} END"
            f"{_values('e', names)}",
            [
                {
                    "key": thing.key,
                    "name": thing.name,
                    "type": thing.type,
                    "description": thing.description,
                    "bare": _is_bare(thing),
                    "method": thing.method,
                    "aliases": thing.aliases,
                    "vec": vectors.get(thing.key),
                    "fields": thing.fields,
                    "value_sources": value_sources(
                        stamp["source"],
                        thing.fields
                        if _is_bare(thing)
                        else {"description": thing.description, **thing.fields},
                    ),
                }
                for thing in things
            ],
            **stamp,
        )
        if self._multi_label:
            # A thing keeps its first type, so it never gets the labels of two.
            label_part = "".join(f":{escape_identifier(label)}" for label in labels)
            self._run_rows(
                "MATCH (e:Entity {canonical_key: x.key}) WHERE e.type = x.type "
                f"SET e{label_part}",
                [{"key": thing.key, "type": thing.type} for thing in things],
            )

    def _merge_relations(
        self, rel_type: str, facts: list[Fact], stamp: dict[str, Any]
    ) -> None:
        names = sorted({name for fact in facts for name in fact.fields})
        self._run_rows(
            "MATCH (a:Entity {canonical_key: x.a}), (b:Entity {canonical_key: x.b}) "
            f"MERGE (a)-[r:{escape_identifier(rel_type)}]->(b) "
            "WITH x, r, [i IN range(0, size(x.sources) - 1) "
            "WHERE NOT x.sources[i] IN coalesce(r.sources, [])] AS new "
            "SET r.sources = coalesce(r.sources, []) + [i IN new | x.sources[i]], "
            "r.quotes = coalesce(r.quotes, []) + [i IN new | x.quotes[i]], "
            "r.documents = CASE WHEN $source IN coalesce(r.documents, []) "
            "THEN r.documents ELSE coalesce(r.documents, []) + [$source] END, "
            "r.rel_type = x.rel_type, r.method = x.method, "
            "r.model = CASE WHEN x.method = 'model' THEN $model END, "
            "r.confidence = x.confidence, r.ontology_version = $version, "
            "r.review = coalesce(r.review, 'open'), "
            "r.created_at = coalesce(r.created_at, $now), r.updated_at = $now"
            f"{_values('r', names)}",
            [
                {
                    "a": fact.source,
                    "b": fact.target,
                    "rel_type": rel_type,
                    "sources": fact.sources,
                    "quotes": fact.quotes,
                    "method": fact.method,
                    "confidence": fact.confidence,
                    "fields": fact.fields,
                    "value_sources": value_sources(stamp["source"], fact.fields),
                }
                for fact in facts
            ],
            **stamp,
        )

    def set_chunk_fields(self, ids: Sequence[str], fields: dict[str, Any]) -> None:
        """Set the same *fields* on several chunks, e.g. the customer."""
        if fields and ids:
            self._session.execute(
                "UNWIND $rows AS x MATCH (n:Chunk) WHERE n.id IN $ids "
                f"SET {_assignments('n', fields)}",
                {"ids": list(ids), "rows": [fields]},
            )

    def document_hash(self, source: str) -> str | None:
        """Return the stored hash of a document, or None if it is not known."""
        result = self._session.execute(
            "MATCH (d:ContentDocument {source: $source}) RETURN d.text_hash AS hash",
            {"source": source},
        )
        return str(result.rows[0][0]) if result.rows and result.rows[0][0] else None

    def remove_document(self, source: str) -> int:
        """Remove a document and everything that only this document supports.

        The chunks of the document are taken out of the source lists of the
        relations.  A relation without a source is deleted, and so is a thing
        that this document mentioned and that no chunk mentions any more.  Other
        things and relations lose the values that only this document states.
        What a person added by a correction stays.
        Relations that were written before runic kept source lists stay.

        Returns the number of removed chunks.
        """
        run = self._session.execute
        params: dict[str, Any] = {"source": source}
        rows = run("MATCH (c:Chunk {source: $source}) RETURN c.id AS id", params).rows
        ids = [str(row[0]) for row in rows]
        mentioned = run(
            "MATCH (c:Chunk {source: $source})-[:MENTIONS]->(e:Entity) "
            "RETURN DISTINCT e.canonical_key AS key",
            params,
        ).rows
        keys = [str(row[0]) for row in mentioned]
        for some in batched(keys, _BATCH, strict=False):
            touched = {"keys": list(some), "ids": ids, "source": source}
            run(
                "MATCH (a:Entity)-[r]->(:Entity) WHERE a.canonical_key IN $keys "
                "AND size([s IN coalesce(r.sources, []) WHERE s IN $ids]) > 0 "
                "SET r.quotes = [i IN range(0, size(r.sources) - 1) "
                "WHERE NOT r.sources[i] IN $ids | coalesce(coalesce(r.quotes, [])[i], '')], "
                "r.sources = [s IN r.sources WHERE NOT s IN $ids], "
                "r.documents = [d IN coalesce(r.documents, []) WHERE d <> $source]",
                touched,
            )
            run(
                "MATCH (a:Entity)-[r]->(:Entity) WHERE a.canonical_key IN $keys "
                "AND r.sources IS NOT NULL AND size(r.sources) = 0 "
                "AND size(coalesce(r.corrections, [])) = 0 DELETE r",
                {"keys": list(some)},
            )
        # A summary that used the document still holds its content.
        run(
            "MATCH (c:EntityCommunity) WHERE $source IN c.sources DETACH DELETE c",
            params,
        )
        run("MATCH (c:EntityCommunity) SET c.stale = true", {})
        for label in _DOCUMENT_LABELS:
            run(f"MATCH (n:{label} {{source: $source}}) DETACH DELETE n", params)
        for some in batched(keys, _BATCH, strict=False):
            run(
                "MATCH (e:Entity) WHERE e.canonical_key IN $keys "
                "OPTIONAL MATCH (c:Chunk)-[:MENTIONS]->(e) "
                "WITH e, count(c) AS chunks WHERE chunks = 0 "
                "AND size(coalesce(e.corrections, [])) = 0 DETACH DELETE e",
                {"keys": list(some)},
            )
            self.forget_values(source, some)
        return len(ids)

    # ── Helpers ─────────────────────────────────────────────────────────────

    def _merge_nodes(self, label: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        fields = {key for row in rows for key in row} - {"id"}
        self._run_rows(
            f"MERGE (n:{escape_identifier(label)} {{id: x.id}}) "
            f"SET {_assignments('n', sorted(fields))}",
            rows,
        )

    def _run_rows(
        self, cypher: str, rows: Iterable[dict[str, Any]], **params: Any
    ) -> None:
        for some in batched(rows, _BATCH, strict=False):
            self._session.execute(
                f"UNWIND $rows AS x {cypher}", {"rows": list(some), **params}
            )


def _assignments(variable: str, fields: Iterable[str]) -> str:
    """Return ``n.a = x.a, n.b = x.b`` with escaped names."""
    return ", ".join(
        f"{property_ref(variable, name)} = {property_ref('x', name)}" for name in fields
    )


def _values(variable: str, names: Iterable[str]) -> str:
    """Return the assignments for attributes and for the list of their sources.

    The attributes are in a map of their own, because an attribute can have the
    name of any other part of the row.
    """
    parts = [
        f"{property_ref(variable, name)} = coalesce("
        f"{property_ref('x.fields', name)}, {property_ref(variable, name)})"
        for name in names
    ]
    known = f"coalesce({variable}.value_sources, [])"
    parts.append(
        f"{variable}.value_sources = {known} + "
        f"[v IN x.value_sources WHERE NOT v IN {known}]"
    )
    return "".join(f", {part}" for part in parts)


def _is_bare(thing: Thing) -> bool:
    """Whether the description of *thing* says no more than its name."""
    names = map(plain_name, ("", thing.name, *thing.aliases))
    return plain_name(thing.description) in names
