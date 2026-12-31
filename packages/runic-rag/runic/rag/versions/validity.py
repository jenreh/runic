"""Which documents are valid on a certain day, and which ones belong together.

A document stops being valid on three ways: its dates say so, a newer document replaces
it, or no contract that it belongs to is valid any more.  Nothing is guessed, e.g. from a
version number, because a wrong guess would hide a valid document.  Nothing is stored
either, so everything is right again after a relation or a document was removed.

A new version takes over the annexes of the version that it replaces.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import cached_property
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence

    from runic.rag.core.domain import DocumentRelation, StoredDocument

__all__ = [
    "AMENDS",
    "ANNEX_OF",
    "DROPS",
    "REFERENCES",
    "REPLACES",
    "DocumentsOnDay",
    "check_relations",
    "unique_names",
]

REPLACES = "replaces"
"""The kind of relation from a new version of a document to the old one."""
ANNEX_OF = "annex_of"
"""The kind of relation from an annex to its contract."""
AMENDS = "amends"
"""The kind of relation from a change to the document that it changes in part."""
DROPS = "drops"
"""The kind of relation from a contract, or its amendment, to an annex that ends."""
REFERENCES = "references"
"""The kind of relation from a document to one that it only mentions."""

# How a relation is told to the model.  Other kinds are shown with their own name.
# How many documents that a text only mentions are named in words.
_MENTIONS = 10
_WORDS = {
    REPLACES: "replaces",
    ANNEX_OF: "annex of",
    AMENDS: "amends",
    DROPS: "no longer uses",
    REFERENCES: "mentions",
}
_CIRCLES = {
    REPLACES: "{} would replace itself. A new version needs a source of its own.",
    ANNEX_OF: "{} would be an annex of itself.",
}


class DocumentsOnDay:
    """What the documents are for each other on one day.

    The relations of a document count from its own ``valid_from``.  A document that is
    only named in a relation counts as one without dates, because a new contract keeps
    the annexes of the old one after that one was removed.
    """

    def __init__(self, documents: Iterable[StoredDocument], day: date) -> None:
        self._documents = {document.source: document for document in documents}
        self._day = day
        started = sorted(
            (d for d in self._documents.values() if _first_day(d) <= day.isoformat()),
            key=lambda d: (_first_day(d), d.source),
        )
        self._targets: dict[tuple[str, str], list[str]] = defaultdict(list)
        self._sources: dict[tuple[str, str], list[str]] = defaultdict(list)
        for document in started:
            for relation in document.relations:
                self._targets[relation.kind, document.source].append(relation.target)
                self._sources[relation.kind, relation.target].append(document.source)
        # The one that has started last counts.
        self._successor = {
            old: new[-1]
            for (kind, old), new in self._sources.items()
            if kind == REPLACES
        }
        self._current = self._neither_expired_nor_replaced()
        self._drops = self._drops_of_contracts()
        self._dropped: dict[str, set[str]] = defaultdict(set)
        self._take_back_dropped()
        self._stated = self._stated_annexes()
        self._contracts: dict[str, dict[str, str]] = defaultdict(dict)
        for contract in self._stated:
            for annex, stated_for in self._annexes(contract).items():
                self._contracts[annex][contract] = stated_for
        self._valid = self._with_a_valid_contract()

    # ── Which documents are valid ───────────────────────────────────────────

    def _neither_expired_nor_replaced(self) -> set[str]:
        named = {target for targets in self._targets.values() for target in targets}
        return {
            source
            for source in named | set(self._documents)
            if source not in self._successor and self._is_in_time(source)
        }

    def _is_in_time(self, source: str) -> bool:
        document = self._documents.get(source)
        if document is None:
            return True
        today = self._day.isoformat()
        return _first_day(document) <= today <= (_last_day(document) or today)

    def _belongs_to(self, source: str) -> set[str]:
        """Return the contracts of an annex, and what a change is about."""
        return {
            *self._contracts.get(source, ()),
            *self._targets.get((AMENDS, source), ()),
        }

    def _with_a_valid_contract(self) -> set[str]:
        """Take out what belongs only to documents that are not valid."""
        belongs = {source: self._belongs_to(source) for source in self._current}
        valid = {s for s in self._current if belongs[s] or s not in self._dropped}
        while outdated := {
            s for s in valid if belongs[s] and belongs[s].isdisjoint(valid)
        }:
            valid -= outdated
        return valid

    def outdated(self) -> dict[str, str | None]:
        """Return the documents that are not valid, each with its newest successor.

        ``valid_from`` and ``valid_to`` are the first and the last valid day, and a
        document without dates is always valid.  A successor counts from its own
        ``valid_from``, also after its last day.  It is None if another reason says that
        the document is not valid.
        """
        return {
            source: newest if (newest := self._newest(source)) != source else None
            for source in sorted(self._documents)
            if source not in self._valid
        }

    def _later_versions(self, source: str) -> Iterator[str]:
        """Yield the versions after *source*, and stop where a circle closes."""
        seen = {source}
        while (following := self._successor.get(source)) and following not in seen:
            seen.add(following)
            yield following
            source = following

    def _newest(self, source: str) -> str:
        return [source, *self._later_versions(source)][-1]

    # ── Annexes ─────────────────────────────────────────────────────────────

    def _drops_of_contracts(self) -> dict[str, set[str]]:
        """Return the annexes that each contract does not use any more.

        An amendment can say it for its contract, until it expires or is replaced.
        """
        found: dict[str, set[str]] = defaultdict(set)
        for (kind, source), dropped in self._targets.items():
            if kind == DROPS:
                found[source].update(dropped)
                if source in self._current:
                    for contract in self._targets.get((AMENDS, source), ()):
                        found[contract].update(dropped)
        return found

    def _take_back_dropped(self) -> None:
        """Take out each annex that was stated for a contract and that it drops.

        A newer version that was stated for the contract too stays.
        """
        for contract, dropped in self._drops.items():
            for annex in list(self._sources.get((ANNEX_OF, contract), ())):
                versions = {annex, *self._later_versions(annex)}
                if not versions.isdisjoint(dropped):
                    self._sources[ANNEX_OF, contract].remove(annex)
                    self._targets[ANNEX_OF, annex].remove(contract)
                    self._dropped[self._newest(annex)].add(contract)

    def _oldest_first(self) -> list[str]:
        """Return all versions of all contracts, each one after its older versions."""
        ordered: list[str] = []
        seen: set[str] = set()
        ahead = [(s, False) for kind, s in self._targets if kind == REPLACES]
        ahead += [(s, False) for kind, s in self._sources if kind == ANNEX_OF]
        while ahead:
            source, is_ready = ahead.pop()
            if is_ready:
                ordered.append(source)
            elif source not in seen:
                seen.add(source)
                ahead.append((source, True))
                older = self._targets.get((REPLACES, source), ())
                ahead += [(version, False) for version in older]
        return ordered

    def _stated_annexes(self) -> dict[str, dict[str, str]]:
        """Return the annexes of each contract, with the version that each is for.

        A newer version of an annex does not count here yet.
        """
        stated: dict[str, dict[str, str]] = {}
        for contract in self._oldest_first():
            dropped = {self._newest(annex) for annex in self._drops.get(contract, ())}
            taken_over = {
                annex: stated_for
                for older in self._targets.get((REPLACES, contract), ())
                for annex, stated_for in stated.get(older, {}).items()
                if not dropped or self._newest(annex) not in dropped
            }
            own = self._sources.get((ANNEX_OF, contract), ())
            stated[contract] = taken_over | dict.fromkeys(own, contract)
        return stated

    def _annexes(self, contract: str) -> dict[str, str]:
        """Return the newest version of each annex, with the version that it is for."""
        found: dict[str, str] = {}
        for annex, stated_for in self._stated.get(contract, {}).items():
            newest = self._newest(annex)
            if self._is_in_time(newest) and (
                newest not in found or stated_for == contract
            ):
                found[newest] = stated_for
        return found

    def annexes_of(self, contract: str) -> dict[str, str]:
        """Return the annexes of *contract*, with the version that each was stated for.

        An old contract has the annexes of its last valid day.  If this day is not known,
        a newer version of an annex only counts if it was stated for the old contract too.
        """
        if contract in self._current:
            return self._annexes(contract)
        there = self._on_a_valid_day_of(contract, self._family_of(contract))
        if there is not None:
            return there._annexes(contract)  # noqa: SLF001 - the same class
        stated = self._stated.get(contract, {})
        return {
            annex: stated_for
            for annex, stated_for in stated.items()
            if stated.keys().isdisjoint(self._later_versions(annex))
        }

    @cached_property
    def _near(self) -> dict[tuple[str, str], set[str]]:
        """Return the next versions, amendments and possible annexes of each document."""
        found: dict[tuple[str, str], set[str]] = defaultdict(set)
        for document in self._documents.values():
            source = document.source
            for relation in document.relations:
                target = relation.target
                if relation.kind == REPLACES:
                    found[REPLACES, source].add(target)
                    found[REPLACES, target].add(source)
                elif relation.kind == ANNEX_OF:
                    found[ANNEX_OF, target].add(source)
                elif relation.kind == DROPS:
                    found[ANNEX_OF, source].add(target)
                elif relation.kind == AMENDS:
                    found[AMENDS, target].add(source)
        return found

    def _all_versions(self, sources: Iterable[str]) -> set[str]:
        versions = set(sources)
        ahead = list(versions)
        while ahead:
            new = self._near.get((REPLACES, ahead.pop()), set()) - versions
            versions |= new
            ahead += new
        return versions

    def _family_of(self, source: str) -> list[StoredDocument]:
        """Return the documents that can change which annexes *source* has.

        They only have their relations with each other, because one annex can belong to
        very many contracts.
        """
        contracts = self._all_versions([source])
        others = {
            other
            for contract in contracts
            for kind in (ANNEX_OF, AMENDS)
            for other in self._near.get((kind, contract), ())
        }
        family = contracts | self._all_versions(others)
        return [
            document.model_copy(
                update={
                    "relations": [r for r in document.relations if r.target in family]
                }
            )
            for member in family
            if (document := self._documents.get(member))
        ]

    def _on_a_valid_day_of(
        self, source: str, documents: Iterable[StoredDocument]
    ) -> DocumentsOnDay | None:
        """Return *documents* on the day closest to this one on which *source* counts.

        This is its first day or its last one, or None if the last one is not known.
        """
        document = self._documents.get(source)
        if document is None or source in self._current:
            return self
        today = self._day.isoformat()
        if (first := _first_day(document)) > today:
            return DocumentsOnDay(documents, date.fromisoformat(first))
        ends = [date.fromisoformat(last) for last in (_last_day(document),) if last]
        ends += [
            date.fromisoformat(first) - timedelta(days=1)
            for new in self._sources.get((REPLACES, source), ())
            # No day comes before the first one, which many systems write for "no date".
            if (first := _first_day(self._documents[new])) > date.min.isoformat()
        ]
        return DocumentsOnDay(documents, min(ends)) if ends else None

    # ── Documents that belong together ──────────────────────────────────────

    def related_to(
        self, source: str, kinds: Iterable[str], *, include_outdated: bool = False
    ) -> set[str]:
        """Return the documents that have a relation of these *kinds* with *source*.

        Both directions count.  An old document gets what belonged to it on its last
        valid day.
        """
        wanted = set(kinds)
        there = self._on_a_valid_day_of(source, self._documents.values()) or self
        found = there._linked_with(source, wanted)  # noqa: SLF001 - the same class
        if not include_outdated:
            found &= there._usable_with(source)  # noqa: SLF001
        if ANNEX_OF in wanted:
            found |= self.annexes_of(source).keys()
        return found & self._documents.keys()

    def _linked_with(self, source: str, kinds: set[str]) -> set[str]:
        found = {
            other
            for kind in kinds
            for others in (self._targets, self._sources)
            for other in others.get((kind, source), ())
        }
        if ANNEX_OF in kinds:
            found |= self._contracts.get(source, {}).keys()
        return found

    def _usable_with(self, source: str) -> set[str]:
        """Return the valid documents, and what is only outdated because of *source*."""
        return self._valid if source in self._valid else self._current

    # ── How a document is shown ─────────────────────────────────────────────

    def described(self) -> list[StoredDocument]:
        """Return the documents with their state, and their relations in words."""
        outdated = self.outdated()
        found = {
            source: document.model_copy(
                update={
                    "valid": source not in outdated,
                    "replaced_by": outdated.get(source),
                    **self._reasons(source),
                }
            )
            for source, document in self._documents.items()
        }
        names = unique_names(found)
        return [
            document.model_copy(
                update={"links": self._in_words(document, found, names)}
            )
            if document.relations or source in self._contracts
            else document
            for source, document in found.items()
        ]

    def _reasons(self, source: str) -> dict[str, list[str]]:
        """Return why *source* is outdated, if neither a date nor a version says it."""
        if source in self._valid or source not in self._current:
            return {}
        contracts = sorted(self._belongs_to(source))
        dropped = [] if contracts else sorted(self._dropped[source])
        return {"outdated_with": contracts, "dropped_by": dropped}

    def _in_words(
        self,
        document: StoredDocument,
        documents: Mapping[str, StoredDocument],
        names: Mapping[str, str],
    ) -> list[str]:
        def name(source: str) -> str:
            return names.get(source, source)

        def with_note(source: str) -> str:
            note = documents[source].note if source in documents else ""
            return f"{name(source)} ({note})" if note else name(source)

        words = []
        contracts = {
            contract: stated_for
            for contract, stated_for in self._contracts.get(document.source, {}).items()
            if contract in self._valid
        }
        dropped = self._dropped.get(self._newest(document.source), set())
        for relation in document.relations:
            kind, target = relation.kind, relation.target
            if kind == REFERENCES or (
                kind == ANNEX_OF and (contracts or target in dropped)
            ):
                continue
            verb = _WORDS.get(kind, kind.replace("_", " "))
            shown = name if kind in (REPLACES, DROPS) else with_note
            words.append(f"{verb} {shown(target)}")
        for contract, stated_for in sorted(contracts.items()):
            taken = f", taken over from {name(stated_for)}"
            words.append(
                f"{_WORDS[ANNEX_OF]} {name(contract)}"
                f"{taken if stated_for != contract else ''}"
            )
        mentioned = _mentioned(document, documents)
        words += [f"{_WORDS[REFERENCES]} {with_note(s)}" for s in mentioned[:_MENTIONS]]
        if more := mentioned[_MENTIONS:]:
            words.append(f"{_WORDS[REFERENCES]} {len(more)} other documents")
        return words


def _mentioned(
    document: StoredDocument, documents: Mapping[str, StoredDocument]
) -> list[str]:
    """Return what *document* only mentions, first what is not valid any more.

    A long text can mention hundreds, and the successor of one matters most.
    """
    related = {r.target for r in document.relations if r.kind != REFERENCES}
    mentioned = {r.target for r in document.relations if r.kind == REFERENCES}

    def is_valid(source: str) -> bool:
        return source not in documents or not documents[source].note

    return sorted(mentioned - related, key=lambda source: (is_valid(source), source))


def unique_names(documents: Mapping[str, StoredDocument]) -> dict[str, str]:
    """Return a different name for each document; two with one name show their source."""
    often = Counter(document.name for document in documents.values())
    return {
        source: d.name if often[d.name] == 1 else f"{d.name} ({source})"
        for source, d in documents.items()
    }


def check_relations(
    source: str,
    relations: Sequence[DocumentRelation],
    stored: Mapping[str, Sequence[DocumentRelation]],
) -> None:
    """Raise a :class:`ValueError` if one of the new *relations* leads back to *source*.

    *stored* are the relations of each document in the graph.  A new version or an annex
    can also lead back over several of them.
    """
    for kind in dict.fromkeys(relation.kind for relation in relations):
        seen: set[str] = set()
        ahead = [r.target for r in relations if r.kind == kind]
        while ahead:
            current = ahead.pop()
            if current == source:
                other = f"{{}} cannot have the relation {kind} with itself."
                raise ValueError(_CIRCLES.get(kind, other).format(source))
            if kind in _CIRCLES and current not in seen:
                seen.add(current)
                ahead += [r.target for r in stored.get(current, []) if r.kind == kind]


def _first_day(document: StoredDocument) -> str:
    return str(document.metadata.get("valid_from") or "")


def _last_day(document: StoredDocument) -> str:
    return str(document.metadata.get("valid_to") or "")
