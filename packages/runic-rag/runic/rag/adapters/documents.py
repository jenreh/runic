"""The public path ``runic.rag.adapters.documents``. The code is in :mod:`runic.rag.documents.parsing`."""

from __future__ import annotations

from runic.rag.documents.parsing import (
    load_text,
    normalize_whitespace,
    parse_markdown,
    parse_text,
    read_document,
)

__all__ = [
    "load_text",
    "normalize_whitespace",
    "parse_markdown",
    "parse_text",
    "read_document",
]
