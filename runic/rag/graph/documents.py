"""Reads and writes of the documents and of the relations between them.

A document keeps its relations in the property ``document_relations``, and the edges
``RELATED_DOCUMENT`` are created from it (see :mod:`runic.rag.versions.service`).  So
the documents can be ingested in any order, and an edge comes back after its target was
removed and ingested again.
"""

from __future__ import annotations

import re
from collections import defaultdict
from itertools import zip_longest
from typing import TYPE_CHECKING, Any

from runic.cypher import escape_identifier, property_ref
from runic.rag.core.domain import (
    DocumentName,
    DocumentRelation,
    DocumentStatement,
    StoredDocument,
)
from runic.rag.core.values import value_without
from runic.rag.graph.chunks import RELATION_COLUMNS, STILL_READ, relation_hit

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

    from runic.ogm import Session
    from runic.rag.core.domain import RelationHit, RetrievalContext

__all__ = ["DocumentReads", "DocumentWrites", "things_only_in"]

# What decides whether a document is valid, and how it is shown.
_FIELDS = ("version", "valid_from", "valid_to")
# How many parts of a title the graph looks for.
_TITLE_PARTS = 4


def _relations(stored: Iterable[str] | None) -> list[DocumentRelation]:
    return [DocumentRelation.model_validate_json(entry) for entry in stored or []]


def _read_documents(
    execute: Callable[[str, dict[str, Any]], Any], fields: Sequence[str]
) -> list[StoredDocument]:
    columns = "".join(
        f", {property_ref('d', name)} AS f{n}" for n, name in enumerate(fields)
    )
    result = execute(
        "MATCH (d:ContentDocument) RETURN d.source AS source, d.title AS title, "
        f"d.document_relations AS relations{columns} ORDER BY source",
        {},
    )
    return [_stored_document(row, fields) for row in result.rows]


def _stored_document(row: Sequence[Any], fields: Sequence[str]) -> StoredDocument:
    source, title, stored, *values = row
    by_review: dict[str, list[DocumentRelation]] = defaultdict(list)
    for relation in _relations(stored):
        by_review[relation.review].append(relation)
    return StoredDocument(
        source=str(source),
        title=str(title or ""),
        relations=by_review["confirmed"],
        suggestions=by_review["open"],
        rejected=by_review["rejected"],
        metadata={
            name: value
            for name, value in zip(fields, values, strict=True)
            if value not in (None, "")
        },
    )


