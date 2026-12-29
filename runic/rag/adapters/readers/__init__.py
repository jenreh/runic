"""Adapters that read files, behind the port ``DocumentReader``.

Only the modules here may import the library of a reader, and only when a file is
read.
"""

from __future__ import annotations

from collections.abc import Callable

from runic.rag.adapters.readers.docling import DoclingReader
from runic.rag.adapters.readers.docling_settings import DoclingSettings
from runic.rag.exceptions import ConfigError
from runic.rag.ports import DocumentReader

__all__ = ["DoclingReader", "DoclingSettings", "make_reader"]

_READERS: dict[str, Callable[[], DocumentReader]] = {"docling": DoclingReader}


def make_reader(name: str = "docling") -> DocumentReader:
    """Return the reader called *name*, with its settings from the environment."""
    try:
        return _READERS[name]()
    except KeyError:
        known = ", ".join(_READERS)
        raise ConfigError(
            f"There is no reader {name!r}. Choose one of these: {known}."
        ) from None
