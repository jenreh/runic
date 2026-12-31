"""Turn files and texts into documents that the ingestion can use.

A :class:`~runic.rag.documents.ports.DocumentReader` finds the structure of a file.  Plain text
has none, so it needs no reader.
"""

from __future__ import annotations

import hashlib
import logging
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from runic.rag.core.domain import Block, DocumentLayout, ParsedDocument
from runic.rag.core.exceptions import ConfigError, ReadingError
from runic.rag.documents.layout import parsed_document
from runic.rag.documents.readers import make_reader

if TYPE_CHECKING:
    from runic.rag.core.concurrency import ContentCache
    from runic.rag.documents.ports import DocumentReader

log = logging.getLogger(__name__)

__all__ = [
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
_PARAGRAPH_GAP = re.compile(r"\n\s*\n")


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


def read_document(
    path: str | Path,
    *,
    source: str | None = None,
    reader: DocumentReader | None = None,
    cache: ContentCache | None = None,
    pictures: bool = False,
    default_reader: str | None = None,
) -> ParsedDocument:
    """Read the file at *path* with its headings, tables and pages.

    *source* names the document in the graph, by default with its path.
    The installed reader, or the one called *default_reader*, reads the files that
    *reader* does not support.  A ``.txt`` file, and one that no reader supports, is plain text.  With
    *cache* an unchanged file is read only once.  With *pictures* the default reader
    returns the pictures too, and *reader* decides that itself.  Every failure is a :class:`~runic.rag.core.exceptions.ReadingError`.
    """
    source = source or str(path)
    try:
        if (chosen := _reader_for(str(path), reader, default_reader, pictures)) is None:
            return parse_text(load_text(path), source=source)
        layout = _read_layout(Path(path), chosen, cache)
    except (OSError, UnicodeDecodeError) as exc:
        raise ReadingError(path, str(exc)) from exc
    return parsed_document(layout, source=source)


def _reader_for(
    path: str, chosen: DocumentReader | None, default: str | None, pictures: bool
) -> DocumentReader | None:
    if path.lower().endswith(".txt"):
        return None
    if chosen is not None and chosen.supports(path):
        return chosen
    try:
        installed = make_reader(default, pictures=pictures)
    except ConfigError as exc:
        raise ReadingError(path, str(exc)) from exc
    return installed if installed.supports(path) else None


def _read_layout(
    path: Path, reader: DocumentReader, cache: ContentCache | None
) -> DocumentLayout:
    if cache is None or not cache.enabled:
        return reader.read(path)
    content = hashlib.sha256(path.read_bytes()).hexdigest()
    key = "\x1f".join(["layout", reader.fingerprint, path.suffix.lower(), content])
    if (stored := cache.get(key)) is not None:
        log.debug("The layout of %s comes from the cache", path)
        return DocumentLayout.model_validate_json(stored)
    layout = reader.read(path)
    cache.set(key, layout.model_dump_json(exclude_defaults=True))
    return layout


def parse_text(text: str, *, source: str, title: str = "") -> ParsedDocument:
    """Return plain *text* as a document with one block for each paragraph."""
    paragraphs = [part.rstrip() for part in _PARAGRAPH_GAP.split(text)]
    return ParsedDocument(
        source=source,
        title=title or Path(source).stem or source,
        blocks=[Block(text=part.strip("\n")) for part in paragraphs if part],
        media_type="text/plain",
    )


def parse_markdown(text: str, *, source: str, title: str = "") -> ParsedDocument:
    """Return Markdown as a document that knows its sections and tables.

    Without *title* the first heading of the first level is the title.
    """
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "text.md"
        path.write_text(text, encoding="utf-8")
        layout = make_reader().read(path)
    return parsed_document(layout, source=source, title=title)
