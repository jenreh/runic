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

from runic.rag.core.domain import Block, LayoutItem, ParsedDocument
from runic.rag.documents.content import HEADING_NUMBER

if TYPE_CHECKING:
    from runic.rag.core.domain import Box, DocumentLayout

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
    items = _with_whole_lists(_with_captions(_without_contents(items)))
    for item in _with_continued_tables(items):
        blocks.add(item)
    return ParsedDocument(
        source=source,
        title=title or blocks.title or Path(source).stem or source,
        blocks=blocks.blocks,
        language=layout.language,
        media_type=layout.media_type,
    )


class _Blocks:
    """Turns each item into a block that knows its section."""

    def __init__(self) -> None:
        self.title = ""
        self.blocks: list[Block] = []
        self._path: dict[int, str] = {}
        self._levels = _Levels()

    def add(self, item: LayoutItem) -> None:
        """Add *item* as a block, unless it is empty."""
        if item.role == "table":
            rows = [" | ".join(map(_one_line, row)) for row in item.rows]
            if rows or item.caption:
                self._append(item, "table", "\n".join(rows))
        elif item.role == "figure":
            self._append(item, "figure", "")
        elif text := _clean(item.text):
            item = item.model_copy(update={"text": text})
            if _is_heading(item):
                self._append(item, "heading", self._enter(item))
            else:
                self._append(item, "text", text)

    def _enter(self, heading: LayoutItem) -> str:
        """Begin the section of *heading*, which ends those of its level and below."""
        name = _one_line(heading.text)
        if heading.role == "title":
            level = _TITLE_LEVEL
            self._levels = _Levels()
            self.title = self.title or name
        else:
            level = self._levels.of(name, heading.level)
        self._path = {n: text for n, text in self._path.items() if n < level}
        self._path[level] = name
        return name

    def _append(self, item: LayoutItem, kind: str, text: str) -> None:
        self.blocks.append(
            Block(
                text=text,
                headings=tuple(self._path[level] for level in sorted(self._path)),
                page=item.page,
                kind=kind,
                caption=_one_line(item.caption),
                # Without a known header the first row names the columns most often.
                header_lines=max(1, item.header_rows),
                bbox=item.bbox,
                description=item.description,
                described_by=item.described_by
                or ("reader" if item.description else None),
                image=item.image,
                image_type=item.image_type,
            )
        )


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


def _one_line(text: str) -> str:
    return " ".join(text.split())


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


def _with_whole_lists(items: list[LayoutItem]) -> list[LayoutItem]:
    """Join the items of a list on one page, because one alone often says little."""
    result: list[LayoutItem] = []
    for (role, _), group in groupby(items, key=lambda item: (item.role, item.page)):
        run = list(group)
        if role == "list":
            lines = [text for item in run if (text := _clean(item.text))]
            joined = {"text": "\n".join(lines), "bbox": _around(run)}
            run = [run[0].model_copy(update=joined)]
        result += run
    return result


def _around(items: list[LayoutItem]) -> Box | None:
    """Return the box around all *items* of one page."""
    boxes = [item.bbox for item in items if item.bbox is not None]
    if not boxes:
        return None
    left, top, right, bottom = zip(*boxes, strict=True)
    return min(left), min(top), max(right), max(bottom)


def _with_continued_tables(items: list[LayoutItem]) -> list[LayoutItem]:
    """Repeat the caption and the header of a table that goes on on the next page.

    A row without the names of its columns says little.
    """
    result = items[:1]
    for item in items[1:]:
        above = result[-1]
        repeated = {
            "rows": _header(above) + item.rows[item.header_rows :],
            "header_rows": above.header_rows,
            "caption": above.caption,
        }
        rest = _continues(item, above)
        result.append(item.model_copy(update=repeated) if rest else item)
    return result


def _continues(item: LayoutItem, above: LayoutItem) -> bool:
    """Whether *item* is the rest of the table *above* on the next page."""
    if not item.role == above.role == "table" or item.caption:
        return False
    if item.page is None or above.page is None or item.page != above.page + 1:
        return False
    if _header(item) not in ((), _header(above)):
        return False
    return max(map(len, item.rows), default=0) == max(map(len, above.rows), default=0)


def _header(table: LayoutItem) -> tuple[tuple[str, ...], ...]:
    return table.rows[: table.header_rows]
