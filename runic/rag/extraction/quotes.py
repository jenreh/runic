"""Find the words of a text that a model quoted almost exactly.

A quote proves a fact, so only words of the text are stored.  Models often join
two parts of a sentence with "..." or correct a misspelled word.  Such a quote
still names its place, and :func:`find_quote` returns the text that stands there.
A quote that may say something else is not found.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from runic.rag.core.text import flat

__all__ = ["SECTION_LABEL", "find_quote"]

SECTION_LABEL = "Section: "
"""Stands before the headings that a model reads, and is not part of the text."""

_GAP = re.compile(r"\[?(?:\.{3,}|\u2026)\]?")
# The text between two parts belongs to the quote, so they must be close.
_MAX_LENGTH = 300
# Only longer words may be spelled differently: "ein" and "kein" are two words.
_MIN_LETTERS = 5
_ALIKE = 0.8


def find_quote(quote: str, text: str) -> str | None:
    """Return *quote* with the words of *text*, or None if it is not in there.

    A quote that differs only in case, signs and spaces stays as it is.
    """
    if flat(quote) in flat(text):
        return quote if flat(quote) or not quote else None
    quote = quote.removeprefix(SECTION_LABEL)
    return _joined(_GAP.split(quote), text) or _misspelled(quote, text)


def _joined(parts: list[str], text: str) -> str | None:
    """Return the text from the first to the last of the *parts*, in this order."""
    letters = [(letter, at) for at, sign in enumerate(text) for letter in flat(sign)]
    plain = "".join(letter for letter, _ in letters)
    wanted = [part for part in map(flat, parts) if part]
    if not wanted:
        return None
    for start in re.finditer(re.escape(wanted[0]), plain):
        end = start.end()
        for part in wanted[1:]:
            found = plain.find(part, end)
            if found < 0:
                return None
            end = found + len(part)
        first, last = letters[start.start()][1], letters[end - 1][1]
        if last - first < _MAX_LENGTH:
            return text[first : last + 1]
    return None


def _misspelled(quote: str, text: str) -> str | None:
    """Return the words of *text* that differ from *quote* only in their spelling."""
    asked = [word for word in map(flat, quote.split()) if word]
    words = [m for m in re.finditer(r"\S+", text) if flat(m[0])]
    if not asked:
        return None
    for start in range(len(words) - len(asked) + 1):
        found = words[start : start + len(asked)]
        if all(_same_word(a, flat(b[0])) for a, b in zip(asked, found, strict=True)):
            return text[found[0].start() : found[-1].end()].rstrip(".,;:")
    return None


def _same_word(first: str, second: str) -> bool:
    """Return whether two words are one word in two spellings.

    Another number is another value.  Another first letter often turns a word
    around, such as "effective" and "ineffective".
    """
    if first == second:
        return True
    return (
        min(len(first), len(second)) >= _MIN_LETTERS
        and first[0] == second[0]
        and not re.search(r"\d", first + second)
        and SequenceMatcher(None, first, second, autojunk=False).ratio() >= _ALIKE
    )
