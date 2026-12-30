"""Reads and writes of the documents and of the relations between them.

A document keeps its relations in the property ``document_relations``, and the edges
``RELATED_DOCUMENT`` are created from it.  So the documents can be ingested in any order,
and an edge comes back after its target was removed and ingested again.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any

from runic.cypher import property_ref
from runic.rag.chunks import RELATION_COLUMNS, STILL_READ, relation_hit
from runic.rag.domain import DocumentRelation, StoredDocument
from runic.rag.value_sources import value_without

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from runic.ogm import Session
    from runic.rag.domain import RelationHit, RetrievalContext

__all__ = ["DocumentReads", "DocumentWrites", "things_only_in"]

# What decides whether a document is valid, and how it is shown.
_FIELDS = ("version", "valid_from", "valid_to")


def _relations(stored: Iterable[str] | None) -> list[DocumentRelation]:
    return [DocumentRelation.model_validate_json(entry) for entry in stored or []]


def things_only_in(
    driver: Any, documents: Collection[str], keys: Iterable[str]
) -> set[str]:
    """Return which of the things *keys* only these *documents* mention.

    A thing without any document comes from a person, so it is not one of them.
    """
    left_out = set(documents)
    if not left_out:
        return set()
    rows = driver.execute(
        "MATCH (c:Chunk)-[:MENTIONS]->(e:Entity) WHERE e.canonical_key IN $keys "
        "RETURN DISTINCT e.canonical_key AS key, c.source AS source",
        {"keys": sorted(keys)},
    ).rows
    mentioned: dict[str, set[str]] = defaultdict(set)
    for key, source in rows:
        mentioned[str(key)].add(str(source))
    return {key for key, sources in mentioned.items() if sources <= left_out}


class DocumentReads:
    """Reads against one OGM driver, mixed into the graph store."""

    _driver: Any

    def documents(self, fields: Sequence[str] = _FIELDS) -> list[StoredDocument]:
        """Return every document with its relations and the metadata *fields*."""
        columns = "".join(
            f", {property_ref('d', name)} AS f{n}" for n, name in enumerate(fields)
        )
        result = self._driver.execute(
            "MATCH (d:ContentDocument) RETURN d.source AS source, d.title AS title, "
            f"d.document_relations AS relations{columns} ORDER BY source",
            {},
        )
        return [
            StoredDocument(
                source=str(row[0]),
                title=str(row[1] or ""),
                relations=_relations(row[2]),
                metadata={
                    name: value
                    for name, value in zip(fields, row[3:], strict=True)
                    if value not in (None, "")
                },
            )
            for row in result.rows
        ]

    def leave_out(
        self, context: RetrievalContext, without: Collection[str]
    ) -> RetrievalContext:
        """Return *context* without what only the documents in *without* state.

        A search for things does not know the documents, so this cleans its hits.
        """
        keys = {hit.canonical_key for hit in context.entities}
        ends = {k for r in context.relations for k in (r.source_key, r.target_key)}
        hidden = things_only_in(self._driver, without, keys | ends)
        descriptions = self._descriptions(keys - hidden, without)
        relations = self._relations_between(ends - hidden, without)
        return context.model_copy(
            update={
                "chunks": [c for c in context.chunks if c.source not in without],
                "entities": [
                    hit.model_copy(update={"description": descriptions[key]})
                    for hit in context.entities
                    if (key := hit.canonical_key) in descriptions
                ],
                "relations": [
                    relations[edge]
                    for hit in context.relations
                    if (edge := _edge(hit)) in relations
                ],
            }
        )

    def _descriptions(
        self, keys: Collection[str], without: Collection[str]
    ) -> dict[str, str]:
        rows = self._driver.execute(
            "MATCH (e:Entity) WHERE e.canonical_key IN $keys "
            "RETURN e.canonical_key AS key, e.description AS description, "
            "e.value_sources AS stated",
            {"keys": sorted(keys)},
        ).rows
        return {
            str(key): str(value_without(text, "description", stated, without) or "")
            for key, text, stated in rows
        }

    def _relations_between(
        self, keys: Collection[str], without: Collection[str]
    ) -> dict[tuple[str, str, str], RelationHit]:
        """Return the relations between *keys* that another document has."""
        rows = self._driver.execute(
            "MATCH (a:Entity)-[r]->(b:Entity) WHERE a.canonical_key IN $keys "
            f"AND b.canonical_key IN $keys AND {STILL_READ} RETURN {RELATION_COLUMNS}",
            {"keys": sorted(keys), "without": list(without)},
        ).rows
        return {_edge(hit): hit for hit in (relation_hit(r, without) for r in rows)}


def _edge(hit: RelationHit) -> tuple[str, str, str]:
    return hit.source_key, hit.rel_type, hit.target_key


class DocumentWrites:
    """Writes against one OGM session, mixed into the unit of work of the store."""

    _session: Session

    def document_relations(self, source: str) -> list[DocumentRelation]:
        """Return the stored relations of a document."""
        rows = self._session.execute(
            "MATCH (d:ContentDocument {source: $source}) "
            "RETURN d.document_relations AS relations",
            {"source": source},
        ).rows
        return _relations(rows[0][0]) if rows else []

    def relate_document(
        self, source: str, relations: Sequence[DocumentRelation]
    ) -> list[str]:
        """Store the *relations* of a document, and link it with the others.

        This also creates the edges of the documents that have named *source* before it
        was there.  Returns the targets of *relations* that are not in the graph yet.
        """
        run = self._session.execute
        run(
            "MATCH (d:ContentDocument {source: $source}) "
            "SET d.document_relations = $relations",
            {
                "source": source,
                "relations": [r.model_dump_json() for r in relations] or None,
            },
        )
        run(
            "MATCH (d:ContentDocument {source: $source})-[r:RELATED_DOCUMENT]->"
            "(:ContentDocument) DELETE r",
            {"source": source},
        )
        stated = run(
            "MATCH (d:ContentDocument) WHERE d.document_relations IS NOT NULL "
            "RETURN d.source AS source, d.document_relations AS relations",
            {},
        ).rows
        edges = [
            {"a": str(stated_by), "kind": relation.kind, "b": relation.target}
            for stated_by, stored in stated
            for relation in _relations(stored)
            if source in (stated_by, relation.target)
        ]
        if edges:
            run(
                "UNWIND $rows AS x MATCH (a:ContentDocument {source: x.a}), "
                "(b:ContentDocument {source: x.b}) "
                "MERGE (a)-[:RELATED_DOCUMENT {kind: x.kind}]->(b)",
                {"rows": edges},
            )
        targets = list(dict.fromkeys(relation.target for relation in relations))
        found = run(
            "MATCH (d:ContentDocument) WHERE d.source IN $targets "
            "RETURN d.source AS source",
            {"targets": targets},
        ).rows
        there = {str(row[0]) for row in found}
        return [target for target in targets if target not in there]
