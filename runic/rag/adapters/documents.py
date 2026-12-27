"""Dependency-light document loaders for runic.rag ingestion.

These helpers turn on-disk documents into normalized plain text suitable for
chunking. Plain-text and Markdown files are read directly; PDFs are parsed with
PyMuPDF (imported as ``fitz``). All loaders collapse runs of whitespace so the
downstream chunker sees clean, predictable input.

The ``load_*`` functions map a path to ``str`` (or, for :func:`load_pdf_pages`,
to per-page text). The ``read_*`` and ``parse_*`` functions keep the structure:
they return a :class:`~runic.rag.domain.ParsedDocument` whose blocks know their
page or the headings above them.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import fitz

from runic.rag.domain import Block, ParsedDocument

log = logging.getLogger(__name__)

__all__ = [
    "load_markdown",
    "load_pdf",
    "load_pdf_pages",
    "load_text",
    "normalize_whitespace",
    "parse_markdown",
    "parse_text",
    "read_document",
]

# Collapse any run of horizontal whitespace to a single space.
_HSPACE_RE = re.compile(r"[^\S\n]+")
# Collapse three-or-more newlines (paragraph gaps) to exactly two.
_BLANK_LINES_RE = re.compile(r"\n{3,}")

_HEADING_RE = re.compile(r"(#{1,6})\s+(.+?)\s*#*$")
_FENCE_RE = re.compile(r"\s*(```|~~~)")


def normalize_whitespace(text: str) -> str:
    """Return *text* with whitespace collapsed and trimmed.

    Horizontal whitespace runs become a single space, trailing spaces on each
    line are stripped, and three-or-more consecutive newlines collapse to a
    blank-line separator. Leading/trailing whitespace of the whole string is
    removed.
    """
    collapsed = _HSPACE_RE.sub(" ", text)
    # Strip trailing spaces left on each line after horizontal collapse.
    collapsed = "\n".join(line.rstrip() for line in collapsed.split("\n"))
    collapsed = _BLANK_LINES_RE.sub("\n\n", collapsed)
    return collapsed.strip()


def load_text(path: str | Path) -> str:
    """Read a UTF-8 text file at *path* and return normalized text."""
    raw = Path(path).read_text(encoding="utf-8")
    log.debug("Loaded text file %s (%d chars)", path, len(raw))
    return normalize_whitespace(raw)


def load_markdown(path: str | Path) -> str:
    """Read a Markdown file at *path* and return normalized text.

    Markdown is treated as plain text here; structure-aware parsing is left to
    the chunker. Whitespace is normalized like :func:`load_text`.
    """
    raw = Path(path).read_text(encoding="utf-8")
    log.debug("Loaded markdown file %s (%d chars)", path, len(raw))
    return normalize_whitespace(raw)


def load_pdf(
    path: str | Path,
    *,
    first_page: int | None = None,
    last_page: int | None = None,
) -> str:
    """Extract normalized text from a PDF, optionally bounded by page range.

    *first_page* and *last_page* are 1-based and inclusive (matching how people
    refer to PDF pages); ``None`` means "from the start" / "to the end". Pages
    are joined with a blank line and the whole result is whitespace-normalized.
    """
    pages = load_pdf_pages(path, first_page=first_page, last_page=last_page)
    joined = "\n\n".join(text for _, text in pages)
    return normalize_whitespace(joined)


def load_pdf_pages(
    path: str | Path,
    *,
    first_page: int | None = None,
    last_page: int | None = None,
) -> list[tuple[int, str]]:
    """Return ``(page_number, text)`` pairs for a PDF, page numbers 1-based.

    Each page's text is whitespace-normalized independently so callers can do
    page-aware or bounded ingestion. *first_page* / *last_page* are 1-based and
    inclusive; out-of-range bounds are clamped to the document.
    """
    spec = str(path)
    with fitz.open(spec) as doc:
        start, end = _resolve_page_range(doc.page_count, first_page, last_page)
        results: list[tuple[int, str]] = []
        for index in range(start, end):
            text = normalize_whitespace(doc[index].get_text())
            results.append((index + 1, text))
    log.debug(
        "Loaded PDF %s pages %d-%d (%d pages)", path, start + 1, end, len(results)
    )
    return results


def _resolve_page_range(
    page_count: int,
    first_page: int | None,
    last_page: int | None,
) -> tuple[int, int]:
    """Translate 1-based inclusive bounds to a 0-based half-open ``[start, end)``.

    Bounds are clamped into ``[0, page_count]``; an inverted range yields an
    empty slice (``start == end``).
    """
    start = 0 if first_page is None else max(first_page - 1, 0)
    end = page_count if last_page is None else min(last_page, page_count)
    start = min(start, page_count)
    end = max(end, start)
    return start, end


# ── Documents with their structure ───────────────────────────────────────────


def read_document(path: str | Path) -> ParsedDocument:
    """Read the document at *path* with its pages (PDF) or headings (Markdown)."""
    source = str(path)
    lowered = source.lower()
    if lowered.endswith(".pdf"):
        pages = load_pdf_pages(path)
        blocks = [Block(text=text, page=number) for number, text in pages if text]
        return ParsedDocument(
            source=source,
            title=Path(source).stem,
            blocks=blocks,
            media_type="application/pdf",
        )
    if lowered.endswith((".md", ".markdown")):
        return parse_markdown(load_markdown(path), source=source)
    return parse_text(load_text(path), source=source)


def parse_text(text: str, *, source: str, title: str = "") -> ParsedDocument:
    """Return plain *text* as a document with one block."""
    return ParsedDocument(
        source=source,
        title=title or Path(source).stem or source,
        blocks=[Block(text=text)] if text.strip() else [],
        media_type="text/plain",
    )


def parse_markdown(text: str, *, source: str, title: str = "") -> ParsedDocument:
    """Return Markdown as a document with one block for each heading.

    A block begins with its heading, so the joined blocks are the whole text.
    Without *title* the first heading of the first level is the title.
    """
    path: dict[int, str] = {}
    blocks: list[Block] = []
    lines: list[str] = []
    first_title = ""
    fenced = False

    def close() -> None:
        body = "\n".join(lines).strip()
        if body:
            headings = tuple(path[level] for level in sorted(path))
            blocks.append(Block(text=body, headings=headings))
        lines.clear()

    for line in text.split("\n"):
        if _FENCE_RE.match(line):
            fenced = not fenced
        heading = None if fenced else _HEADING_RE.match(line)
        if heading is not None:
            close()
            level = len(heading[1])
            path = {n: name for n, name in path.items() if n < level}
            path[level] = heading[2]
            if level == 1 and not first_title:
                first_title = heading[2]
        lines.append(line)
    close()
    return ParsedDocument(
        source=source,
        title=title or first_title or Path(source).stem or source,
        blocks=blocks,
        media_type="text/markdown",
    )
