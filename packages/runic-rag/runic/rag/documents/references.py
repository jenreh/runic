"""Finds references in English and German texts, without a model.

A text refers to parts of its own document, e.g. "see section 4.2", and to other
documents, e.g. "according to Contract B".  :func:`find_references` returns the first
kind and :func:`find_names` the second one.

Nothing here reads or writes the graph, and nothing is guessed.  A part that can belong
to another document is marked with ``elsewhere``.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING, Literal

from runic.rag.core.domain import DocumentName
from runic.rag.core.text import plain_name

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence

__all__ = [
    "Name",
    "Part",
    "PartKind",
    "Reference",
    "TitleIndex",
    "caption_number",
    "find_names",
    "find_references",
    "heading_number",
    "names_in",
    "with_titles",
]

type PartKind = Literal["section", "article", "paragraph", "annex", "table", "figure"]
# A part of a document, e.g. ("section", "4.2").  A paragraph is one with the sign §.
type Part = tuple[PartKind, str]

_QUOTE_LENGTH = 200

# ── Parts of a document ─────────────────────────────────────────────────────

_NUMBER = r"(?:[A-Z]\.?)?\d+(?:[.\-]\d+)*(?:[a-z](?!\w))?(?!\w)"
# The words of each kind.  A list such as "sections 1 and 2" needs a plural.
_ONE: dict[PartKind, str] = {
    "section": (
        r"(?:sub)?section|sec\.|chapter|clause|(?:unter)?abschnitts?|(?:unter)?kapitels?"
        r"|kap\.|ziffer|ziff\."
    ),
    "article": r"article|artikels?|art\.",
    "paragraph": r"§",
    "table": r"table|tabelle|tab\.",
    "figure": r"figure|fig\.|abbildung|abb\.|bild",
}
_MANY: dict[PartKind, str] = {
    "section": (
        r"(?:sub)?sections|chapters|clauses|(?:unter)?abschnitten?|(?:unter)?kapiteln"
        r"|ziffern"
    ),
    "article": r"articles|artikeln",
    "paragraph": r"§§",
    "table": r"tables|tabellen",
    "figure": r"figures|abbildungen|bildern?",
}
_AND = r"\s*(?:,|and|or|to|und|oder|bis|&|–|-)\s*"
_PARTS: dict[PartKind, re.Pattern[str]] = {
    kind: re.compile(
        rf"(?<!\w)(?:(?i:{_MANY[kind]})\s*(?P<many>{_NUMBER}(?:{_AND}{_NUMBER})*)"
        rf"|(?i:{_ONE[kind]})\s*(?P<one>{_NUMBER}))"
    )
    for kind in _ONE
}
_HEADINGS: list[tuple[PartKind, re.Pattern[str]]] = [
    (kind, re.compile(rf"\s*(?i:{_ONE[kind]})\s*({_NUMBER})"))
    for kind in ("section", "article", "paragraph")
]
_PLAIN_HEADING = re.compile(rf"\s*({_NUMBER})\.?(?:\s+\S|\s*$)")

# ── Names of documents ──────────────────────────────────────────────────────

# "Anlage 3" and "schedule 3" can also be a machine and a plan.
_CLEAR_ANNEX = r"annex|appendix|attachment|enclosure|exhibit|anhang(?:e?s)?|beilage"
_ANNEX = rf"{_CLEAR_ANNEX}|anlage|schedule"
_CONTRACT = (
    r"contract|agreement|amendment|addendum|specification|manual|handbook|policy"
    r"|guideline|nachtrag(?:e?s)?|\w*vertrag(?:e?s)?|\w*vereinbarung|\w*handbuch(?:e?s)?"
    r"|\w*anleitung|\w*richtlinie|\w*spezifikation"
)
_IDENTIFIER = (
    r"(?:(?:No|Nr)\.\s*)?(?P<{0}>[A-Z]{{0,4}}[\-/]?\d+(?:[.\-/]\w+)*|[A-Z]{{1,3}})"
    r"(?![\w]|[.\-/]\w)"
)
_ARTICLE = r"(?:(?i:the|der|die|das|dem|den|des)\s+)?"
_OF = r"\s+(?i:to|of|zu|zum|zur)\s+"


def _named(nouns: str, group: str) -> str:
    """Return the pattern of a noun with a letter or a number, e.g. "Contract B"."""
    # "Framework Agreement 12" has a further word before the noun.
    return (
        rf"(?P<{group}>(?:[A-Z][a-z]+\s+){{0,2}}(?i:{nouns}))\s+"
        + _IDENTIFIER.format(f"{group}_id")
    )


_SIGNAL = (
    r"(?<!\w)(?i:see(?:\s+also)?|refers?\s+to|referred\s+to\s+in|according\s+to"
    r"|in\s+accordance\s+with|together\s+with|as\s+per|pursuant\s+to|under|cf\."
    r"|(?:defined|described|specified|listed|given|agreed|set\s+out)\s+in"
    r"|siehe(?:\s+auch)?|vgl\.|gemäß|gemäss|gem\.|laut|lt\.|nach|entsprechend"
    r"|(?:beschrieben|geregelt|festgelegt|definiert|aufgeführt|vereinbart)\s+in)\s+"
)
_WEAK_SIGNAL = (
    r"(?<!\w)(?i:in|im|of|from|by|and|or|aus|von|vom|des|der|dem|und|oder|sowie)\s+"
)
_TO_CONTRACT = rf"(?:(?P<of>{_OF}{_ARTICLE}){_named(_CONTRACT, 'whole')})?"
_NAMES = [
    re.compile(
        rf"{_SIGNAL}{_ARTICLE}{_named(f'{_ANNEX}|{_CONTRACT}', 'noun')}{_TO_CONTRACT}"
    ),
    re.compile(
        rf"{_WEAK_SIGNAL}{_ARTICLE}{_named(f'{_CLEAR_ANNEX}|{_CONTRACT}', 'noun')}"
        rf"{_TO_CONTRACT}"
    ),
]
_BARE_NAME = _named(f"{_ANNEX}|{_CONTRACT}", "noun")
_SIGNAL_BEFORE = re.compile(rf"{_SIGNAL}{_ARTICLE}$")
_ANNEX_NAME = re.compile(rf"\s*(?i:{_ANNEX})\s+{_IDENTIFIER.format('id')}")
_GENITIVE = re.compile(r"(?i:(?<=vertrag)|(?<=handbuch)|(?<=anhang)|(?<=nachtrag))e?s$")
_STANDARD = (
    r"(?:(?:DIN|EN|ISO|IEC|VDE|VDI|VDMA|IEEE|ANSI|ASTM|ASME|NFPA|DVGW|BS|UL)[ /\-]?)+"
    r"\d+(?:[.\-:/]\w+)*"
)
_STANDARDS = re.compile(rf"(?<!\w)(?P<name>{_STANDARD})(?!\w)")

# ── What says that a part belongs to another document ───────────────────────

_OWN = (
    r"(?i:this|these|(?:the\s+)?present|dieser?|dieses|diesem|vorliegenden"
    rf"|{'|'.join([*_ONE.values(), *_MANY.values()])})(?!\w)"
)
# "§ 433 Abs. 1 Satz 2 BGB": a law has at least two capital letters.
_LAW = (
    r"(?:\s+(?i:abs|satz|nr|no|para|lit)\.?\s*\w+)*\s+[A-ZÄÖÜ][A-Za-zÄÖÜäöü]*[A-Z]"
    r"(?!\w)"
)
_AFTER = re.compile(
    rf"{_LAW}|\s+(?i:of|des|der|von|vom)\s+(?!{_OWN})\w"
    rf"|[\s,(]+(?:(?i:of|in|from|to|zu|zum|im|aus|des|der|von|vom)\s+)?{_ARTICLE}"
    rf"(?:{_BARE_NAME}|{_STANDARD})"
)
_BEFORE = re.compile(
    rf"(?:{_BARE_NAME}|{_STANDARD})[\s,(:]+(?:(?i:in|under|nach|in\s+the)\s+)?$"
    # "see the Pump Manual, section 4.2"
    rf"|{_SIGNAL}(?!(?i:also|auch)\s)(?!{_OWN})[^.;()\n]{{2,80}},\s*$"
)
_CONTEXT = 120

# ── Quotes ──────────────────────────────────────────────────────────────────

# A sentence does not end after a short word such as "vgl.", but after "Contract B.".
_SENTENCE_END = re.compile(
    r"(?<=\w{4}[.!?])\s+|(?:(?<=\w{4}\s[A-Z\d]\.)|(?<=\.\d\.))\s+(?=[A-ZÄÖÜ])|\n+"
)


@dataclass(frozen=True)
class Reference:
    """A place that names a part of a document, e.g. "see section 4.2".

    ``elsewhere`` says that the part belongs to another document.
    """

    kind: PartKind
    number: str
    quote: str
    elsewhere: bool = False


@dataclass(frozen=True)
class Name:
    """A place that names a document. See :class:`~runic.rag.core.domain.DocumentName`.

    ``part`` is set if the name can also be that of a part, e.g. of an own annex.
    """

    kind: Literal["name", "title", "standard"]
    name: str
    quote: str
    part: Part | None = None


@dataclass(frozen=True)
class _Found:
    name: Name
    start: int
    end: int


def heading_number(title: str) -> Part | None:
    """Return the number in a heading, or the letter of an annex."""
    if annex := _ANNEX_NAME.match(title):
        return "annex", annex["id"].casefold()
    for kind, pattern in _HEADINGS:
        if found := pattern.match(title):
            return kind, found[1]
    if found := _PLAIN_HEADING.match(title):
        return "section", found[1]
    return None


def caption_number(kind: str, caption: str) -> str | None:
    """Return the number of a table or a figure from its *caption*."""
    pattern = _PARTS.get(kind) if kind in ("table", "figure") else None
    found = pattern.match(caption.lstrip()) if pattern else None
    return found["one"] if found else None


def find_references(text: str) -> list[Reference]:
    """Return the places in *text* that name a section, a table or a figure."""
    found: list[tuple[int, Reference]] = []
    for kind, pattern in _PARTS.items():
        for match in pattern.finditer(text):
            start, end = match.span()
            elsewhere = bool(
                _AFTER.match(text, end)
                or _BEFORE.search(text[max(0, start - _CONTEXT) : start])
            )
            quote = _quote(text, start, end)
            found += [
                (start, Reference(kind, number, quote, elsewhere))
                for number in re.findall(_NUMBER, match["many"] or match["one"])
            ]
    return [reference for _, reference in sorted(found, key=lambda entry: entry[0])]


def find_names(
    text: str, titles: TitleIndex | None = None, *, own: str = ""
) -> list[Name]:
    """Return the places in *text* that name another document.

    *titles* holds those of all documents, also *own*, which is the title of this one.  If
    several names begin at one place, the longest one counts.  A name inside the own title
    does not count, e.g. "Contract B" in "Annex A to Contract B".
    """
    text = unicodedata.normalize("NFC", text)
    longest: dict[int, _Found] = {}
    by_title = titles.found_in(text) if titles else ()
    for found in (*_signalled(text), *_standards(text), *by_title):
        known = longest.get(found.start)
        if known is None or found.end > known.end:
            longest[found.start] = found
    itself = plain_name(own)
    names: list[Name] = []
    end_of_own = 0
    for start, found in sorted(longest.items()):
        if plain_name(found.name.name) == itself:
            end_of_own = found.end
        elif start >= end_of_own:
            names.append(found.name)
    return names


def names_in(
    texts: Mapping[str, str], *, without: Collection[Part] = ()
) -> list[DocumentName]:
    """Return the documents that the chunks *texts* name after a word such as "see".

    *without* holds the parts of the document itself.  If it has a section "Annex A",
    then "see Annex A" means this one.
    """
    return _joined(
        (chunk, name)
        for chunk, text in texts.items()
        for name in find_names(text)
        if name.part not in without
    )


def with_titles(
    names: Sequence[DocumentName],
    texts: Mapping[str, str],
    titles: TitleIndex,
    *,
    own: str,
) -> list[DocumentName]:
    """Return the *names* in a document after its chunks *texts* were read again.

    This adds the *titles* in them.  What the other chunks name stays.  *own* is the title
    of the document.
    """
    known = {(name.kind, name.name, chunk) for name in names for chunk in name.places}
    kept = (
        (chunk, Name(name.kind, name.name, quote))
        for name in names
        for chunk, quote in name.places.items()
        if chunk not in texts
    )
    read = (
        (chunk, name)
        for chunk, text in texts.items()
        for name in find_names(text, titles, own=own)
        if name.kind == "title" or (name.kind, name.name, chunk) in known
    )
    return _joined([*kept, *read])


def _joined(found: Iterable[tuple[str, Name]]) -> list[DocumentName]:
    """Return each name once, with the first quote of each chunk."""
    places: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for chunk, name in found:
        places[name.kind, name.name].setdefault(chunk, name.quote)
    return [
        DocumentName.model_validate({"kind": kind, "name": name, "places": quotes})
        for (kind, name), quotes in places.items()
    ]


# ── Each kind of name ───────────────────────────────────────────────────────


def _signalled(text: str) -> Iterator[_Found]:
    """Yield the names that stand after a word such as "see" or "of"."""
    for pattern in _NAMES:
        for match in pattern.finditer(text):
            start, end = match.start("noun"), match.end()
            name = _written(match["noun"], match["noun_id"])
            part = heading_number(name)
            if match["of"]:
                contract = _written(match["whole"], match["whole_id"])
                name = f"{name} {' '.join(match['of'].split())} {contract}"
                part = None
            quote = _quote(text, start, end)
            yield _Found(Name("name", name, quote, part), start, end)


def _written(noun: str, identifier: str) -> str:
    """Return a name as a title has it, e.g. "Vertrag B" for "Vertrags B"."""
    return f"{_GENITIVE.sub('', ' '.join(noun.split()))} {identifier}"


def _standards(text: str) -> Iterator[_Found]:
    for match in _STANDARDS.finditer(text):
        quote = _quote(text, *match.span())
        yield _Found(Name("standard", match["name"], quote), *match.span())


_WORD = re.compile(r"[^\W_]+")
_ANY_SIGN = frozenset(" \t\n\u00a0_-–—/\"'„“”‚‘’»«")


class TitleIndex:
    """The titles of all documents, to find them in many texts.

    Case does not count.  A title of one word needs a word such as "see" before it, except
    if it has letters and digits.
    """

    def __init__(self, titles: Iterable[str]) -> None:
        # Thousands of titles can begin with one word, so all words are the key.
        self._titles: dict[tuple[str, ...], list[str]] = defaultdict(list)
        self._lengths: dict[str, set[int]] = defaultdict(set)
        for title in dict.fromkeys(titles):
            name = unicodedata.normalize("NFC", title)
            if words := tuple(map(_folded, _WORD.findall(name))):
                self._titles[words].append(name)
                self._lengths[words[0]].add(len(words))

    def found_in(self, text: str) -> Iterator[_Found]:
        """Yield each place in *text* where one of the titles stands."""
        places = list(_WORD.finditer(text)) if self._titles else []
        words = [_folded(place[0]) for place in places]
        for position, word in enumerate(words):
            for length in self._lengths.get(word, ()):
                there = places[position : position + length]
                key = tuple(words[position : position + length])
                for title in self._titles.get(key, ()):
                    if _is_title(text, there, title):
                        start, end = there[0].start(), there[-1].end()
                        quote = _quote(text, start, end)
                        yield _Found(Name("title", title, quote), start, end)


def _folded(word: str) -> str:
    # A single letter such as the A of "Contract A" is not the word "a".
    return word if len(word) == 1 else word.casefold()


def _is_title(text: str, there: Sequence[re.Match[str]], title: str) -> bool:
    """Return whether the words *there* are *title*, and not a part of another name."""
    signs = {*title, *_ANY_SIGN}
    for one, other in pairwise(there):
        between = text[one.end() : other.start()]
        if "\n\n" in between or not signs.issuperset(between):
            return False
    start, end = there[0].start(), there[-1].end()
    # "Contract 1.1" is not "Contract 1", and a "sub-contract" is another one.
    if re.match(r"[.\-/_]\w", text[end:]) or re.search(r"\w[\-_]$", text[:start][-2:]):
        return False
    word = there[0][0]
    if len(there) > 1 or not (word.isalpha() or word.isdigit()):
        return True
    return bool(_SIGNAL_BEFORE.search(text[max(0, start - _CONTEXT) : start]))


def _quote(text: str, start: int, end: int) -> str:
    """Return the sentence around a place, or the words around it if it is long."""
    first = max((m.end() for m in _SENTENCE_END.finditer(text, 0, start)), default=0)
    after = _SENTENCE_END.search(text, end)
    last = after.start() if after else len(text)
    spare = max(0, _QUOTE_LENGTH - (end - start)) // 2
    if last - first > _QUOTE_LENGTH:
        if start - first > spare:
            first = _next_word(text, start - spare, start)
        last = min(last, end + spare)
        if last < len(text) and not text[last].isspace():
            last = max(end, text.rfind(" ", end, last))
    return text[first:last].strip()


def _next_word(text: str, first: int, start: int) -> int:
    space = text.find(" ", first, start)
    return start if space < 0 else space + 1
