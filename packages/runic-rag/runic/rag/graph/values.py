"""Which document or which correction states which value of a thing.

Several documents can name the same thing, and each can state values of it.  A
thing and a relation therefore keep the list ``value_sources`` with one entry for
each value, which is ``[source, attribute, value]`` as JSON.  Their description is such
a value too.  When a document is removed, its values go too, and the value of another
document comes back.  A question that leaves a document out reads the values in the same
way.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from runic.cypher import escape_identifier
from runic.rag.core.values import entry_start, value_without

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from runic.ogm import Session

__all__ = ["ValueWrites"]

_FIELD = "value_sources"


def _without(stored: Mapping[str, Any], source: str) -> dict[str, Any]:
    """Return what changes in the fields *stored* when *source* is gone."""
    entries = stored.get(_FIELD) or []
    names = [(entry, *json.loads(entry)[:2]) for entry in entries]
    changed: dict[str, Any] = {
        name: value_without(stored.get(name), name, entries, {source})
        for _, stated_by, name in names
        if stated_by == source
    }
    changed[_FIELD] = [entry for entry, stated_by, _ in names if stated_by != source]
    return changed


class ValueWrites:
    """Removes values from the graph, mixed into the unit of work of the store."""

    _session: Session

    def forget_values(self, source: str, keys: Sequence[str]) -> None:
        """Take what only *source* states from these things and their relations."""
        if not keys:
            return
        stated = "size([v IN coalesce({0}.value_sources, []) WHERE v STARTS WITH $start]) > 0"
        params = {"keys": list(keys), "start": entry_start(source)}
        things = self._session.execute(
            "MATCH (e:Entity) WHERE e.canonical_key IN $keys "
            f"AND {stated.format('e')} "
            "RETURN e.canonical_key AS key, properties(e) AS fields",
            params,
        ).rows
        self._set_fields(
            "MATCH (n:Entity {canonical_key: x.key})",
            [
                {"key": key, "fields": _without(dict(old), source)}
                for key, old in things
            ],
        )
        relations = self._session.execute(
            "MATCH (a:Entity)-[r]->(b:Entity) WHERE a.canonical_key IN $keys "
            f"AND {stated.format('r')} "
            "RETURN a.canonical_key AS a, type(r) AS edge, "
            "coalesce(r.rel_type, type(r)) AS rel, b.canonical_key AS b, "
            "properties(r) AS fields",
            params,
        ).rows
        by_edge: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for a, edge, rel, b, old in relations:
            row = {"a": a, "rel": rel, "b": b, "fields": _without(dict(old), source)}
            by_edge[str(edge)].append(row)
        for edge, rows in by_edge.items():
            # Without an ontology file, two things can have several edges of one type.
            self._set_fields(
                "MATCH (:Entity {canonical_key: x.a})"
                f"-[n:{escape_identifier(edge)}]->(:Entity {{canonical_key: x.b}}) "
                "WHERE coalesce(n.rel_type, type(n)) = x.rel",
                rows,
            )

    def _set_fields(self, match: str, rows: list[dict[str, Any]]) -> None:
        if rows:
            self._session.execute(
                # Apache AGE takes a map here only from a variable.
                f"UNWIND $rows AS x {match} WITH n, x.fields AS given SET n += given",
                {"rows": rows},
            )
