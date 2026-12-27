"""Finds gaps in a graph: things without a text, or passages without their place.

Every thing and every relation has to lead to the passages that support it, and
every passage to its document and its neighbours.  A search can then always go
from the graph to the text and back.
"""

from __future__ import annotations

from typing import Any

__all__ = ["find_gaps"]

# A thing or a relation that a person added needs no passage.
_BY_PERSON = "size(coalesce({0}.corrections, [])) > 0"

_GAPS = {
    "things that lead to no passage": (
        "MATCH (e:Entity) OPTIONAL MATCH (e)<-[:MENTIONS]-(c:Chunk) "
        "WITH e, count(c) AS passages "
        f"WHERE passages = 0 AND NOT {_BY_PERSON.format('e')} RETURN count(e) AS n"
    ),
    "relations without a source": (
        "MATCH (:Entity)-[r]->(:Entity) WHERE size(coalesce(r.sources, [])) = 0 "
        f"AND NOT {_BY_PERSON.format('r')} RETURN count(r) AS n"
    ),
    "relations that lead to a missing passage": (
        "MATCH (:Entity)-[r]->(:Entity) UNWIND coalesce(r.sources, []) AS id "
        "WITH DISTINCT id OPTIONAL MATCH (c:Chunk {id: id}) "
        "WITH id, count(c) AS passages WHERE passages = 0 RETURN count(id) AS n"
    ),
    "passages without an embedding": (
        "MATCH (c:Chunk) WHERE c.embedding IS NULL RETURN count(c) AS n"
    ),
    "passages without a document": (
        "MATCH (c:Chunk) OPTIONAL MATCH (c)<-[h:HAS_CHUNK]-() "
        "WITH c, count(h) AS places WHERE places = 0 RETURN count(c) AS n"
    ),
    "passages without the one before": (
        "MATCH (c:Chunk) WHERE c.seq > 0 "
        "OPTIONAL MATCH (c)<-[:NEXT_CHUNK]-(b:Chunk) "
        "WITH c, count(b) AS before WHERE before = 0 RETURN count(c) AS n"
    ),
}


def find_gaps(driver: Any) -> dict[str, int]:
    """Return the number of each kind of gap, without the kinds that do not occur."""
    counts = {
        name: int(driver.execute(cypher, {}).rows[0][0])
        for name, cypher in _GAPS.items()
    }
    return {name: count for name, count in counts.items() if count}
