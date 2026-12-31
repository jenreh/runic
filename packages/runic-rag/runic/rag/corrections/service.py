"""Applies the corrections by hand to the graph.

The graph is always built in two steps.  First come the facts from the documents,
and then the corrections in the order in which they were made.  The project calls
:meth:`CorrectionService.apply` after each ingestion, because a new reading writes
a removed fact again.  Applying a file twice changes nothing.

A new reading may find a fact in another form, so an entry looks for it in this
order:

1. A fact with the same key.
2. A fact at the quoted place with the same names, but another type or owner.  The
   type and the owner of the entry are used then.
3. A fact at the quoted place with similar names.  Similar names can mean
   different things, so this becomes a question for a person.
4. Nothing.  A fact that was added, changed or confirmed is written from the entry.
"""

from __future__ import annotations

import logging
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from runic.rag.core.domain import LeftOut
from runic.rag.core.exceptions import ConfigError
from runic.rag.core.stored import StoredCorrection, source_of
from runic.rag.core.text import plain_name
from runic.rag.core.values import value_sources
from runic.rag.corrections.ports import CorrectionWriter
from runic.rag.corrections.schema import RelationRef, ThingRef, active_corrections
from runic.rag.extraction.facts import FactBuilder, convert, flat

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from runic.rag.core.ports import GraphStore
    from runic.rag.core.stored import StoredRelation, StoredThing
    from runic.rag.corrections.schema import Correction, Place
    from runic.rag.ontology.file import Attribute, OntologyFile

log = logging.getLogger(__name__)

__all__ = ["CorrectionReport", "CorrectionService", "OpenQuestion"]

_SIMILAR = 0.75

_UNKNOWN = "type or relation that the ontology does not have"
_FORBIDDEN = "relation that the ontology does not allow"
_ITSELF = "relation between two joined things"
_NO_DOCUMENT = "the document is not in the graph"
_NO_VALUE = "value that does not fit its attribute"
_GONE = "the quote is not in the document any more"
_ALIKE = "a similar fact stands at this place"
_SAME_NAME = "another thing with this name stands at this place"
_THIRD = "the document has another value now"

type _Embed = Callable[[list[str]], dict[str, list[float]]]


class OpenQuestion(BaseModel):
    """Something that only a person can decide. The answer is a new entry."""

    model_config = ConfigDict(frozen=True)

    correction: str
    reason: str
    item: str


class CorrectionReport(BaseModel):
    """What the corrections did.

    ``read_again`` names the documents that have to be ingested again, because an
    entry that changed them was taken back.  Apply the corrections again after it.
    """

    model_config = ConfigDict(frozen=True)

    applied: int = 0
    questions: list[OpenQuestion] = Field(default_factory=list)
    left_out: list[LeftOut] = Field(default_factory=list)
    read_again: list[str] = Field(default_factory=list)


class CorrectionService:
    """Writes the entries of a file into the graph of one ontology.

    Parameters
    ----------
    store:
        The graph store.
    spec:
        The ontology file, which names types and relations by their id.
    embed:
        Returns the vector of each text, for things that a person added.
    """

    def __init__(self, store: GraphStore, spec: OntologyFile, embed: _Embed) -> None:
        self._store = store
        self._spec = spec
        self._embed = embed

    def apply(self, entries: list[Correction]) -> CorrectionReport:
        """Take back what is no longer in *entries*, then apply them in order."""
        active = active_corrections(entries)
        with self._store.writer() as writer:
            if not isinstance(writer, CorrectionWriter):
                raise ConfigError("This store cannot apply corrections.")
            run = _Run(writer, self._spec, self._embed, active)
            read_again = run.take_back({entry.id: entry.digest() for entry in active})
            applied = sum(run.apply(entry) for entry in active)
        log.info(
            "Applied %d of %d corrections, %d questions, %d documents to read again",
            applied,
            len(active),
            len(run.questions),
            len(read_again),
        )
        return CorrectionReport(
            applied=applied,
            questions=run.questions,
            left_out=run.left_out,
            read_again=read_again,
        )


class _SkipError(Exception):
    """The entry cannot be applied; the reason is already in the report."""


