"""Complete lists and counts from the graph.

A search returns the best passages, and a model that reads them forgets entries.
So code collects every thing of the chosen types, compares exact values and counts.
The model only chooses the lines that fit and joins two spellings of one thing.  Then
it reads the best passages for things that the graph does not have, and checks the
finished list.

If the question asks which documents fit, the model reads the best passages of every
document instead.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from runic.rag.concurrency import parallel_map
from runic.rag.domain import (
    Answer,
    ChunkHit,
    Citation,
    EntityHit,
    ListItem,
    QuestionPlan,
    RetrievalContext,
)
from runic.rag.facts import flat
from runic.rag.text import plain_name, rank_bm25

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from runic.rag.config import RagSettings
    from runic.rag.list_store import ListedThing
    from runic.rag.ontology_file import OntologyFile
    from runic.rag.ports import PassageSearch, QuestionReader, ThingStore

log = logging.getLogger(__name__)

__all__ = ["ListService", "same_value"]

_LINES_PER_CALL = 40
_PASSAGES_TO_CHECK = 30
_DOCUMENTS_PER_CALL = 4
_PASSAGES_PER_SEARCH = 2
_THINGS_PER_DOCUMENT = 5
_SHOWN_VALUES = 3
_QUOTE_LENGTH = 160
_MAX_LINKS = 4
_MAX_VALUES = 2
_MIN_SEARCHED_NAME = 4
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


@dataclass
class _Line:
    """A thing on the way into the list."""

    thing: ListedThing
    documents: set[str]
    links: list[str] = field(default_factory=list)
    values: list[str] = field(default_factory=list)
    passage: ChunkHit | None = None
    text: str = ""

    def place(self) -> tuple[str, int, int]:
        """Return where the thing stands, to sort by reading order."""
        if self.passage is None:
            return "", 0, 0
        at = self.passage.text.find(self.thing.name)
        return self.passage.source, self.passage.seq, at


class ListService:
    """Answers a question with every thing that fits.

    Parameters
    ----------
    store:
        The reads of whole groups of things and of passages.
    reader:
        The model that chooses and joins lines.
    spec:
        The ontology file with the types and the units of the attributes.
    passages:
        Finds passages for things that the graph does not have.
    settings:
        ``max_listed`` is the number of things that the model reads at most.
    """

    def __init__(
        self,
        store: ThingStore,
        reader: QuestionReader,
        spec: OntologyFile,
        passages: PassageSearch | None,
        settings: RagSettings,
    ) -> None:
        self._store = store
        self._reader = reader
        self._spec = spec
        self._passages = passages
        self._settings = settings
        # Two types can have an attribute with the same name and different units.
        shared = spec.metadata_for("thing")
        self._units = {
            (t.name, a.name): a.unit or ""
            for t in spec.usable_types()
            for a in [*spec.attributes_of(t.name), *shared]
        }
        self._fields = list(dict.fromkeys(name for _, name in self._units))

    def plan(self, question: str) -> QuestionPlan:
        """Let the model say what kind of question this is."""
        titles = sorted(set(self._store.document_names().values()))
        each = self._store.describes_one_thing_each()
        return self._reader.plan(
            question,
            documents=titles,
            main_type=self._spec.main_type() or "" if each else "",
        )

    def facts_around(self, question: str, plan: QuestionPlan) -> RetrievalContext:
        """Follow the relations of *plan* from the things that *question* names.

        The relations that fit the question best come first.
        """
        named = self._named_things(question)
        relations = self._store.relations_along(
            [hit.canonical_key for hit in named],
            plan.relations,
            max_hops=self._settings.max_hops,
        )
        texts = {
            str(n): f"{r.source_name} {r.rel_type} {r.target_name} {r.target_value} "
            f"{r.description}"
            for n, r in enumerate(relations)
        }
        ranked = rank_bm25(texts, " ".join([question, *plan.words]))
        order = dict.fromkeys([*ranked, *texts])
        return RetrievalContext(
            query=question,
            entities=named,
            relations=[relations[int(n)] for n in order],
        )

    def _named_things(self, question: str) -> list[EntityHit]:
        """Return the things that *question* names, with their values."""
        return [
            EntityHit(
                canonical_key=thing.key,
                name=thing.name,
                type=thing.type,
                description="",
                score=1.0,
                attributes=self._shown_values(thing),
            )
            for thing in self._store.things_named_in(question, fields=self._fields)
        ]

    def _shown_values(self, thing: ListedThing) -> dict[str, str]:
        """Return the values of *thing* as text with their units."""
        return {
            name: f"{_shown(value)} {self._units.get((thing.type, name), '')}".strip()
            for name, value in thing.values.items()
        }

    def answer(
        self, question: str, plan: QuestionPlan, only: Mapping[str, Any] | None = None
    ) -> Answer | None:
        """Return the list for *question*, or None if nothing in the graph fits."""
        if plan.wants_documents:
            return self._fitting_documents(question, plan, only)
        titles = self._store.document_names()
        lines = self._collect(question, plan, only, titles)
        chosen = self._choose(question, lines)
        found = self._join(question, plan, chosen, titles) if chosen else []
        shown = [line.passage for line in chosen if line.passage is not None]
        if plan.at_least == 1:
            more, passages = self._add_missing(question, plan, only, found)
            found, shown = [*found, *more], [*shown, *passages]
        log.debug(
            "List: %d things, %d chosen, %d items", len(lines), len(chosen), len(found)
        )
        if not found:
            return None
        doubtful = self._doubtful(question, found)
        return _to_answer(
            question,
            [item for n, item in enumerate(found) if n not in doubtful],
            shown,
            doubtful=[found[n] for n in sorted(doubtful)],
        )

    # ── Documents that fit ──────────────────────────────────────────────────

    def _fitting_documents(
        self,
        question: str,
        plan: QuestionPlan,
        only: Mapping[str, Any] | None,
    ) -> Answer | None:
        """Let the model read the best passages of every document."""
        titles = {
            source: title
            for source, title in self._store.document_names(only).items()
            if not plan.about or title in plan.about
        }
        words = " ".join(plan.words)
        passages = self._best_passages([question, words], only, list(titles))
        things = self._best_things(" ".join([question, words]), plan, only)
        sources = [s for s in titles if s in passages or s in things]
        if len(sources) < len(titles):
            log.warning(
                "The model reads %d of %d documents for a list",
                len(sources),
                len(titles),
            )
        blocks = [
            "\n".join(
                [
                    titles[source],
                    *things.get(source, []),
                    *(f"\n{c.section}\n{c.text}" for c in passages.get(source, [])),
                ]
            )
            for source in sources
        ]
        starts = range(0, len(blocks), _DOCUMENTS_PER_CALL)
        answers = parallel_map(
            lambda n: self._reader.fitting(
                question, blocks[n : n + _DOCUMENTS_PER_CALL]
            ),
            starts,
            max_workers=self._settings.concurrency,
        )
        fitting = [
            sources[start + n]
            for start, numbers in zip(starts, answers, strict=True)
            for n in sorted(numbers)
        ]
        items = [ListItem(name=titles[s], documents=[titles[s]]) for s in fitting]
        shown = [chunk for s in fitting for chunk in passages.get(s, [])[:1]]
        return _to_answer(question, items, shown) if items else None

    def _best_passages(
        self,
        searches: Sequence[str],
        only: Mapping[str, Any] | None,
        sources: Sequence[str],
    ) -> dict[str, list[ChunkHit]]:
        """Return the best passages of each document for all *searches*.

        A search returns a fixed number of passages, so a document without a hit
        gets a search of its own, up to ``max_listed`` documents.
        """
        if self._passages is None:
            return {}
        limit = self._settings.max_listed
        best: dict[str, dict[str, ChunkHit]] = {}
        searches = list(filter(None, searches))
        for text in searches:
            found = self._passages.retrieve(text, top_k=limit, only=only)
            taken: Counter[str] = Counter()
            for hit in found.chunks:
                taken[hit.source] += 1
                if taken[hit.source] <= _PASSAGES_PER_SEARCH:
                    best.setdefault(hit.source, {})[hit.id] = hit
        found_in = sum(source in best for source in sources)
        for source in [s for s in sources if s not in best][: max(0, limit - found_in)]:
            found = self._passages.retrieve(
                " ".join(searches),
                top_k=_PASSAGES_PER_SEARCH,
                only={**(only or {}), "source": source},
            )
            if found.chunks:
                best[source] = {hit.id: hit for hit in found.chunks}
        return {source: list(hits.values()) for source, hits in best.items()}

    def _best_things(
        self, text: str, plan: QuestionPlan, only: Mapping[str, Any] | None
    ) -> dict[str, list[str]]:
        """Return a line for the things of each document that fit *text* best."""
        types = self._with_subtypes(plan.types)
        places = [
            (place.source, f"- {thing.name} ({thing.type}): {place.quote[:140]}")
            for thing in self._store.things_of_types(types, only=only)
            for place in thing.places
        ]
        lines: dict[str, list[str]] = {}
        ranked = rank_bm25({str(n): line for n, (_, line) in enumerate(places)}, text)
        for source, line in (places[int(n)] for n in ranked):
            if len(lines.setdefault(source, [])) < _THINGS_PER_DOCUMENT:
                lines[source].append(line)
        return lines

    # ── Collecting, done by code ────────────────────────────────────────────

    def _collect(
        self,
        question: str,
        plan: QuestionPlan,
        only: Mapping[str, Any] | None,
        titles: dict[str, str],
    ) -> list[_Line]:
        """Return a line for every thing of the chosen types, in reading order."""
        types = self._with_subtypes(plan.types)
        about = {source for source, title in titles.items() if title in plan.about}
        things = self._store.things_of_types(types, fields=self._fields, only=only)
        lines = {
            thing.key: _Line(thing, {place.source for place in thing.places})
            for thing in things
            if not about or about & {place.source for place in thing.places}
        }
        tied = self._add_links(question, lines, titles)
        self._add_values(question, plan, types, lines)
        lines = self._with_value(plan.value, lines)
        lines = {key: line for key, line in lines.items() if key in tied} or lines
        lines = self._limited(question, plan, lines)
        if plan.at_least > 1:
            self._search_names(lines, only)
        if about:
            for line in lines.values():
                line.documents &= about
        self._write_lines(list(lines.values()), about, titles)
        return sorted(lines.values(), key=_Line.place)

    def _with_subtypes(self, types: Sequence[str]) -> list[str]:
        return [
            t.name
            for t in self._spec.usable_types()
            if set(self._spec.labels_of(t.name)) & set(types)
        ]

    def _add_links(
        self, question: str, lines: dict[str, _Line], titles: dict[str, str]
    ) -> set[str]:
        """Note the relations to things that the question names.

        What a whole document describes does not count, because most things in the
        document are linked to it.  Returns the things that belong to a named main
        thing.  A document about many things does not say which parts belong to one
        of them, but the relations do.
        """
        described = set(map(plain_name, titles.values()))
        named = {
            thing.canonical_key: thing
            for thing in self._named_things(question)
            if plain_name(thing.name) not in described
        }
        main = {k for k, t in named.items() if t.type == self._spec.main_type()}
        tied: set[str] = set()
        for key, relation, other in self._store.links_to(list(named)):
            if key in lines and key not in named:
                lines[key].links.append(f"{relation} {named[other].name}")
                tied |= {key} if other in main else set()
        return tied

    def _add_values(
        self,
        question: str,
        plan: QuestionPlan,
        types: list[str],
        lines: dict[str, _Line],
    ) -> None:
        """Note the linked values that fit the question best, e.g. a capacity.

        A value that the question names comes before all others.
        """
        if "value" not in self._fields:
            return
        rows = [r for r in self._store.values_of_types(types) if r[0] in lines]
        names = {str(n): name for n, (_, name, _) in enumerate(rows)}
        ranked = [
            *rank_bm25(names, question),
            *rank_bm25(names, " ".join(plan.words)),
        ]
        if plan.value:
            exact = [n for n, row in enumerate(rows) if same_value(row[2], plan.value)]
            asked = dict.fromkeys(map(str, exact))
            ranked = [*(n for n in ranked if n in asked), *asked, *ranked]
        for position in dict.fromkeys(ranked):
            key, name, value = rows[int(position)]
            if len(lines[key].values) < _MAX_VALUES:
                lines[key].values.append(f"{name} = {value[:60]}")

    def _with_value(self, wanted: str, lines: dict[str, _Line]) -> dict[str, _Line]:
        """Keep the things with the exact value; keep all if none has it."""
        if not wanted:
            return lines
        exact = {
            key: line
            for key, line in lines.items()
            if any(
                same_value(value, wanted)
                for value in [
                    *self._shown_values(line.thing).values(),
                    *(text.rpartition(" = ")[2] for text in line.values),
                ]
            )
        }
        return exact or lines

    def _limited(
        self, question: str, plan: QuestionPlan, lines: dict[str, _Line]
    ) -> dict[str, _Line]:
        """Keep the best things if there are more than the model can read."""
        limit = self._settings.max_listed
        if len(lines) <= limit:
            return lines
        texts = {
            key: " ".join(
                [
                    line.thing.name,
                    *self._shown_values(line.thing).values(),
                    *line.values,
                    *(place.quote for place in line.thing.places[:1]),
                ]
            )
            for key, line in lines.items()
        }
        linked = [key for key, line in lines.items() if line.links]
        ranked = rank_bm25(texts, " ".join([question, *plan.words]))
        log.warning("The model reads %d of %d things for a list", limit, len(lines))
        return {
            k: lines[k] for k in [*dict.fromkeys([*linked, *ranked, *lines])][:limit]
        }

    def _search_names(
        self, lines: dict[str, _Line], only: Mapping[str, Any] | None
    ) -> None:
        """Add the documents whose text has the name although no thing was read."""
        texts = self._store.document_texts(only)
        for line in lines.values():
            if len(line.thing.name.strip()) < _MIN_SEARCHED_NAME:
                continue
            name = _name_pattern(line.thing.name)
            line.documents |= {s for s, text in texts.items() if name.search(text)}

    def _write_lines(
        self, lines: list[_Line], about: set[str], titles: dict[str, str]
    ) -> None:
        """Write what the model reads about each thing."""
        first = [
            next(
                (p for p in line.thing.places if not about or p.source in about),
                None,
            )
            for line in lines
        ]
        ids = list(dict.fromkeys(place.passage for place in first if place))
        passages = {hit.id: hit for hit in self._store.get_passages(ids)}
        for line, place in zip(lines, first, strict=True):
            line.passage = passages.get(place.passage) if place else None
            named = sorted({titles.get(source, source) for source in line.documents})
            values = self._shown_values(line.thing).items()
            parts = [
                f"{line.thing.name} ({line.thing.type})",
                f"in: {'; '.join(named)}" if named else "",
                *(f"{name} = {value[:100]}" for name, value in values),
                *_position_in(line.passage, line.thing.name),
                *line.links[:_MAX_LINKS],
                *line.values,
                place.quote[:140] if place else "",
            ]
            line.text = " | ".join(" ".join(p.split()) for p in parts if p)

    # ── Choosing and joining, done by the model ─────────────────────────────

    def _choose(self, question: str, lines: list[_Line]) -> list[_Line]:
        """Let the model choose twice, the second time in reverse order.

        A model overlooks lines in a long text, but seldom the same ones.
        """
        parts = [
            order
            for start in range(0, len(lines), _LINES_PER_CALL)
            for part in [lines[start : start + _LINES_PER_CALL]]
            for order in (part, part[::-1])
        ]
        answers = parallel_map(
            lambda part: self._reader.choose(question, [line.text for line in part]),
            parts,
            max_workers=self._settings.concurrency,
        )
        chosen = {
            id(part[n])
            for part, numbers in zip(parts, answers, strict=True)
            for n in numbers
        }
        return [line for line in lines if id(line) in chosen]

    def _join(
        self,
        question: str,
        plan: QuestionPlan,
        lines: list[_Line],
        titles: dict[str, str],
    ) -> list[ListItem]:
        """Return the items of the list, in the order of the first line of each."""
        groups = self._reader.group(question, [line.text for line in lines])
        used = {n for group in groups for n in group.lines}
        rows = [(min(g.lines), g.name, g.lines) for g in groups if g.name]
        rows += [(n, "", [n]) for n in range(len(lines)) if n not in used]
        items: list[ListItem] = []
        for _, name, numbers in sorted(rows, key=lambda row: row[0]):
            members = [lines[n] for n in numbers]
            sources = set().union(*(line.documents for line in members))
            if len(sources) >= plan.at_least or not (sources or plan.at_least > 1):
                items.append(
                    ListItem(
                        name=_checked_name(name, members),
                        documents=sorted({titles.get(s, s) for s in sources}),
                        values={
                            field: value
                            for line in reversed(members)
                            for field, value in self._shown_values(line.thing).items()
                        },
                        quote=next(
                            (p.quote for m in members for p in m.thing.places), ""
                        )[:_QUOTE_LENGTH],
                    )
                )
        return items

    def _add_missing(
        self,
        question: str,
        plan: QuestionPlan,
        only: Mapping[str, Any] | None,
        found: list[ListItem],
    ) -> tuple[list[ListItem], list[ChunkHit]]:
        """Return what only the passages have. A name that none of them has is wrong."""
        if self._passages is None:
            return [], []
        hits = self._passages.retrieve(question, top_k=_PASSAGES_TO_CHECK, only=only)
        chunks = [c for c in hits.chunks if not plan.about or c.title in plan.about]
        names = self._reader.missing(
            question,
            [item.name for item in found],
            [f"{c.title}, {c.section}: {c.text}" for c in chunks],
        )
        known = {flat(item.name) for item in found}
        items: list[ListItem] = []
        shown: list[ChunkHit] = []
        for name in names:
            holders = [c for c in chunks if flat(name) and flat(name) in flat(c.text)]
            if holders and flat(name) not in known:
                known.add(flat(name))
                documents = sorted({c.title or c.source for c in holders})
                quote = next(
                    (t for t in holders[0].text.splitlines() if flat(name) in flat(t)),
                    "",
                )
                items.append(
                    ListItem(
                        name=name.strip(),
                        documents=documents,
                        quote=quote.strip()[:_QUOTE_LENGTH],
                    )
                )
                shown += holders[:1]
        return items, shown

    def _doubtful(self, question: str, found: list[ListItem]) -> set[int]:
        """Return the positions of the items that probably do not belong to the list.

        The model checks the list in both orders, and both answers must agree,
        because a single answer often names an entry that is right.
        """
        rows = [f"{_row(item)} | {item.quote}".rstrip(" |") for item in found]
        first, second = parallel_map(
            lambda lines: self._reader.misfits(question, lines),
            [rows, rows[::-1]],
            max_workers=self._settings.concurrency,
        )
        both = set(first) & {len(rows) - 1 - n for n in second}
        return both if len(both) < len(rows) else set()


def _to_answer(
    question: str,
    items: list[ListItem],
    shown: list[ChunkHit],
    *,
    doubtful: Sequence[ListItem] = (),
) -> Answer:
    """Write the list. The number is the length of the list, so it always fits."""
    rows = [f"- {_row(item)}" for item in items]
    if doubtful:
        rows += ["", "Not certain:", *(f"- {_row(item)}" for item in doubtful)]
    chunks = list({chunk.id: chunk for chunk in shown}.values())
    return Answer(
        text="\n".join([str(len(items)), "", *rows]),
        items=items,
        doubtful=list(doubtful),
        citations=[
            Citation(chunk_id=c.id, source=c.source, text=c.text) for c in chunks
        ],
        context=RetrievalContext(query=question, chunks=chunks),
    )


def _row(item: ListItem) -> str:
    """Return one line with the name, the first values and the documents."""
    values = [
        f"{name} = {value[:100]}"
        for name, value in item.values.items()
        if flat(value) not in flat(item.name)
    ][:_SHOWN_VALUES]
    documents = [title for title in item.documents if title != item.name]
    return (
        item.name
        + (f": {', '.join(values)}" if values else "")
        + (f" ({', '.join(documents)})" if documents else "")
    )


def _checked_name(name: str, lines: list[_Line]) -> str:
    """Return *name* if a line has it; a model may use a name that it knows."""
    if flat(name) and any(flat(name) in flat(line.text) for line in lines):
        return name
    return lines[0].thing.name


def _position_in(passage: ChunkHit | None, name: str) -> list[str]:
    """Return the section of a thing and the sentence that introduces its list."""
    if passage is None:
        return []
    before = passage.text[: max(0, passage.text.find(name))].splitlines()
    leads = [line.strip() for line in before if line.strip().endswith(":")]
    return [
        f"section: {passage.section[-90:]}" if passage.section else "",
        f"introduced by: {leads[-1][-160:]}" if leads else "",
    ]


def _name_pattern(name: str) -> re.Pattern[str]:
    """Return a pattern for *name* in a text.

    A name with a long number is found by the number, e.g. ``60068-2-64``.
    """
    number = re.search(r"\d{4,}(?:[-./]\d+)*", name)
    core = number[0] if number else name.strip(" -•")
    words = r"[\s\u00a0-]*".join(map(re.escape, core.split()))
    return re.compile(rf"(?<!\w){words}(?!\w|[-.]\d)", re.IGNORECASE)


def _shown(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def same_value(value: str, wanted: str) -> bool:
    """Whether *value* has the number and unit of *wanted*.

    A number in brackets is a range and does not count, e.g. in
    ``5,0 (1,0~6,2) kW``.
    """
    numbers, words = _parts(re.sub(r"\([^()]*\d[^()]*\)", "", value))
    asked, asked_words = _parts(wanted)
    return bool(asked) and asked[0] in numbers and asked_words <= words


def _parts(text: str) -> tuple[list[float], set[str]]:
    """Return the numbers of *text*, and its other words, e.g. the unit."""
    numbers = [float(n.replace(",", ".")) for n in _NUMBER.findall(text)]
    words = {w.strip(".,;:~-") for w in _NUMBER.sub("", text).lower().split()}
    return numbers, words - {""}
