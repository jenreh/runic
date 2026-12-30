"""Reads and writes of single facts, for the corrections by hand.

:class:`CorrectionWrites` is mixed into the unit of work of the graph store.
Labels, relation types and field names come from the checked ontology file, and
everything from the file with corrections is passed as a parameter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from runic.cypher import escape_identifier
from runic.rag.value_sources import ValueWrites

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from runic.ogm import Session

__all__ = [
    "CorrectionWrites",
    "StoredCorrection",
    "StoredRelation",
    "StoredThing",
    "source_of",
]

_LISTS = ("sources", "documents", "corrections", "value_sources")


def source_of(correction: str) -> str:
    """Return the name of an entry in the list of who states a value."""
    return f"correction {correction}"


@dataclass(frozen=True)
class StoredThing:
    """A thing of the graph with all its fields, but without its embedding."""

    key: str
    name: str
    type: str
    fields: dict[str, Any]
    quote: str = ""

    def names(self) -> list[str]:
        """Return the name and the other names."""
        return [self.name, *(self.fields.get("aliases") or [])]


@dataclass(frozen=True)
class StoredRelation:
    """A relation of the graph with the names and types of its ends."""

    start: StoredThing
    type: str
    end: StoredThing
    fields: dict[str, Any]

    @property
    def id(self) -> tuple[str, str, str]:
        """The keys of the ends and the type, which identify the relation."""
        return self.start.key, self.type, self.end.key


@dataclass
class StoredCorrection:
    """What an applied entry did, so that it can be taken back."""

    id: str
    digest: str
    readings: list[str] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)
    documents: list[str] = field(default_factory=list)


class CorrectionWrites(ValueWrites):
    """Statements for single things and relations against one OGM session."""

    _session: Session
    _vector_expr: str
    _multi_label: bool

    def _rows(self, cypher: str, **params: Any) -> list[Sequence[Any]]:
        return self._session.execute(cypher, params).rows

    # ── Reads ───────────────────────────────────────────────────────────────

    def chunks_of(self, document: str) -> list[tuple[str, str, str, str]]:
        """Return id, text, source and time of reading for each chunk.

        *document* is the source, the title or the file name, also without its
        ending.
        """
        rows = self._rows(
            "MATCH (d:ContentDocument) RETURN d.source AS source, d.title AS title, "
            "d.created_at AS read"
        )
        read = {
            str(row[0]): str(row[2])
            for row in rows
            if document in (row[0], row[1], *_file_names(str(row[0])))
        }
        found = self._rows(
            "MATCH (c:Chunk) WHERE c.source IN $sources RETURN c.id AS id, "
            "coalesce(c.section_path, '') AS section, "
            "coalesce(c.own_text, c.text) AS text, "
            "c.source AS source ORDER BY source, c.seq",
            sources=list(read),
        )
        return [
            (str(r[0]), f"{r[1]} {r[2]}", str(r[3]), read[str(r[3])]) for r in found
        ]

    def thing(self, key: str) -> StoredThing | None:
        """Return the thing with this key."""
        rows = self._rows(
            "MATCH (e:Entity {canonical_key: $key}) RETURN properties(e) AS e", key=key
        )
        return _thing(rows[0][0]) if rows else None

    def things_in(self, chunks: list[str]) -> list[StoredThing]:
        """Return the things that these chunks mention."""
        rows = self._rows(
            "MATCH (c:Chunk)-[m:MENTIONS]->(e:Entity) WHERE c.id IN $ids "
            "RETURN properties(e) AS e, coalesce(m.quote, '') AS quote "
            "ORDER BY e.canonical_key",
            ids=chunks,
        )
        found = [_thing(row[0], str(row[1])) for row in rows]
        return list({thing.key: thing for thing in found}.values())

    def relations(
        self, *, keys: Iterable[str] = (), chunks: Iterable[str] = ()
    ) -> list[StoredRelation]:
        """Return the relations of these things and those read in these chunks."""
        rows = self._rows(
            "MATCH (a:Entity)-[r]->(b:Entity) WHERE a.canonical_key IN $keys "
            "OR b.canonical_key IN $keys "
            "OR size([s IN coalesce(r.sources, []) WHERE s IN $ids]) > 0 "
            "RETURN properties(a) AS a, type(r) AS rel, properties(b) AS b, "
            "properties(r) AS r ORDER BY a.canonical_key, rel, b.canonical_key",
            keys=list(keys),
            ids=list(chunks),
        )
        return [
            StoredRelation(_thing(r[0]), str(r[1]), _thing(r[2]), dict(r[3]))
            for r in rows
        ]

    def documents_of(self, key: str) -> list[str]:
        """Return the sources of all documents that mention a thing."""
        rows = self._rows(
            "MATCH (c:Chunk)-[:MENTIONS]->(e:Entity {canonical_key: $key}) "
            "RETURN DISTINCT c.source AS source ORDER BY source",
            key=key,
        )
        return [str(row[0]) for row in rows]

    # ── Writes ──────────────────────────────────────────────────────────────

    def put_thing(
        self,
        key: str,
        labels: Sequence[str],
        fields: dict[str, Any],
        *,
        vector: list[float] | None = None,
        no_longer: Sequence[str] = (),
    ) -> None:
        """Create or update one thing. A field with ``None`` is removed.

        *no_longer* names the labels of the type that the thing had before.
        """
        now = datetime.now(UTC).isoformat(timespec="seconds")
        label_part = "".join(f":{escape_identifier(name)}" for name in labels)
        old_part = "".join(f":{escape_identifier(name)}" for name in no_longer)
        self._rows(
            # Apache AGE takes a map here only from a variable, not from a parameter.
            "WITH $fields AS given "
            "MERGE (e:Entity {canonical_key: $key}) SET e += given, "
            "e.created_at = coalesce(e.created_at, $now), e.updated_at = $now, "
            "e.embedding = CASE WHEN $vec IS NULL THEN e.embedding "
            f"ELSE {self._vector_expr} END"
            + (f", e{label_part}" if labels and self._multi_label else "")
            + (f" REMOVE e{old_part}" if no_longer and self._multi_label else ""),
            key=key,
            fields=fields,
            now=now,
            vec=vector,
        )

    def link_chunks(self, chunks: list[str], key: str, quote: str) -> None:
        """Link chunks with a thing that a person found in them."""
        self._rows(
            "MATCH (c:Chunk), (e:Entity {canonical_key: $key}) WHERE c.id IN $ids "
            "MERGE (c)-[m:MENTIONS]->(e) SET m.quote = coalesce(m.quote, $quote), "
            "m.method = coalesce(m.method, 'person')",
            key=key,
            ids=chunks,
            quote=quote,
        )

    def move_mentions(self, old: str, new: str) -> None:
        """Let all chunks about one thing lead to another."""
        self._rows(
            "MATCH (c:Chunk)-[m:MENTIONS]->(:Entity {canonical_key: $old}), "
            "(e:Entity {canonical_key: $new}) MERGE (c)-[n:MENTIONS]->(e) "
            "SET n.quote = coalesce(n.quote, m.quote), "
            "n.method = coalesce(n.method, m.method)",
            old=old,
            new=new,
        )

    def put_relation(
        self, start: str, relation: str, end: str, fields: dict[str, Any]
    ) -> None:
        """Create a relation or add *fields* to it; lists are joined."""
        known = next(
            (
                r.fields
                for r in self.relations(keys=[start])
                if r.id == (start, relation, end)
            ),
            {},
        )
        self._rows(
            "WITH $fields AS given "
            "MATCH (a:Entity {canonical_key: $start}), (b:Entity {canonical_key: $end}) "
            f"MERGE (a)-[r:{escape_identifier(relation)}]->(b) SET r += given, "
            "r.created_at = coalesce(r.created_at, $now), r.updated_at = $now",
            start=start,
            end=end,
            fields=_joined(known, fields),
            now=datetime.now(UTC).isoformat(timespec="seconds"),
        )

    def delete_thing(self, key: str) -> None:
        """Delete a thing with all its relations."""
        self._rows("MATCH (e:Entity {canonical_key: $key}) DETACH DELETE e", key=key)

    def delete_relation(self, start: str, relation: str, end: str) -> None:
        """Delete one relation."""
        self._rows(
            "MATCH (:Entity {canonical_key: $start})"
            f"-[r:{escape_identifier(relation)}]->"
            "(:Entity {canonical_key: $end}) DELETE r",
            start=start,
            end=end,
        )

    def delete_relations_of(self, correction: str) -> list[str]:
        """Delete the relations that an entry wrote, and return their documents."""
        found = (
            "MATCH (:Entity)-[r]->(:Entity) WHERE $id IN coalesce(r.corrections, []) "
        )
        rows = self._rows(
            f"{found}RETURN coalesce(r.documents, []) AS documents", id=correction
        )
        self._rows(f"{found}DELETE r", id=correction)
        return [str(document) for row in rows for document in row[0]]

    def retract(self, correction: str) -> None:
        """Remove an entry as a source, and what only this entry supported.

        A chunk that only a person linked with a fact does not support it.
        """
        named = "$id IN coalesce({0}.corrections, [])"
        removed = (
            "SET {0}.corrections = [c IN {0}.corrections WHERE c <> $id] "
            "SET {0}.review = CASE WHEN size({0}.corrections) = 0 THEN 'open' "
            "ELSE {0}.review END "
        )
        rows = self._rows(
            f"MATCH (e:Entity) WHERE {named.format('e')} RETURN e.canonical_key AS key",
            id=correction,
        )
        self.forget_values(source_of(correction), [str(row[0]) for row in rows])
        self._rows(
            f"MATCH (:Entity)-[r]->(:Entity) WHERE {named.format('r')} "
            f"{removed.format('r')}"
            "WITH r WHERE size(r.corrections) = 0 "
            "AND (size(coalesce(r.sources, [])) = 0 OR r.method = 'person') DELETE r",
            id=correction,
        )
        self._rows(
            f"MATCH (e:Entity) WHERE {named.format('e')} "
            f"{removed.format('e')}"
            "WITH e OPTIONAL MATCH (c:Chunk)-[m:MENTIONS]->(e) "
            "WHERE coalesce(m.method, '') <> 'person' "
            "WITH e, count(c) AS chunks WHERE size(e.corrections) = 0 "
            "AND chunks = 0 DETACH DELETE e",
            id=correction,
        )

    def read_again(self, sources: list[str]) -> None:
        """Let the next ingestion replace these documents even if nothing changed."""
        self._rows(
            "MATCH (d:ContentDocument) WHERE d.source IN $sources SET d.text_hash = ''",
            sources=sources,
        )

    # ── What was applied ────────────────────────────────────────────────────

    def applied_corrections(self) -> dict[str, StoredCorrection]:
        """Return what each applied entry did, by its id."""
        rows = self._rows("MATCH (k:Correction) RETURN properties(k) AS k")
        return {str(row[0]["id"]): StoredCorrection(**row[0]) for row in rows}

    def remember(self, applied: StoredCorrection) -> None:
        """Store what an entry did."""
        self._rows(
            "MERGE (k:Correction {id: $id}) SET k.digest = $digest, "
            "k.readings = $readings, k.keys = $keys, k.documents = $documents",
            id=applied.id,
            digest=applied.digest,
            readings=applied.readings,
            keys=applied.keys,
            documents=applied.documents,
        )

    def forget(self, correction: str) -> None:
        """Remove what is stored about an entry."""
        self._rows("MATCH (k:Correction {id: $id}) DELETE k", id=correction)


def _file_names(source: str) -> tuple[str, str]:
    """Return the file name of *source* with and without its ending."""
    name = source.replace("\\", "/").rsplit("/", 1)[-1]
    return name, name.rsplit(".", 1)[0]


def _thing(fields: Any, quote: str = "") -> StoredThing:
    known = {name: value for name, value in dict(fields).items() if name != "embedding"}
    return StoredThing(
        key=str(known["canonical_key"]),
        name=str(known.get("name") or ""),
        type=str(known.get("type") or ""),
        fields=known,
        quote=quote,
    )


def _joined(known: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Return *new* with the lists of both, each entry once.

    ``quotes`` has one entry for each chunk in ``sources``.
    """
    joined = dict(new)
    for name in _LISTS:
        both = [*(known.get(name) or []), *(new.get(name) or [])]
        joined[name] = list(dict.fromkeys(both))
    quotes: dict[str, str] = {}
    for fields in (known, new):
        sources = fields.get("sources") or []
        texts = [*(fields.get("quotes") or []), *[""] * len(sources)]
        for source, text in zip(sources, texts, strict=False):
            quotes.setdefault(source, text or "")
    joined["quotes"] = [quotes[source] for source in joined["sources"]]
    return joined