class _Spot:
    """The chunks that hold the quote of an entry."""

    def __init__(
        self, chunks: Iterable[tuple[str, str, str, str]] = (), quote: str = ""
    ) -> None:
        rows = list(chunks)
        self.ids = [row[0] for row in rows]
        self.documents = list(dict.fromkeys(row[2] for row in rows))
        self.readings = list(dict.fromkeys(row[3] for row in rows))
        self.quote = quote


class _Run:
    """The state while one file is applied."""

    def __init__(
        self,
        writer: CorrectionWriter,
        spec: OntologyFile,
        embed: _Embed,
        entries: list[Correction],
    ) -> None:
        self._writer = writer
        self._embed = embed
        self._rules = FactBuilder(spec)
        self._types = {t.id: t for t in spec.usable_types()}
        self._relations = {r.id: r for r in spec.usable_relations()}
        self._shared = spec.metadata_for("thing")
        self._shared_on_relations = spec.metadata_for("relation")
        self._version = spec.version
        self._chunks: dict[str, list[tuple[str, str, str, str]]] = {}
        self._before = writer.applied_corrections()
        self._decided = self._named_facts(entries)
        self._entry = StoredCorrection("", "")
        self.questions: list[OpenQuestion] = []
        self.left_out: list[LeftOut] = []

    def take_back(self, digests: Mapping[str, str]) -> list[str]:
        """Undo every stored entry that is gone or was edited.

        What the entry wrote is deleted, and the documents that name it have to be
        read again.  These include documents that came after the entry.
        """
        documents: list[str] = []
        for stored in self._before.values():
            if digests.get(stored.id) == stored.digest:
                continue
            named = [*stored.documents, *self._writer.delete_relations_of(stored.id)]
            for key in stored.keys:
                named += self._writer.documents_of(key)
                self._writer.delete_thing(key)
            self._writer.retract(stored.id)
            self._writer.read_again(named)
            self._writer.forget(stored.id)
            documents += named
        self._before = self._writer.applied_corrections()
        return sorted(set(documents))

    def apply(self, entry: Correction) -> bool:
        """Apply one entry and remember what it did."""
        known = self._before.get(entry.id)
        self._entry = known or StoredCorrection(entry.id, entry.digest())
        try:
            self._dispatch(entry)
        except _SkipError:
            self._writer.retract(entry.id)
            return False
        self._writer.remember(self._entry)
        return True

    def _dispatch(self, entry: Correction) -> None:
        old, new = entry.old, entry.new
        spot = self._spot(entry.source)
        if isinstance(old, list):
            if entry.action == "merge" and isinstance(new, ThingRef):
                self._merge(old, new)
        elif isinstance(new, RelationRef) or isinstance(old, RelationRef):
            # The new relation is checked first, so a wrong one changes nothing.
            values = self._relation_values(new) if isinstance(new, RelationRef) else {}
            if isinstance(old, RelationRef):
                self._remove_relation(old, spot, ask=entry.action == "remove")
            if isinstance(new, RelationRef):
                self._write_relation(new, spot, values)
        elif entry.action == "remove" and isinstance(old, ThingRef):
            self._remove_thing(old, spot)
        elif isinstance(new, ThingRef):
            if entry.action == "add":
                self._add_thing(new, spot)
            else:
                self._write_thing(new, old if isinstance(old, ThingRef) else None, spot)

    # ── Report ──────────────────────────────────────────────────────────────

    def _skip(self, reason: str, item: object) -> _SkipError:
        self._leave_out(reason, item)
        return _SkipError()

    def _leave_out(self, reason: str, item: object) -> None:
        self.left_out.append(LeftOut(reason=reason, item=f"{self._entry.id}: {item}"))

    def _ask(self, reason: str, item: object) -> None:
        self.questions.append(
            OpenQuestion(correction=self._entry.id, reason=reason, item=str(item))
        )

    def _touch(self, documents: Iterable[str], *keys: str) -> None:
        """Remember what has to be read again if this entry is taken back."""
        self._entry.documents = sorted({*self._entry.documents, *documents})
        self._entry.keys = sorted({*self._entry.keys, *keys})

    # ── Finding ─────────────────────────────────────────────────────────────

    def _spot(self, place: Place | None) -> _Spot:
        """Return the chunks with the quote; an entry without a place has none."""
        if place is None:
            return _Spot()
        if place.document not in self._chunks:
            self._chunks[place.document] = self._writer.chunks_of(place.document)
        chunks = self._chunks[place.document]
        if not chunks:
            raise self._skip(_NO_DOCUMENT, place.document)
        for quote in (place.before + place.quote + place.after, place.quote):
            found = [row for row in chunks if flat(quote) in flat(row[1])]
            if found:
                return _Spot(found, place.quote)
        self._ask(_GONE, place.quote)
        raise _SkipError

    def _type(self, ref: ThingRef) -> str:
        if ref.type not in self._types:
            raise self._skip(_UNKNOWN, ref.type)
        return self._types[ref.type].name

    def _key(self, ref: ThingRef) -> str:
        return self._rules.key(ref.name, self._type(ref), ref.within)

    def _relation(self, ref: RelationRef) -> tuple[str, str, str]:
        if ref.relation not in self._relations:
            raise self._skip(_UNKNOWN, ref.relation)
        return (
            self._key(ref.start),
            self._relations[ref.relation].name,
            self._key(ref.end),
        )

    def _find(self, ref: ThingRef, spot: _Spot) -> StoredThing | None:
        """Return the thing with this key, or the one with this name at the place."""
        thing = self._writer.thing(self._key(ref))
        if thing is not None or not spot.ids:
            return thing
        wanted = plain_name(ref.name)
        same = [
            thing
            for thing in self._writer.things_in(spot.ids)
            if wanted in map(plain_name, thing.names())
            and thing.key not in self._decided
        ]
        return max(same, key=lambda t: _likeness(t.quote, spot.quote), default=None)

    def _named_facts(self, entries: list[Correction]) -> set[object]:
        """Return the keys of all facts that an entry names as right."""
        named: set[object] = set()
        for entry in entries:
            facts = [entry.new, *(entry.old if isinstance(entry.old, list) else [])]
            for fact in facts:
                if isinstance(fact, ThingRef) and fact.type in self._types:
                    named.add(self._key(fact))
                elif (
                    isinstance(fact, RelationRef)
                    and fact.relation in self._relations
                    and {fact.start.type, fact.end.type} <= set(self._types)
                ):
                    named.add(self._relation(fact))
        return named

    # ── Things ──────────────────────────────────────────────────────────────

    def _add_thing(self, new: ThingRef, spot: _Spot) -> None:
        """Write a thing that a person missed. Another one of this name stays."""
        self._touch(spot.documents, self._key(new))
        found = self._find(new, spot)
        if found is not None and found.key != self._key(new):
            self._ask(_SAME_NAME, found.name)
            found = None
        self._put(new, spot, self._values(new), found)

    def _write_thing(self, new: ThingRef, old: ThingRef | None, spot: _Spot) -> None:
        """Write a thing with the name, type, owner and values of the entry."""
        self._touch(spot.documents, self._key(new))
        found = self._find(old, spot) if old is not None else None
        found = found or self._find(new, spot)
        values = self._values(new)
        before: dict[str, Any] = {}
        if old is not None:
            known = self._attributes(self._type(old))
            before = {
                n: convert(v, known[n].type, known[n].unit) if n in known else v
                for n, v in old.attributes.items()
            }
        if found is not None and old is not None:
            for name, value in values.items():
                read = found.fields.get(name)
                if read not in (None, value, before.get(name)):
                    self._ask(_THIRD, f"{new}: {name} = {read}, corrected to {value}")
        gone = {name: None for name in before if name not in values}
        self._put(new, spot, {**gone, **values}, found)

    def _put(
        self,
        ref: ThingRef,
        spot: _Spot,
        values: dict[str, Any],
        found: StoredThing | None,
    ) -> str:
        """Write *ref*, and join *found* into it if that has another key."""
        key, type_name = self._key(ref), self._type(ref)
        labels = self._rules.labels[type_name]
        known = self._writer.thing(key)
        before = self._rules.labels.get(known.type, ()) if known else ()
        if known is not None and known.type != type_name:
            self._touch(self._writer.documents_of(key), key)
        fields: dict[str, Any] = {
            "name": ref.name,
            "type": type_name,
            "review": "confirmed",
            "ontology_version": self._version,
            "corrections": _with(known, "corrections", [self._entry.id]),
            "value_sources": _with(known, "value_sources", self._stated(values)),
            **values,
        }
        vector = None
        if known is None:
            fields |= {"method": "person", "description": spot.quote, "aliases": []}
            vector = self._embed([ref.name])[ref.name]
        self._writer.put_thing(
            key,
            labels,
            fields,
            vector=vector,
            no_longer=[label for label in before if label not in labels],
        )
        self._writer.link_chunks(spot.ids, key, spot.quote)
        if found is not None and found.key != key:
            self._join(found, key)
        return key

    def _values(self, ref: ThingRef) -> dict[str, Any]:
        known = self._attributes(self._type(ref))
        return {n: self._value(ref, n, v, known) for n, v in ref.attributes.items()}

    def _stated(self, values: Mapping[str, Any]) -> list[str]:
        """Return the note that this entry states *values*."""
        return value_sources(source_of(self._entry.id), values)

    def _value(
        self,
        ref: ThingRef | RelationRef,
        name: str,
        raw: Any,
        attributes: Mapping[str, Attribute],
    ) -> Any:
        if raw is None:
            return None
        known = attributes.get(name)
        value = convert(raw, known.type, known.unit) if known else None
        if value is None:
            raise self._skip(_NO_VALUE, f"{ref}: {name} = {raw}")
        return value

    def _attributes(self, type_name: str) -> dict[str, Attribute]:
        found = [*self._rules.attributes[type_name], *self._shared]
        return {a.name: a for a in found}

    def _remove_thing(self, old: ThingRef, spot: _Spot) -> None:
        found = self._find(old, spot)
        if found is not None:
            self._touch(self._writer.documents_of(found.key))
            self._writer.delete_thing(found.key)
        elif self._is_new(spot):
            wanted = plain_name(old.name)
            for thing in self._writer.things_in(spot.ids):
                if thing.key not in self._decided and _alike(thing.name, wanted):
                    self._ask(_ALIKE, thing.name)
                    self._touch(self._writer.documents_of(thing.key))
                    self._writer.delete_thing(thing.key)
        self._entry.readings = spot.readings

    def _merge(self, old: list[ThingRef], new: ThingRef) -> None:
        """Join both things into the one that stays."""
        key = self._key(new)
        spots = [self._spot(ref.source) for ref in old]
        found = [self._find(ref, spot) for ref, spot in zip(old, spots, strict=True)]
        both = {thing.key: thing for thing in found if thing is not None}
        if set(both) <= {key}:
            return
        stays = both.pop(key, None)
        spot = next(
            (s for r, s in zip(old, spots, strict=True) if self._key(r) == key), _Spot()
        )
        for thing in both.values():
            self._put(new, spot if stays is None else _Spot(), {}, thing)

    def _join(self, old: StoredThing, key: str) -> None:
        """Move the text, the relations and the missing values of *old* to *key*."""
        for one in (old.key, key):
            self._touch(self._writer.documents_of(one), one)
        new = self._writer.thing(key)
        assert new is not None  # written by the caller  # noqa: S101
        names = dict.fromkeys([*new.names(), *old.names()])
        names.pop(new.name, None)
        filled = {
            name: old.fields[name]
            for name in self._attributes(new.type)
            if new.fields.get(name) is None and old.fields.get(name) is not None
        }
        if new.fields.get("method") == "person" and old.fields.get("description"):
            filled["description"] = old.fields["description"]
        fields = {**filled, "aliases": list(names)} | {
            name: _with(new, name, old.fields.get(name) or [])
            for name in ("corrections", "value_sources")
        }
        self._writer.put_thing(key, (), fields)
        self._writer.move_mentions(old.key, key)
        for relation in self._writer.relations(keys=[old.key]):
            self._move(relation, old.key, new)
        self._writer.delete_thing(old.key)

    def _move(self, relation: StoredRelation, old: str, new: StoredThing) -> None:
        """Give a relation of the joined thing to the one that stays."""
        start = new if relation.start.key == old else relation.start
        end = new if relation.end.key == old else relation.end
        item = f"{start.name} {relation.type} {end.name}"
        if start.key == end.key:
            self._leave_out(_ITSELF, item)
        elif not self._rules.orient(start.type, relation.type, end.type):
            self._leave_out(_FORBIDDEN, item)
        else:
            self._writer.put_relation(
                start.key, relation.type, end.key, relation.fields
            )

    # ── Relations ───────────────────────────────────────────────────────────

    def _relation_values(self, new: RelationRef) -> dict[str, Any]:
        """Return the checked values of a relation that the ontology allows."""
        _, name, _ = self._relation(new)
        if not self._rules.orient(self._type(new.start), name, self._type(new.end)):
            raise self._skip(_FORBIDDEN, new)
        attributes = [
            *self._relations[new.relation].attributes,
            *self._shared_on_relations,
        ]
        known = {a.name: a for a in attributes}
        return {n: self._value(new, n, v, known) for n, v in new.attributes.items()}

    def _write_relation(
        self, new: RelationRef, spot: _Spot, values: dict[str, Any]
    ) -> None:
        start, name, end = self._relation(new)
        self._touch(spot.documents)
        near = [r for r in self._relations_at(spot, start) if r.type == name]
        same = next((r for r in near if self._same_names(r, new)), None)
        self._put(new.start, spot, {}, same.start if same else None)
        self._put(new.end, spot, {}, same.end if same else None)
        known = [
            r for r in self._relations_at(spot, start) if r.id == (start, name, end)
        ]
        if not known or known[0].fields.get("method") == "person":
            for relation in self._similar(new, name, spot):
                self._ask(_ALIKE, _line(relation))
        fields: dict[str, Any] = {
            "rel_type": name,
            "review": "confirmed",
            "ontology_version": self._version,
            "corrections": [self._entry.id],
            "sources": spot.ids,
            "quotes": [spot.quote] * len(spot.ids),
            "documents": spot.documents,
            "value_sources": self._stated(values),
            **values,
        }
        if not known:
            fields |= {"method": "person", "confidence": 1.0}
        self._writer.put_relation(start, name, end, fields)

    def _remove_relation(self, old: RelationRef, spot: _Spot, *, ask: bool) -> None:
        """Delete a relation. A similar one is held back until a person decides."""
        wanted = self._relation(old)
        near = self._relations_at(spot, wanted[0])
        found = [r for r in near if r.id == wanted] or [
            r for r in near if r.type == wanted[1] and self._same_names(r, old)
        ]
        if not found and ask and self._is_new(spot):
            found = self._similar(old, wanted[1], spot)
            for relation in found:
                self._ask(_ALIKE, _line(relation))
        for relation in found:
            self._touch(relation.fields.get("documents") or [])
            self._writer.delete_relation(*relation.id)
        self._entry.readings = spot.readings

    def _same_names(self, relation: StoredRelation, ref: RelationRef) -> bool:
        """Whether only the types or the owners differ, and nobody named it."""
        return (
            relation.id not in self._decided
            and plain_name(relation.start.name) == plain_name(ref.start.name)
            and plain_name(relation.end.name) == plain_name(ref.end.name)
        )

    def _is_new(self, spot: _Spot) -> bool:
        """Whether the document was read again after this entry was applied."""
        return not set(spot.readings) <= set(self._entry.readings)

    def _relations_at(self, spot: _Spot, key: str) -> list[StoredRelation]:
        return self._writer.relations(keys=[key], chunks=spot.ids)

    def _similar(
        self, ref: RelationRef, name: str, spot: _Spot
    ) -> list[StoredRelation]:
        """Return relations at the place that are alike but that nobody decided."""
        ends = plain_name(ref.start.name), plain_name(ref.end.name)
        return [
            r
            for r in self._writer.relations(chunks=spot.ids)
            if r.type == name
            and r.id not in self._decided
            and (plain_name(r.start.name), plain_name(r.end.name)) != ends
            and _alike(r.start.name, ends[0])
            and _alike(r.end.name, ends[1])
        ]


def _with(thing: StoredThing | None, name: str, more: Iterable[str]) -> list[str]:
    """Return the list *name* of a thing with *more* entries, each one once."""
    known = (thing.fields.get(name) if thing else None) or []
    return list(dict.fromkeys([*known, *more]))


def _line(relation: StoredRelation) -> str:
    return f"{relation.start.name} {relation.type} {relation.end.name}"


def _likeness(one: str, other: str) -> float:
    return SequenceMatcher(None, one, other).ratio()


def _alike(name: str, wanted: str) -> bool:
    return _likeness(plain_name(name), wanted) >= _SIMILAR
