"""Finds out what the documents in the graph are for each other.

An application states most relations.  runic adds those that a title says, e.g. "Annex C
to Contract A", and those between a text and the documents that it names.  With an
ontology, it also suggests those that a model has read in a text.

Nothing here reads or writes the graph.  See :mod:`runic.rag.versions.service` for that
and :mod:`runic.rag.versions.validity` for the effect of the relations.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property
from typing import TYPE_CHECKING

from runic.rag.core.domain import ITEM_LENGTH, DocumentRelation, LeftOut
from runic.rag.core.text import plain_name
from runic.rag.versions.validity import (
    AMENDS,
    ANNEX_OF,
    REFERENCES,
    REPLACES,
    DocumentsOnDay,
    check_relations,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence

    from runic.rag.core.domain import DocumentName, DocumentStatement, StoredDocument

__all__ = ["FoundRelations", "find_relations", "stored_relations", "with_stated"]

_NO_DOCUMENT = "no document in the graph has this title"
_SEVERAL = "several documents in the graph have this title"

_ANNEX = re.compile(
    r"\s*(?:annex|appendix|attachment|enclosure|exhibit|schedule|anhang|anlage|beilage)\b",
    re.IGNORECASE,
)
# The source, the kind and the target of a relation.
type _Edge = tuple[str, str, str]

# These relations are read again each time, because their text can be gone.
_READ_IN_A_TEXT = ("model", "text")
# "1.1" is another number than "1", so the short name has all of it.
_SHORT_NAME = re.compile(r"\s*\w+(?:\s+\w+(?:[.\-/](?:\d+|\w\b))*)?")
_BELONGS_TO = re.compile(
    r"\s(?:to|of|zu|zum|zur)\s+(?:(?:the|dem|der)\s+)?", re.IGNORECASE
)


@dataclass(frozen=True)
class FoundRelations:
    """All relations of each document, and what could not become one.

    ``missing`` holds the names of documents in a text that no title fits.  All three
    have the sources of the documents as keys.
    """

    relations: dict[str, list[DocumentRelation]] = field(default_factory=dict)
    left_out: dict[str, list[LeftOut]] = field(default_factory=dict)
    missing: dict[str, list[str]] = field(default_factory=dict)

    def missing_for(self, source: str) -> list[str]:
        """Return the documents that *source* names and that are not in the graph.

        A relation names the source of a document, and a text names its title.
        """
        targets = [
            relation.target
            for relation in self.relations.get(source, [])
            if relation.review == "confirmed" and relation.target not in self.relations
        ]
        return list(dict.fromkeys([*targets, *self.missing.get(source, [])]))

    def links(self) -> dict[str, list[DocumentRelation]]:
        """Return the relations between two documents that are both in the graph."""
        return {
            source: [
                relation
                for relation in relations
                if relation.review != "rejected" and relation.target in self.relations
            ]
            for source, relations in self.relations.items()
        }


def find_relations(
    documents: Iterable[StoredDocument],
    statements: Iterable[DocumentStatement] = (),
    names: Mapping[str, Iterable[DocumentName]] | None = None,
    *,
    today: date = date.max,
) -> FoundRelations:
    """Return the relations of all *documents*.

    These are the stored ones, those that a title says, those in the *statements* that a
    model has read, and those to the documents that a text names.  *names* has the source
    of each such text as key.  If a name fits several versions of one document, the one
    that is valid *today* counts.
    """
    search = _Search(documents, today)
    search.read_titles()
    search.read_statements(statements)
    search.read_names(names or {})
    search.add_what_was_read()
    return search.found


def stored_relations(document: StoredDocument) -> list[DocumentRelation]:
    """Return all relations of *document*, also those without an effect."""
    return [*document.relations, *document.suggestions, *document.rejected]


def with_stated(
    stored: Sequence[DocumentRelation], stated: Iterable[DocumentRelation]
) -> list[DocumentRelation]:
    """Return the *stated* relations of a document and the *stored* ones of other kinds.

    So an ingestion that names no relation keeps what an earlier one has stated.  A
    rejected relation stays rejected, except if it is stated now.
    """
    new = {
        (relation.kind, relation.target): relation.model_copy(
            update={"method": "stated"}
        )
        for relation in stated
    }
    kinds = {kind for kind, _ in new}
    kept = [
        r
        for r in stored
        if r.kind not in kinds
        or (r.review == "rejected" and (r.kind, r.target) not in new)
    ]
    return [*kept, *new.values()]


class _Search:
    """The relations of all documents while they are being found."""

    def __init__(self, documents: Iterable[StoredDocument], today: date) -> None:
        self._today = today
        self._documents = {document.source: document for document in documents}
        self._confirmed = {
            source: [r for r in document.relations if r.method not in _READ_IN_A_TEXT]
            for source, document in self._documents.items()
        }
        self._read: dict[str, list[DocumentRelation]] = defaultdict(list)
        self._annexes: dict[str, list[str]] = defaultdict(list)
        self._left_out: dict[str, list[LeftOut]] = defaultdict(list)
        self._missing: dict[str, list[str]] = defaultdict(list)
        # A quote for each chunk that says a relation: (source, kind, target).
        self._places: dict[_Edge, dict[str, str]] = defaultdict(dict)
        self._in_text: set[_Edge] = set()
        self._by_title: dict[str, list[str]] = defaultdict(list)
        for source, document in self._documents.items():
            if title := plain_name(document.title):
                self._by_title[title].append(source)

    @property
    def found(self) -> FoundRelations:
        order = ("confirmed", "open", "rejected")
        return FoundRelations(
            relations={
                source: sorted(
                    [*self._confirmed[source], *self._read[source], *document.rejected],
                    key=lambda relation: order.index(relation.review),
                )
                for source, document in self._documents.items()
            },
            left_out=dict(self._left_out),
            missing=dict(self._missing),
        )

    # ── Titles ──────────────────────────────────────────────────────────────

    def read_titles(self) -> None:
        """Find the contract of each annex that no relation names.

        A contract that was removed can be back with another source.
        """
        for source, document in self._documents.items():
            contracts = [*_contracts_in(document.title)]
            self._confirmed[source] = [
                relation
                for relation in self._confirmed[source]
                if relation.method != "title" or self._is_named(relation, contracts)
            ]
            if contracts and all(
                relation.method == "title" and relation.target not in self._documents
                for relation in self._confirmed[source]
                if relation.kind == ANNEX_OF
            ):
                self._find_contract(document, contracts)
        for source, relations in self._confirmed.items():
            for relation in relations:
                if relation.kind == ANNEX_OF:
                    self._annexes[relation.target].append(source)

    def _is_named(self, relation: DocumentRelation, contracts: list[str]) -> bool:
        target = self._documents.get(relation.target)
        return bool(contracts) and (
            target is None or plain_name(target.title) in contracts
        )

    def _find_contract(self, annex: StoredDocument, contracts: list[str]) -> None:
        """Add the only contract that fits, in place of one that was removed."""
        confirmed = self._confirmed[annex.source]
        others = [relation for relation in confirmed if relation.kind != ANNEX_OF]
        fitting = next(filter(None, map(self._by_title.get, contracts)), [])
        rejected = {r.target for r in annex.rejected if r.kind == ANNEX_OF}
        if rejected.intersection(fitting) or (not fitting and others != confirmed):
            return
        try:
            target = _the_only(fitting)
            found = DocumentRelation(kind=ANNEX_OF, target=target, method="title")
            check_relations(annex.source, [found], self._confirmed)
        except ValueError as exc:
            self._leave_out(annex.source, str(exc), annex.title)
        else:
            self._confirmed[annex.source] = [*others, found]

    def _leave_out(self, source: str, reason: str, item: str, chunk: str = "") -> None:
        entry = LeftOut(reason=reason, item=item[:ITEM_LENGTH], chunk_id=chunk)
        self._left_out[source].append(entry)

    # ── What a model has read ───────────────────────────────────────────────

    def read_statements(self, statements: Iterable[DocumentStatement]) -> None:
        """Find the documents that a model has read about, also their annexes."""
        for said in statements:
            if said.said_by not in self._documents:
                continue
            try:
                source = self._named(said.source_names, said.said_by)
                target = self._named(said.target_names, said.said_by)
                relation = DocumentRelation(kind=said.kind, target=target)
                check_relations(source, [relation], self._confirmed)
            except ValueError as exc:
                item = f"{said.source_names[0]} {said.kind} {said.target_names[0]}"
                self._leave_out(said.said_by, str(exc), item, said.chunks[0])
            else:
                quotes = zip(said.chunks, said.quotes, strict=True)
                self._places[source, said.kind, target].update(quotes)

    def add_what_was_read(self) -> None:
        """Suggest the relations that are not confirmed, and quote the others.

        A mention of another document needs no confirmation, because it hides none.
        """
        places = self._places
        for source, relations in self._confirmed.items():
            self._confirmed[source] = [
                _quoted(
                    relation, places.pop((source, relation.kind, relation.target), {})
                )
                for relation in relations
            ]
        for edge, quotes in sorted(places.items()):
            source, kind, target = edge
            rejected = self._documents[source].rejected
            if any((r.kind, r.target) == (kind, target) for r in rejected):
                continue
            found = DocumentRelation(
                kind=kind,
                target=target,
                method="text" if edge in self._in_text else "model",
                review="confirmed" if kind == REFERENCES else "open",
            )
            self._read[source].append(_quoted(found, quotes))

    # ── What a text names ───────────────────────────────────────────────────

    def read_names(self, names: Mapping[str, Iterable[DocumentName]]) -> None:
        """Find the documents that the text of each source names."""
        for said_by, named in names.items():
            if said_by not in self._documents:
                continue
            for name in named:
                self._read_name(said_by, name)

    def _read_name(self, said_by: str, name: DocumentName) -> None:
        fitting = self._meant_by(name.name, said_by)
        if said_by in fitting:
            return
        if not fitting and name.kind != "standard":
            # A title that no document has any more is only a text.
            if name.kind == "name":
                self._missing[said_by].append(name.name)
            return
        try:
            target = _the_only(self._valid_version(fitting))
        except ValueError as exc:
            self._leave_out(said_by, str(exc), name.name, next(iter(name.places)))
        else:
            edge = (said_by, REFERENCES, target)
            self._in_text.add(edge)
            self._places[edge].update(name.places)

    def _meant_by(self, name: str, said_by: str) -> list[str]:
        """Return the documents that the text of *said_by* can mean with *name*.

        A short name such as "Annex C" means an annex that is near, if there is one.
        "Annex C to Contract A" can also be the short name of an annex of this contract.
        """
        wanted = plain_name(name)
        if wanted in _names_of(self._documents[said_by]):
            return [said_by]
        place = _BELONGS_TO.search(name)
        if place is None:
            short, near = wanted, self._annexes_near(said_by)
        else:
            short = plain_name(name[: place.start()])
            contracts = self._by_title.get(plain_name(name[place.end() :]), [])
            near = {annex for c in contracts for annex in self._annexes.get(c, [])}
        near |= {version for annex in near for version in self._versions(annex)}
        fitting = [s for s in sorted(near) if short in _names_of(self._documents[s])]
        return fitting or self._by_title.get(wanted, [])

    def _valid_version(self, fitting: list[str]) -> list[str]:
        """Return the valid one if all documents are versions of one document."""
        if len(fitting) < 2 or not self._versions(fitting[0]).issuperset(fitting):
            return fitting
        return [s for s in fitting if s not in self._outdated] or fitting

    @cached_property
    def _outdated(self) -> Mapping[str, str | None]:
        documents = [
            document.model_copy(update={"relations": self._confirmed[source]})
            for source, document in self._documents.items()
        ]
        return DocumentsOnDay(documents, self._today).outdated()

    @cached_property
    def _next_versions(self) -> dict[str, set[str]]:
        """Return the versions directly before and after each document."""
        found: dict[str, set[str]] = defaultdict(set)
        for source in self._documents:
            for older in self._targets(source, REPLACES) & self._documents.keys():
                found[source].add(older)
                found[older].add(source)
        return found

    def _versions(self, source: str) -> set[str]:
        """Return all versions of the document *source*, also itself."""
        versions, ahead = {source}, [source]
        while ahead:
            new = self._next_versions.get(ahead.pop(), set()) - versions
            versions |= new
            ahead += new
        return versions

    # ── Names in both ───────────────────────────────────────────────────────

    def _named(self, names: Iterable[str], said_by: str) -> str:
        """Return the document that *said_by* means with one of these *names*.

        A short name such as "Annex C" only counts for the annexes that are near.
        """
        wanted = set(filter(None, map(plain_name, names)))
        if plain_name(self._documents[said_by].title) in wanted:
            return said_by
        near = [
            source
            for source in self._annexes_near(said_by)
            if wanted & _names_of(self._documents[source])
        ]
        everywhere = [
            s for name in sorted(wanted) for s in self._by_title.get(name, [])
        ]
        return _the_only(near or everywhere)

    def _annexes_near(self, source: str) -> set[str]:
        """Return the annexes of *source*, of its contracts and of their older versions.

        The contract of an amendment is the one that it changes.
        """
        contracts = {
            source,
            *self._targets(source, ANNEX_OF),
            *self._targets(source, AMENDS),
        }
        ahead = list(contracts)
        while ahead:
            older = self._targets(ahead.pop(), REPLACES) - contracts
            contracts |= older
            ahead += older
        annexes = {annex for c in contracts for annex in self._annexes.get(c, [])}
        return annexes - {source}

    def _targets(self, source: str, kind: str) -> set[str]:
        return {r.target for r in self._confirmed.get(source, []) if r.kind == kind}


def _quoted(relation: DocumentRelation, places: Mapping[str, str]) -> DocumentRelation:
    """Return *relation* with the quotes from *places*, which has the chunks as keys.

    Quotes without a chunk come from an application, so they stay until there are others.
    """
    if not places and not relation.sources:
        return relation
    chunks = sorted(places)
    quotes = [places[chunk] for chunk in chunks]
    return relation.model_copy(update={"quotes": quotes, "sources": chunks})


def _the_only(sources: Sequence[str]) -> str:
    if len(sources) != 1:
        raise ValueError(_SEVERAL if sources else _NO_DOCUMENT)
    return sources[0]


def _names_of(annex: StoredDocument) -> set[str]:
    """Return the title of *annex* and its short names, e.g. "annex c"."""
    title = annex.title
    names = {plain_name(title)}
    if _ANNEX.match(title):
        own = _BELONGS_TO.split(title, maxsplit=1)[0]
        names.add(plain_name(own))
        if short := _SHORT_NAME.match(own):
            names.add(plain_name(short.group()))
    return names


def _contracts_in(title: str) -> Iterator[str]:
    """Yield what an annex with this *title* can belong to, the longest name first.

    "Schedule of prices to Contract A" has two places where the name can start.  A name
    that is an annex itself is the last one, because it is not about its own contract.
    """
    if not _ANNEX.match(title):
        return
    for place in _BELONGS_TO.finditer(title):
        name = title[place.end() :]
        yield plain_name(name)
        if _ANNEX.match(name):
            return
