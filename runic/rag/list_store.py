"""Reads of whole groups of things, for lists and counts.

:class:`ListReads` is the part of the graph store that returns every thing of some
types.  A search returns the best hits, so it can never say that a list is
complete.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from runic.cypher import property_ref
from runic.rag.chunks import STILL_READ, chunk_filter
from runic.rag.document_store import things_only_in
from runic.rag.text import content_words, plain_name
from runic.rag.value_sources import value_without

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

__all__ = ["ListReads", "ListedThing", "ThingPlace"]

# A shorter name needs a digit, or many ordinary words would count as names.
_MIN_NAME_LENGTH = 5
_MAX_NAMED = 12


@dataclass(frozen=True)
class ThingPlace:
    """A chunk that names a thing."""

    chunk: str
    source: str
    seq: int
    quote: str


@dataclass(frozen=True)
class ListedThing:
    """A thing with its values and all places that name it, in reading order."""

    key: str
    name: str
    type: str
    values: dict[str, Any]
    places: list[ThingPlace] = field(default_factory=list)


class ListReads:
    """Reads against one OGM driver.

    *without* holds the sources of the documents that a question leaves out.  A thing,
    a relation or a value that only these documents state is left out too.
    """

    _driver: Any

    def things_of_types(
        self,
        types: Sequence[str],
        *,
        fields: Sequence[str] = (),
        only: Mapping[str, Any] | None = None,
        without: Collection[str] = (),
    ) -> list[ListedThing]:
        """Return every thing with one of *types*.

        *fields* names the attributes to read.  With *only*, places in other
        chunks are left out, and so is a thing without any place.
        """
        found = self._things("e.type IN $values", list(types), fields, without)
        where, params = chunk_filter("c", only)
        places = self._driver.execute(
            f"MATCH (c:Chunk){where} MATCH (c)-[m:MENTIONS]->(e:Entity) "
            "WHERE e.type IN $types "
            "RETURN e.canonical_key AS key, c.id AS id, c.source AS source, "
            "c.seq AS seq, coalesce(m.quote, '') AS quote ORDER BY source, seq, key",
            params | {"types": list(types)},
        )
        # A thing without any place comes from a person.
        read = {str(row[0]) for row in places.rows}
        for key, chunk, source, seq, quote in places.rows:
            if key in found and source not in without:
                place = ThingPlace(str(chunk), str(source), int(seq or 0), str(quote))
                found[key].places.append(place)
        return [
            thing
            for thing in found.values()
            if thing.places or not (only or thing.key in read)
        ]

    def things_named_in(
        self,
        question: str,
        *,
        fields: Sequence[str] = (),
        without: Collection[str] = (),
    ) -> list[ListedThing]:
        """Return the things whose name or other name stands in *question*."""
        words = content_words(question)
        if not words:
            return []
        rows = self._driver.execute(
            "UNWIND $words AS word MATCH (e:Entity) "
            "WHERE toLower(e.name) CONTAINS word OR size("
            "[a IN coalesce(e.aliases, []) WHERE toLower(a) CONTAINS word]) > 0 "
            "RETURN DISTINCT e.canonical_key AS key, e.name AS name, "
            "coalesce(e.aliases, []) AS aliases",
            {"words": words},
        ).rows
        asked = f" {plain_name(question)} "
        lengths: dict[str, int] = {}
        for key, name, aliases in rows:
            plain = [plain_name(str(n)) for n in (name, *aliases)]
            fits = [len(n) for n in plain if _is_name(n) and f" {n} " in asked]
            if fits:
                lengths[str(key)] = max(fits)
        hidden = things_only_in(self._driver, without, lengths)
        best = sorted(lengths.keys() - hidden, key=lambda key: (-lengths[key], key))
        best = best[:_MAX_NAMED]
        found = self._things("e.canonical_key IN $values", best, fields, without)
        return [found[key] for key in best if key in found]

    def links_to(
        self, keys: Sequence[str], *, without: Collection[str] = ()
    ) -> list[tuple[str, str, str]]:
        """Return (thing, relation, linked thing) for relations in both directions."""
        if not keys:
            return []
        result = self._driver.execute(
            "MATCH (a:Entity)-[r]-(b:Entity) WHERE b.canonical_key IN $keys "
            f"AND {STILL_READ} "
            "RETURN DISTINCT a.canonical_key AS key, type(r) AS rel, "
            "b.canonical_key AS other ORDER BY key, rel, other",
            {"keys": list(keys), "without": list(without)},
        )
        return [(str(row[0]), str(row[1]), str(row[2])) for row in result.rows]

    def values_of_types(
        self, types: Sequence[str], *, without: Collection[str] = ()
    ) -> list[tuple[str, str, str]]:
        """Return (thing, name, value) for the linked things that have a value."""
        result = self._driver.execute(
            "MATCH (a:Entity)-[r]->(b:Entity) "
            f"WHERE a.type IN $types AND b.value IS NOT NULL AND {STILL_READ} "
            "RETURN DISTINCT a.canonical_key AS key, b.name AS name, b.value AS value, "
            "b.value_sources AS stated ORDER BY key, name, value",
            {"types": list(types), "without": list(without)},
        )
        values = (
            (str(key), str(name), value_without(value, "value", stated, without))
            for key, name, value, stated in result.rows
        )
        return [(key, name, str(value)) for key, name, value in values if value]

    def documents_with(self, only: Mapping[str, Any]) -> list[str]:
        """Return the source of every document that has a chunk with these values."""
        where, params = chunk_filter("c", only)
        result = self._driver.execute(
            f"MATCH (c:Chunk){where} RETURN DISTINCT c.source AS source ORDER BY source",
            params,
        )
        return [str(row[0]) for row in result.rows]

    def describes_one_thing_each(self) -> bool:
        """Whether every document is about one certain thing, e.g. one product."""
        result = self._driver.execute(
            "MATCH (d:ContentDocument) RETURN count(d) AS documents, "
            "sum(CASE WHEN d.many_things THEN 1 ELSE 0 END) AS other",
            {},
        )
        documents, other = result.rows[0]
        return bool(documents) and not other

    def document_texts(
        self,
        only: Mapping[str, Any] | None = None,
        *,
        without: Collection[str] = (),
    ) -> dict[str, str]:
        """Return the text of every document by its source.

        With *only*, chunks without these values are left out.
        """
        where, params = chunk_filter("c", only, without)
        result = self._driver.execute(
            f"MATCH (c:Chunk){where} RETURN c.source AS source, "
            "coalesce(c.own_text, c.text) AS text "
            "ORDER BY source, c.seq",
            params,
        )
        texts: dict[str, list[str]] = {}
        for source, text in result.rows:
            texts.setdefault(str(source), []).append(str(text or ""))
        return {source: "\n".join(parts) for source, parts in texts.items()}

    def _things(
        self,
        test: str,
        values: list[str],
        fields: Sequence[str],
        without: Collection[str],
    ) -> dict[str, ListedThing]:
        columns = "".join(
            f", {property_ref('e', name)} AS f{n}" for n, name in enumerate(fields)
        )
        result = self._driver.execute(
            f"MATCH (e:Entity) WHERE {test} RETURN e.canonical_key AS key, "
            f"e.name AS name, e.type AS type, e.value_sources AS stated{columns} "
            "ORDER BY key",
            {"values": values},
        )
        return {
            str(row[0]): ListedThing(
                key=str(row[0]),
                name=str(row[1] or ""),
                type=str(row[2] or ""),
                values={
                    name: value
                    for name, stored in zip(fields, row[4:], strict=True)
                    if (value := value_without(stored, name, row[3], without))
                    not in (None, "")
                },
            )
            for row in result.rows
        }


def _is_name(plain: str) -> bool:
    """Whether *plain* is no ordinary short word, e.g. ``gb 7`` but not ``fan``."""
    mixed = any(c.isdigit() for c in plain) and any(c.isalpha() for c in plain)
    return mixed or len(plain) >= _MIN_NAME_LENGTH
