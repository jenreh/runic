"""Which document or which correction states which value of a thing.

Several documents can name the same thing, and each can state values of it.  A
thing and a relation therefore keep the list ``value_sources`` with one entry for
each value, which is ``[source, attribute, value]`` as JSON.  When a document is
removed, its values go too, and the value of another document comes back.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from runic.cypher import escape_identifier

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from runic.ogm import Session

__all__ = ["ValueWrites", "value_sources"]

_FIELD = "value_sources"


def value_sources(source: str, values: Mapping[str, Any]) -> list[str]:
    """Return the entries for *values*, which *source* states."""
    return [
        json.dumps([source, name, value], ensure_ascii=False)
        for name, value in values.items()
        if value is not None
    ]


def _without(stored: Mapping[str, Any], source: str) -> dict[str, Any]:
    """Return what changes in the fields *stored* when *source* is gone.

    A value that somebody else set later stays.
    """
    entries = [(entry, *json.loads(entry)) for entry in stored.get(_FIELD) or []]
    kept = [entry for entry in entries if entry[1] != source]
    changed: dict[str, Any] = {_FIELD: [entry[0] for entry in kept]}
    for _, stated_by, name, value in entries:
        others = [entry[3] for entry in kept if entry[2] == name]
        if stated_by == source and stored.get(name) == value and value not in others:
            changed[name] = others[-1] if others else None
    return changed


class ValueWrites:
    """Removes values from the graph, mixed into the unit of work of the store."""

    _session: Session

    def forget_values(self, source: str, keys: Sequence[str]) -> None:
        """Take what only *source* states from these things and their relations."""
        if not keys:
            return
        stated = "size([v IN coalesce({0}.value_sources, []) WHERE v STARTS WITH $start]) > 0"
        # The beginning of each entry of this source, see value_sources().
        start = json.dumps([source], ensure_ascii=False)[:-1] + ","
        params = {"keys": list(keys), "start": start}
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
            "RETURN a.canonical_key AS a, type(r) AS rel, b.canonical_key AS b, "
            "properties(r) AS fields",
            params,
        ).rows
        by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for a, rel_type, b, old in relations:
            row = {"a": a, "b": b, "fields": _without(dict(old), source)}
            by_type[str(rel_type)].append(row)
        for rel_type, rows in by_type.items():
            self._set_fields(
                "MATCH (:Entity {canonical_key: x.a})"
                f"-[n:{escape_identifier(rel_type)}]->(:Entity {{canonical_key: x.b}})",
                rows,
            )

    def _set_fields(self, match: str, rows: list[dict[str, Any]]) -> None:
        if rows:
            self._session.execute(
                # Apache AGE takes a map here only from a variable.
                f"UNWIND $rows AS x {match} WITH n, x.fields AS given SET n += given",
                {"rows": rows},
            )