def _read_names(
    execute: Callable[[str, dict[str, Any]], Any],
) -> dict[str, list[DocumentName]]:
    rows = execute(
        "MATCH (d:ContentDocument) WHERE d.document_names IS NOT NULL "
        "RETURN d.source AS source, d.document_names AS names",
        {},
    ).rows
    return {
        str(source): [DocumentName.model_validate_json(entry) for entry in names]
        for source, names in rows
    }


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
        return _read_documents(self._driver.execute, fields)

    def document_names(self) -> dict[str, list[DocumentName]]:
        """Return how the text of each document names other ones."""
        return _read_names(self._driver.execute)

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

    def documents(self, fields: Sequence[str] = _FIELDS) -> list[StoredDocument]:
        """Return every document as this unit of work sees it."""
        return _read_documents(self._session.execute, fields)

    def document_names(self) -> dict[str, list[DocumentName]]:
        """Return how the text of each document names other ones."""
        return _read_names(self._session.execute)

    def set_document_names(self, source: str, names: Sequence[DocumentName]) -> None:
        """Store the *names* in the text of a document in place of the old ones."""
        self._session.execute(
            "MATCH (d:ContentDocument {source: $source}) SET d.document_names = $names",
            {"source": source, "names": [n.model_dump_json() for n in names] or None},
        )

    def chunks_like(self, title: str) -> dict[str, dict[str, str]]:
        """Return the text of each chunk that can hold *title*, by source and id.

        The text can have other signs between the words, so the caller has to check it.
        """
        # Not every backend knows the small letter of "Ü", so it is left out.
        parts = sorted(set(re.findall(r"[a-z0-9]+", title.lower())), key=len)
        params = {f"part_{n}": part for n, part in enumerate(parts[-_TITLE_PARTS:])}
        tests = [
            f"toLower(coalesce(c.own_text, c.text)) CONTAINS ${name}" for name in params
        ]
        where = f" WHERE {' AND '.join(tests)}" if tests else ""
        rows = self._session.execute(
            f"MATCH (c:Chunk){where} "
            "RETURN c.source AS source, c.id AS id, "
            "coalesce(c.own_text, c.text) AS text",
            params,
        ).rows
        found: dict[str, dict[str, str]] = defaultdict(dict)
        for source, chunk, text in rows:
            found[str(source)][str(chunk)] = str(text or "")
        return found

    def document_relations(self, source: str) -> list[DocumentRelation]:
        """Return the stored relations of a document, also the rejected ones."""
        rows = self._session.execute(
            "MATCH (d:ContentDocument {source: $source}) "
            "RETURN d.document_relations AS relations",
            {"source": source},
        ).rows
        return _relations(rows[0][0]) if rows else []

    def set_document_relations(
        self, source: str, relations: Sequence[DocumentRelation]
    ) -> None:
        """Store the *relations* of a document in place of the old ones."""
        stored = [r.model_dump_json(exclude_defaults=True) for r in relations]
        self._session.execute(
            "MATCH (d:ContentDocument {source: $source}) "
            "SET d.document_relations = $relations",
            {"source": source, "relations": stored or None},
        )

    def document_statements(self, kinds: Mapping[str, str]) -> list[DocumentStatement]:
        """Return what the relations between things say about documents.

        *kinds* has the kind of relation between documents for each type of relation.
        There is one statement for each document that says it.
        """
        run = self._session.execute
        rows = [
            (kind, *row)
            for rel_type, kind in kinds.items()
            for row in run(
                f"MATCH (a:Entity)-[r:{escape_identifier(rel_type)}]->(b:Entity) "
                "RETURN a.name AS a_name, a.aliases AS a_aliases, b.name AS b_name, "
                "b.aliases AS b_aliases, r.sources AS chunks, r.quotes AS quotes",
                {},
            ).rows
        ]
        ids = sorted({chunk for row in rows for chunk in row[5] or []})
        documents = {
            str(chunk): str(source)
            for chunk, source in run(
                "MATCH (c:Chunk) WHERE c.id IN $ids "
                "RETURN c.id AS id, c.source AS source",
                {"ids": ids},
            ).rows
        }
        found = []
        for kind, a_name, a_aliases, b_name, b_aliases, chunks, quotes in rows:
            places: dict[str, dict[str, str]] = defaultdict(dict)
            for chunk, quote in zip_longest(chunks or [], quotes or []):
                if chunk in documents:
                    places[documents[chunk]][chunk] = quote or ""
            found += [
                DocumentStatement(
                    kind=kind,
                    source_names=[a_name, *(a_aliases or [])],
                    target_names=[b_name, *(b_aliases or [])],
                    said_by=source,
                    quotes=list(said.values()),
                    chunks=list(said),
                )
                for source, said in places.items()
            ]
        return found

    def link_documents(self, links: Mapping[str, Sequence[DocumentRelation]]) -> None:
        """Make the relations of each source in *links* the only edges of documents.

        Only the edges that differ are written.
        """
        run = self._session.execute
        wanted = {
            (source, relation.kind, relation.target): _fields(relation)
            for source, relations in links.items()
            for relation in relations
        }
        stored = {
            (str(row[0]), str(row[1]), str(row[2])): {
                "method": row[3],
                "review": row[4],
                "quotes": list(row[5] or []),
                "sources": list(row[6] or []),
            }
            for row in run(
                "MATCH (a:ContentDocument)-[r:RELATED_DOCUMENT]->(b:ContentDocument) "
                "RETURN a.source AS source, r.kind AS kind, b.source AS target, "
                "r.method AS method, r.review AS review, r.quotes AS quotes, "
                "r.sources AS sources",
                {},
            ).rows
        }
        gone = [_ends(edge) for edge in stored if edge not in wanted]
        if gone:
            run(
                "UNWIND $rows AS x MATCH (:ContentDocument {source: x.a})"
                "-[r:RELATED_DOCUMENT]->(:ContentDocument {source: x.b}) "
                "WHERE r.kind = x.kind DELETE r",
                {"rows": gone},
            )
        changed = [
            {**_ends(edge), **fields}
            for edge, fields in wanted.items()
            if stored.get(edge) != fields
        ]
        if changed:
            run(
                "UNWIND $rows AS x MATCH (a:ContentDocument {source: x.a}), "
                "(b:ContentDocument {source: x.b}) "
                "MERGE (a)-[r:RELATED_DOCUMENT {kind: x.kind}]->(b) "
                "SET r.method = x.method, r.review = x.review, "
                "r.quotes = x.quotes, r.sources = x.sources",
                {"rows": changed},
            )


def _fields(relation: DocumentRelation) -> dict[str, Any]:
    return relation.model_dump(exclude={"kind", "target"})


def _ends(edge: tuple[str, str, str]) -> dict[str, Any]:
    return dict(zip(("a", "kind", "b"), edge, strict=True))
