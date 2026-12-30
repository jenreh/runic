"""From the extraction of a document to checked rows for the graph.

:class:`FactBuilder` is a pure function of the ontology, the chunks and what
was found in them.  It decides which type the ends of a relation have, which
thing a part belongs to and which value fits an attribute.  Everything that does
not fit is left out and reported, so nothing disappears silently.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

from runic.rag.core.domain import (
    ITEM_LENGTH,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    LeftOut,
    ReadFact,
)
from runic.rag.core.text import flat, plain_name
from runic.rag.extraction.quotes import SECTION_LABEL, find_quote
from runic.rag.extraction.units import read_number

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from runic.rag.core.domain import Chunk, Subject
    from runic.rag.ontology.file import Attribute, OntologyFile

__all__ = [
    "UNKNOWN_END",
    "Fact",
    "FactBuilder",
    "GraphFacts",
    "Mention",
    "Thing",
    "convert",
]

_QUOTE_LENGTH = 300
UNKNOWN_END = "relation with an end that was not found"
_OTHER = "Other"
_YES_NO = dict.fromkeys(("yes", "true", "ja", "wahr"), True) | dict.fromkeys(
    ("no", "false", "nein", "falsch"), False
)


@dataclass
class Thing:
    """One entity with its labels and the values of its attributes."""

    key: str
    name: str
    type: str
    labels: tuple[str, ...]
    description: str = ""
    method: str = "model"
    fields: dict[str, Any] = field(default_factory=dict)
    aliases: list[str] = field(default_factory=list)


@dataclass
class Fact:
    """One relation.  ``quotes`` has one entry for each chunk in ``sources``."""

    source: str
    rel_type: str
    target: str
    method: str = "model"
    confidence: float = 1.0
    fields: dict[str, Any] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)
    quotes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Mention:
    """A chunk that says something about a thing."""

    chunk_id: str
    key: str
    quote: str = ""
    method: str = "model"


@dataclass
class GraphFacts:
    """Everything that one document adds to the graph."""

    things: list[Thing] = field(default_factory=list)
    relations: list[Fact] = field(default_factory=list)
    mentions: list[Mention] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)

    def statements(self, chunks: Iterable[Chunk]) -> list[ReadFact]:
        """Return each value and relation as a line that a person can check."""
        places = {chunk.id: chunk for chunk in chunks}
        names = {thing.key: thing.name for thing in self.things}
        first = {m.key: m for m in reversed(self.mentions)}
        rows = [
            (f"{t.name}: {name} = {value}", first[t.key].chunk_id, first[t.key].quote)
            for t in self.things
            for name, value in t.fields.items()
        ]
        rows += [
            (
                f"{names[r.source]} {r.rel_type} {names[r.target]}",
                r.sources[0],
                r.quotes[0],
            )
            for r in self.relations
        ]
        return [
            ReadFact(
                statement=statement,
                document=places[chunk_id].source,
                page=places[chunk_id].page,
                quote=quote,
            )
            for statement, chunk_id, quote in rows
        ]


def convert(value: object, kind: str, unit: str | None = None) -> Any:
    """Return *value* as the type of an attribute, or None if it does not fit.

    A number is converted to the *unit* of the attribute.
    """
    text = str(value).strip()
    if kind == "number":
        return read_number(text, unit)
    if kind == "date":
        try:
            return date.fromisoformat(text).isoformat()
        except ValueError:
            return None
    if kind == "yes_no":
        return _YES_NO.get(text.lower())
    return text or None


def _with_words_of(extraction: Extraction, chunk: Chunk) -> Extraction:
    """Return *extraction* with almost exact quotes replaced by the text of *chunk*.

    A quote stays as it is, and so is left out, if a word that would be replaced is
    also in a name or a value: "chlorite" is not proven by the word "chloride".
    """
    text = " ".join([*chunk.headings, chunk.text])

    def exact[T: (ExtractedEntity, ExtractedRelation)](item: T, *names: str) -> T:
        quote = find_quote(item.quote, text)
        if quote is None:
            return item
        replaced = _words(item.quote.removeprefix(SECTION_LABEL)) - _words(quote)
        if replaced & _words(*names, *map(str, item.attributes.values())):
            return item
        return item.model_copy(update={"quote": quote})

    return Extraction(
        entities=[exact(e, e.name) for e in extraction.entities],
        relations=[exact(r, r.source, r.target) for r in extraction.relations],
    )


def _words(*texts: str) -> set[str]:
    return {word for text in texts for word in plain_name(text).split()}


class FactBuilder:
    """Applies the rules of one ontology to the extraction of a document."""

    def __init__(self, spec: OntologyFile) -> None:
        self.types = {t.name: t for t in spec.usable_types()}
        self.relations = {r.name: r for r in spec.usable_relations()}
        self.labels = {name: tuple(spec.labels_of(name)[1:]) for name in self.types}
        self.attributes = {name: spec.attributes_of(name) for name in self.types}
        self.within = {name: spec.owner_of(name) for name in self.types}
        self.main = spec.main_type()
        self.patterns = [
            (t.name, re.compile(t.pattern)) for t in self.types.values() if t.pattern
        ]

    def build(
        self, found: Sequence[tuple[Chunk, Extraction]], subject: Subject
    ) -> GraphFacts:
        """Return the rows for one document about *subject*."""
        return _Document(self, subject).read(found)

    def key(self, name: str, type_name: str, owner: str = "") -> str:
        """Return the identity of a thing.

        It uses the top level type, because a model does not always choose the
        same special type.  The name of a part is only unique inside its owner.
        """
        plain, top = plain_name(name), self.labels[type_name][0]
        if self.within[type_name] is None:
            return f"{top}:{plain}"
        return f"{top}:{plain_name(owner)}/{plain}"

    def orient(self, source: str, rel_type: str, target: str) -> bool | None:
        """Return True for an allowed pair, False for a reversed one, else None.

        A pair is also allowed for the special types below its types.
        """
        relation = self.relations.get(rel_type)
        pairs = relation.pairs if relation else []
        sources, targets = self.labels[source], self.labels[target]
        if any(a in sources and b in targets for a, b in pairs):
            return True
        if any(a in targets and b in sources for a, b in pairs):
            return False
        return None


class _Document:
    """The working state while one document is read."""

    def __init__(self, rules: FactBuilder, subject: Subject) -> None:
        self._rules = rules
        self._subject = subject
        self._things: dict[str, Thing] = {}
        self._facts: dict[tuple[str, str, str], Fact] = {}
        self._mentions: dict[tuple[str, str], Mention] = {}
        self._left_out: list[LeftOut] = []
        names = () if subject.many else (subject.name, *subject.aliases)
        self._same = {plain_name(name) for name in names if plain_name(name)}

    def read(self, found: Sequence[tuple[Chunk, Extraction]]) -> GraphFacts:
        for chunk, extraction in found:
            self._read_chunk(chunk, extraction)
        return GraphFacts(
            things=list(self._things.values()),
            relations=list(self._facts.values()),
            mentions=list(self._mentions.values()),
            left_out=self._left_out,
        )

    def _read_chunk(self, chunk: Chunk, extraction: Extraction) -> None:
        extraction = _with_words_of(extraction, chunk)
        text = flat(" ".join([*chunk.headings, chunk.text]))
        entities = [
            e for e in extraction.entities if self._usable_entity(e, chunk, text)
        ]
        entities += self._by_pattern(chunk, entities)
        types = self._types_by_name(entities)
        relations = [
            typed
            for r in extraction.relations
            if (typed := self._typed(r, chunk, text, types)) is not None
        ]
        owners = self._owners(relations)
        for entity in entities:
            self._add_thing(entity, chunk, owners)
        for relation in relations:
            self._add_fact(relation, chunk, owners)

    # ── Things ──────────────────────────────────────────────────────────────

    def _usable_entity(self, entity: ExtractedEntity, chunk: Chunk, text: str) -> bool:
        if entity.type == _OTHER:
            return self._leave_out("type Other", entity.name, chunk)
        if entity.type not in self._rules.types or not plain_name(entity.name):
            return self._leave_out("unknown type or empty name", entity.name, chunk)
        if flat(entity.quote or entity.name) not in text:
            return self._leave_out("quote that is not in the text", entity.name, chunk)
        return True

    def _by_pattern(
        self, chunk: Chunk, entities: list[ExtractedEntity]
    ) -> list[ExtractedEntity]:
        known = {(e.type, plain_name(e.name)) for e in entities}
        added: dict[tuple[str, str], ExtractedEntity] = {}
        for type_name, pattern in self._rules.patterns:
            for match in pattern.finditer(chunk.text):
                key = (type_name, plain_name(match[0]))
                if key[1] and key not in known:
                    added.setdefault(
                        key,
                        ExtractedEntity(
                            name=match[0].strip(),
                            type=type_name,
                            quote=match[0],
                            method="pattern",
                        ),
                    )
        return list(added.values())

    def _add_thing(
        self,
        entity: ExtractedEntity,
        chunk: Chunk,
        owners: dict[tuple[str, str], str],
    ) -> str:
        """Add a thing, or what is new about it, and link it with the chunk."""
        name = self._full_name(entity.name, entity.type)
        key = self._key(entity.name, entity.type, owners)
        thing = self._things.get(key)
        if thing is None:
            thing = self._things[key] = Thing(
                key=key,
                name=name,
                type=entity.type,
                labels=self._rules.labels[entity.type],
                description=(entity.description or entity.quote)[:_QUOTE_LENGTH],
                method=entity.method,
            )
        if entity.name not in (thing.name, *thing.aliases):
            thing.aliases.append(entity.name)
        attributes = self._rules.attributes[entity.type]
        self._add_values(
            thing.fields, entity.attributes, attributes, entity.name, chunk
        )
        self._mentions.setdefault(
            (chunk.id, key),
            Mention(chunk.id, key, entity.quote[:_QUOTE_LENGTH], entity.method),
        )
        return key

    def _add_values(
        self,
        fields: dict[str, Any],
        values: Mapping[str, Any],
        attributes: Iterable[Attribute],
        owner: str,
        chunk: Chunk,
    ) -> None:
        """Add the *values* that fit to *fields* and report the others.

        Several texts are joined, and each one stays complete.  Of two different
        numbers, dates or answers only one can be right, so the first one stays and
        a person decides.
        """
        known = {a.name: a for a in attributes}
        for name, raw in values.items():
            if raw in (None, ""):
                continue
            item = f"{owner}: {name} = {raw}"
            if name not in known:
                self._leave_out(
                    "attribute that the ontology does not have", item, chunk
                )
                continue
            kind = known[name].type
            value = convert(raw, kind, known[name].unit)
            stored = fields.get(name)
            if value is None:
                self._leave_out("value that does not fit its attribute", item, chunk)
            elif stored is None:
                fields[name] = value
            elif kind == "text":
                if f"; {value}; " not in f"; {stored}; ":
                    fields[name] = f"{stored}; {value}"
            elif stored != value:
                self._leave_out(
                    "another value than the one that is stored",
                    f"{item}, stored is {stored}",
                    chunk,
                )

    def _full_name(self, name: str, type_name: str) -> str:
        """Return the name of the subject for its other names."""
        is_main = self._rules.main in self._rules.labels[type_name]
        is_subject = is_main and plain_name(name) in self._same
        return self._subject.name if is_subject else name.strip()

    def _key(
        self, name: str, type_name: str, owners: dict[tuple[str, str], str]
    ) -> str:
        """Return the identity of a thing.

        Without a relation to an owner in the same chunk, a part belongs to the
        subject.
        """
        full = self._full_name(name, type_name)
        owner = owners.get((plain_name(full), type_name), self._subject.name)
        return self._rules.key(full, type_name, owner)

    # ── Relations ───────────────────────────────────────────────────────────

    def _types_by_name(self, entities: list[ExtractedEntity]) -> dict[str, list[str]]:
        types: dict[str, list[str]] = {}
        for entity in entities:
            types.setdefault(plain_name(entity.name), []).append(entity.type)
        if self._rules.main:
            for name in self._same:
                types.setdefault(name, [self._rules.main])
        return types

    def _typed(
        self,
        relation: ExtractedRelation,
        chunk: Chunk,
        text: str,
        types: dict[str, list[str]],
    ) -> ExtractedRelation | None:
        """Return the relation with the types of its ends, in the allowed direction."""
        item = f"{relation.source} {relation.rel_type} {relation.target}"
        if flat(relation.quote) not in text:
            self._leave_out("quote that is not in the text", item, chunk)
            return None
        source, target = plain_name(relation.source), plain_name(relation.target)
        if not source or not target:
            self._leave_out("relation with an end without a name", item, chunk)
            return None
        sources = [relation.source_type] if relation.source_type else types.get(source)
        targets = [relation.target_type] if relation.target_type else types.get(target)
        if not sources or not targets:
            self._leave_out(UNKNOWN_END, item, chunk)
            return None
        ways = {
            (a, b): way
            for a in sources
            for b in targets
            if (way := self._rules.orient(a, relation.rel_type, b)) is not None
        }
        if not ways:
            self._leave_out("relation that the ontology does not allow", item, chunk)
            return None
        # A pair in the written direction is better than a reversed one.
        (a, b), forward = max(ways.items(), key=lambda entry: entry[1])
        if source == target and a == b:
            self._leave_out("relation of a thing with itself", item, chunk)
            return None
        typed = relation.model_copy(update={"source_type": a, "target_type": b})
        if forward:
            return typed
        return typed.model_copy(
            update={
                "source": relation.target,
                "source_type": b,
                "target": relation.source,
                "target_type": a,
            }
        )

    def _owners(self, relations: list[ExtractedRelation]) -> dict[tuple[str, str], str]:
        """Return the owner of each part that a relation of this chunk names."""
        owners: dict[tuple[str, str], str] = {}
        for r in relations:
            ends = [
                (r.source, r.source_type, r.target, r.target_type),
                (r.target, r.target_type, r.source, r.source_type),
            ]
            for part, part_type, owner, owner_type in ends:
                if self._rules.within[part_type] in self._rules.labels[owner_type]:
                    name = self._full_name(owner, owner_type)
                    owners.setdefault((plain_name(part), part_type), name)
        return owners

    def _add_fact(
        self,
        relation: ExtractedRelation,
        chunk: Chunk,
        owners: dict[tuple[str, str], str],
    ) -> None:
        ends = []
        for name, type_name in (
            (relation.source, relation.source_type),
            (relation.target, relation.target_type),
        ):
            end = ExtractedEntity(
                name=name,
                type=type_name,
                quote=relation.quote,
                method=relation.method,
            )
            ends.append(self._add_thing(end, chunk, owners))
        source, target = ends
        if source == target:
            self._leave_out("relation of a thing with itself", relation.source, chunk)
            return
        fact = self._facts.setdefault(
            (source, relation.rel_type, target),
            Fact(
                source,
                relation.rel_type,
                target,
                method=relation.method,
                confidence=relation.confidence,
            ),
        )
        attributes = self._rules.relations[relation.rel_type].attributes
        owner = f"{relation.source} {relation.rel_type}"
        self._add_values(fact.fields, relation.attributes, attributes, owner, chunk)
        if chunk.id not in fact.sources:
            fact.sources.append(chunk.id)
            fact.quotes.append(relation.quote[:_QUOTE_LENGTH])

    # ── Report ──────────────────────────────────────────────────────────────

    def _leave_out(self, reason: str, item: str, chunk: Chunk) -> bool:
        self._left_out.append(
            LeftOut(reason=reason, item=item[:ITEM_LENGTH], chunk_id=chunk.id)
        )
        return False


def count_reasons(left_out: Iterable[LeftOut]) -> dict[str, int]:
    """Return how often each reason occurs, the most frequent first."""
    return dict(Counter(item.reason for item in left_out).most_common())
