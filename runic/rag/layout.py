"""Rules that turn the layout of a file into blocks, the same for every reader.

A reader only says what it found.  Here it is decided what is text of the document,
what is a heading and which chapter a paragraph belongs to.  So another reader
needs no rules of its own, and every document becomes the same kind of graph.
"""

from __future__ import annotations

import re
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING

from runic.rag.content import HEADING_NUMBER
from runic.rag.domain import Block, LayoutItem, ParsedDocument

if TYPE_CHECKING:
    from runic.rag.domain import DocumentLayout

__all__ = ["parsed_document"]

_TITLE_LEVEL = 0
_BULLETS = tuple("•·・‣▪●-–*")
_SENTENCE_ENDS = (".", "。")
# A title, a tab or a row of dots, and the page number.
_CONTENTS_LINE = re.compile(r"(.*?\S)\s*(?:\t|\.{5,}|(?: \.){5,})\s*\d+$")
_LEADING_NUMBER = re.compile(r"^[\d.\s]+")
_RUNNING = frozenset({"page_header", "page_footer"})
# Spaces inside a line.  Those at its start show the depth of a list or of code.
_SPACES = re.compile(r"(?<=\S)[^\S\n\t]+")
# Manuals print these above a warning.  They are not the title of a section.
_SIGNAL_WORDS = frozenset(
    {
        "ACHTUNG",
        "CAUTION",
        "DANGER",
        "GEFAHR",
        "HINWEIS",
        "IMPORTANT",
        "NOTE",
        "NOTICE",
        "VORSICHT",
        "WARNING",
        "WARNUNG",
        "WICHTIG",
    }
)
_NUMBER = r"\s*[A-Z]?\d+(?:[.-]\d+)*(?P<sign>\s*[:.–—-])?\s+\S"
_CAPTIONS = {
    "table": re.compile(rf"(?:Table|Tabelle|Tab\.){_NUMBER}"),
    "figure": re.compile(rf"(?:Figure|Fig\.|Abbildung|Abb\.|Bild){_NUMBER}"),
}
_LONGEST_CAPTION = 200
# Where a caption stands most often: above a table and below a figure.
_BESIDE = {"table": (-1, 1), "figure": (1, -1)}


def parsed_document(
    layout: DocumentLayout, *, source: str, title: str = ""
) -> ParsedDocument:
    """Return *layout* as a document whose blocks know their section and page.

    Without *title* the first title in the file names the document, or the name of
    the file if there is none.
    """
    blocks = _Blocks()
    items = [item for item in layout.items if item.role not in _RUNNING]
    for item in _with_captions(_without_contents(items)):
        blocks.add(item)
    return ParsedDocument(
        source=source,
        title=title or blocks.title or Path(source).stem or source,
        blocks=blocks.finish(),
        language=layout.language,
        media_type=layout.media_type,
    )


class _Blocks:
    """Collects the text of each section and page, and each table, as a block."""

    def __init__(self) -> None:
        self.title = ""
        self._blocks: list[Block] = []
        self._path: dict[int, str] = {}
        self._levels = _Levels()
        self._open: list[LayoutItem] = []

    def add(self, item: LayoutItem) -> None:
        """Add the text or the table of *item*, with its caption before it."""
        if item.caption:
            self._write(item.model_copy(update={"text": item.caption}))
        if item.role == "table":
            self._add_table(item)
        elif item.role != "figure":
            self._add_text(item.model_copy(update={"text": _clean(item.text)}))

    def finish(self) -> list[Block]:
        """Return all blocks in reading order."""
        self._close()
        return self._blocks

    def _add_text(self, item: LayoutItem) -> None:
        if not item.text:
            return
        if _is_heading(item):
            self._close()
            self._enter(item)
        self._write(item)

    def _add_table(self, item: LayoutItem) -> None:
        rows = [" | ".join(" ".join(cell.split()) for cell in row) for row in item.rows]
        if rows:
            self._close()
            self._append("\n".join(rows), item.page, kind="table")

    def _enter(self, heading: LayoutItem) -> None:
        """Begin the section of *heading*, which ends those of its level and below."""
        name = " ".join(heading.text.split())
        if heading.role == "title":
            level = _TITLE_LEVEL
            self._levels = _Levels()
            self.title = self.title or name
        else:
            level = self._levels.of(name, heading.level)
        self._path = {n: text for n, text in self._path.items() if n < level}
        self._path[level] = name

    def _write(self, item: LayoutItem) -> None:
        if self._open and self._open[-1].page != item.page:
            self._close()
        self._open.append(item)

    def _close(self) -> None:
        """Turn the text since the last block into a block."""
        if not self._open:
            return
        text = self._open[0].text
        for above, item in zip(self._open, self._open[1:], strict=False):
            both_in_list = above.role == item.role == "list"
            text += ("\n" if both_in_list else "\n\n") + item.text
        self._append(text, self._open[0].page)
        self._open = []

    def _append(self, text: str, page: int | None, *, kind: str = "text") -> None:
        headings = tuple(self._path[level] for level in sorted(self._path))
        self._blocks.append(Block(text=text, headings=headings, page=page, kind=kind))


