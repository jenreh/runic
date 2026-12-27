"""PDF text adapters behind the :class:`~runic.rag.ports.PdfReader` port.

The default adapter uses pypdfium2 (Apache-2.0 or BSD-3-Clause, with PDFium).
The PyMuPDF adapter is opt-in because PyMuPDF is licensed under the AGPL (or a
commercial licence). Each adapter imports its library only when it reads a file.
"""

from __future__ import annotations

import importlib
import logging
import re
import threading
from pathlib import Path
from types import ModuleType

from runic.rag.exceptions import ConfigError
from runic.rag.ports import PdfReader

log = logging.getLogger(__name__)

__all__ = ["PyMuPDFReader", "Pypdfium2Reader", "make_pdf_reader"]

# PDFium is not thread-safe, not even across different documents.
_PDFIUM_LOCK = threading.Lock()

# PDFium puts U+FFFE where a hyphen broke a word at the end of a line.
_BROKEN_WORD_RE = re.compile("\ufffe(?:\r?\n)?(?=(.?))")


class Pypdfium2Reader:
    """Read PDF text with pypdfium2 (permissive licence, the default)."""

    def read_pages(
        self,
        path: str | Path,
        *,
        first_page: int | None = None,
        last_page: int | None = None,
    ) -> list[tuple[int, str]]:
        """Return ``(page_number, text)`` pairs, see the port."""
        pdfium = _require("pypdfium2", extra="graphrag")
        with _PDFIUM_LOCK, pdfium.PdfDocument(str(path)) as doc:
            results: list[tuple[int, str]] = []
            for index in _page_indices(len(doc), first_page, last_page):
                page = doc[index]
                textpage = page.get_textpage()
                results.append((index + 1, _join_words(textpage.get_text_range())))
                textpage.close()
                page.close()
        return results


class PyMuPDFReader:
    """Read PDF text with PyMuPDF (AGPL, extra ``graphrag-pymupdf``)."""

    def read_pages(
        self,
        path: str | Path,
        *,
        first_page: int | None = None,
        last_page: int | None = None,
    ) -> list[tuple[int, str]]:
        """Return ``(page_number, text)`` pairs, see the port."""
        pymupdf = _require("pymupdf", extra="graphrag-pymupdf")
        with pymupdf.open(str(path)) as doc:
            return [
                (index + 1, doc[index].get_text())
                for index in _page_indices(doc.page_count, first_page, last_page)
            ]


_READERS: dict[str, type[PdfReader]] = {
    "pypdfium2": Pypdfium2Reader,
    "pymupdf": PyMuPDFReader,
}


def make_pdf_reader(backend: str = "pypdfium2") -> PdfReader:
    """Return the PDF adapter named *backend*."""
    try:
        return _READERS[backend]()
    except KeyError:
        known = ", ".join(_READERS)
        raise ConfigError(
            f"Unknown PDF backend {backend!r}; choose one of: {known}."
        ) from None


def _join_words(text: str) -> str:
    """Join the words that PDFium marks as broken at a line end.

    A hyphen stays before a capital or a digit (``Audi-Architektur``).
    """
    return _BROKEN_WORD_RE.sub(lambda m: "" if m[1].islower() else "-", text)


def _require(module: str, *, extra: str) -> ModuleType:
    """Import *module* or say which extra installs it."""
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise ConfigError(
            f"Reading this PDF needs {module!r}: install 'runic-py[{extra}]'."
        ) from exc


def _page_indices(
    page_count: int, first_page: int | None, last_page: int | None
) -> range:
    """Translate 1-based inclusive bounds to 0-based page indices.

    Bounds are clamped into the document; an inverted range is empty.
    """
    start = 0 if first_page is None else max(first_page - 1, 0)
    end = page_count if last_page is None else min(last_page, page_count)
    return range(min(start, page_count), max(end, 0))
