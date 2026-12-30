"""Finds gaps in a graph: things without a text, or chunks without their place.

Every thing and every relation has to lead to the chunks that support it, and
every chunk to its document and its neighbours.  Every paragraph, table and figure
has to stand in a section or a document, and its text in a chunk.  A search can then
always go from the graph to the text and back.
"""

from __future__ import annotations

from typing import Any

__all__ = ["find_gaps"]

# A thing or a relation that a person added needs no chunk.
_BY_PERSON = "size(coalesce({0}.corrections, [])) > 0"

_GAPS = {
    "things that lead to no chunk": (
        "MATCH (e:Entity) OPTIONAL MATCH (e)<-[:MENTIONS]-(c:Chunk) "
        "WITH e, count(c) AS chunks "
        f"WHERE chunks = 0 AND NOT {_BY_PERSON.format('e')} RETURN count(e) AS n"
    ),
    "relations without a source": (
        "MATCH (:Entity)-[r]->(:Entity) WHERE size(coalesce(r.sources, [])) = 0 "
        f"AND NOT {_BY_PERSON.format('r')} RETURN count(r) AS n"
    ),
    # Apache AGE does not find the variable in {id: id}, so it has another name.
    "relations that lead to a missing chunk": (
        "MATCH (:Entity)-[r]->(:Entity) UNWIND coalesce(r.sources, []) AS source "
        "WITH DISTINCT source OPTIONAL MATCH (c:Chunk {id: source}) "
        "WITH source, count(c) AS chunks WHERE chunks = 0 RETURN count(source) AS n"
    ),
    "chunks without an embedding": (
        "MATCH (c:Chunk) WHERE c.embedding IS NULL RETURN count(c) AS n"
    ),
    "chunks whose extraction failed": (
        "MATCH (c:Chunk) WHERE c.extraction_status = 'failed' RETURN count(c) AS n"
    ),
    "chunks without a document": (
        "MATCH (c:Chunk) OPTIONAL MATCH (c)<-[h:HAS_CHUNK]-() "
        "WITH c, count(h) AS places WHERE places = 0 RETURN count(c) AS n"
    ),
    "chunks without the one before": (
        "MATCH (c:Chunk) WHERE c.seq > 0 "
        "OPTIONAL MATCH (c)<-[:NEXT_CHUNK]-(b:Chunk) "
        "WITH c, count(b) AS before WHERE before = 0 RETURN count(c) AS n"
    ),
    "elements without a section or a document": (
        "MATCH (e:ContentElement) OPTIONAL MATCH (e)<-[h:HAS_ELEMENT]-() "
        "WITH e, count(h) AS places WHERE places = 0 RETURN count(e) AS n"
    ),
    # A figure without a caption has nothing that a search could find.
    "elements without a chunk": (
        "MATCH (e:ContentElement) "
        "WHERE NOT (e.kind = 'figure' AND e.text = '' AND e.caption = '') "
        "OPTIONAL MATCH (e)-[:HAS_CHUNK]->(c:Chunk) "
        "WITH e, count(c) AS chunks WHERE chunks = 0 RETURN count(e) AS n"
    ),
}


def find_gaps(driver: Any) -> dict[str, int]:
    """Return the number of each kind of gap, without the kinds that do not occur."""
    counts = {
        name: int(driver.execute(cypher, {}).rows[0][0])
        for name, cypher in _GAPS.items()
    }
    return {name: count for name, count in counts.items() if count}