class _Levels:
    """Finds the level of a heading that a reader gives without one."""

    def __init__(self) -> None:
        self._depth = 0
        self._chapter = 0

    def of(self, text: str, level: int | None) -> int:
        """Return *level*, or the one that the number in *text* shows.

        A heading without both stands below the last heading that has a level.
        """
        if level is not None:
            self._depth = level
        elif number := HEADING_NUMBER.match(text):
            parts = [int(part) for part in number[1].split(".")]
            # A step "1" or a model "33" inside chapter 12 starts no chapter.
            follows = not self._chapter or 0 <= parts[0] - self._chapter <= 2
            if len(parts) == 1 and not follows:
                return self._depth + 1
            self._chapter, self._depth = parts[0], len(parts)
        else:
            return self._depth + 1
        return self._depth


def _clean(text: str) -> str:
    return _SPACES.sub(" ", text.replace("\ufeff", "")).rstrip().strip("\n")


def _without_contents(items: list[LayoutItem]) -> list[LayoutItem]:
    """Leave out the table of contents, in which most lines name a heading.

    A list of data such as "Weight ..... 12" looks the same, but must stay.
    """
    headings = {_key(i.text) for i in items if i.role in {"title", "heading"}}
    kept: list[LayoutItem] = []
    for looks_like_contents, group in groupby(items, key=_looks_like_contents):
        run = list(group)
        lines = [line for item in run for line in item.text.splitlines()]
        known = [_key(_CONTENTS_LINE.sub(r"\1", line)) in headings for line in lines]
        if not (looks_like_contents and sum(known) * 2 >= len(known)):
            kept += run
    return kept


def _looks_like_contents(item: LayoutItem) -> bool:
    lines = item.text.strip().splitlines()
    return bool(lines) and all(_CONTENTS_LINE.match(line.rstrip()) for line in lines)


def _key(title: str) -> str:
    """Return *title* without its number, spaces and case, to compare it."""
    return "".join(_LEADING_NUMBER.sub("", title).split()).casefold()


def _is_heading(item: LayoutItem) -> bool:
    if item.role == "title":
        return True
    if item.role != "heading" or item.text.rstrip(":!").upper() in _SIGNAL_WORDS:
        return False
    # On a page a reader recognizes a heading by its look, and takes a sentence in
    # bold for one.  In a file without pages the author marked the heading.
    recognized = item.level is None or item.page is not None
    is_sentence = item.text.startswith(_BULLETS) or item.text.endswith(_SENTENCE_ENDS)
    return not (recognized and is_sentence)


def _with_captions(items: list[LayoutItem]) -> list[LayoutItem]:
    """Move a caption beside a table or a figure into the item that it describes."""
    result: list[LayoutItem | None] = list(items)
    for index, item in enumerate(items):
        if item.role not in _BESIDE or item.caption:
            continue
        for beside in (index + step for step in _BESIDE[item.role]):
            line = result[beside] if 0 <= beside < len(result) else None
            if line is not None and _is_caption(line, item.role):
                result[index] = item.model_copy(update={"caption": _clean(line.text)})
                result[beside] = None
                break
    return [item for item in result if item is not None]


def _is_caption(line: LayoutItem, kind: str) -> bool:
    if line.role == "caption":
        return bool(line.text.strip())
    text = line.text.strip()
    if line.role != "paragraph" or "\n" in text or len(text) > _LONGEST_CAPTION:
        return False
    match = _CAPTIONS[kind].match(text)
    # "Table 1 shows the pressures." is a sentence about the table.
    if match is None:
        return False
    return match["sign"] is not None or not text.endswith(_SENTENCE_ENDS)
