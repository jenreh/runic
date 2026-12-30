"""Adapters that read files, behind the port ``DocumentReader``.

Only the modules here may import the library of a reader, and only when a file is
read.
"""

from __future__ import annotations

from collections.abc import Callable

from runic.rag.documents.readers.docling import DoclingReader
from runic.rag.documents.readers.docling_settings import DoclingSettings
from runic.rag.core.exceptions import ConfigError
from runic.rag.documents.ports import DocumentReader

__all__ = ["DoclingReader", "DoclingSettings", "make_reader"]


def _docling(pictures: bool) -> DocumentReader:
    # Without them the variable RUNIC_DOCLING_PICTURES decides.
    return DoclingReader(DoclingSettings(pictures=True) if pictures else None)


_READERS: dict[str, Callable[[bool], DocumentReader]] = {"docling": _docling}


def make_reader(name: str = "docling", *, pictures: bool = False) -> DocumentReader:
    """Return the reader called *name*, with its settings from the environment.

    With *pictures* it also returns the pictures of a file.
    """
    try:
        return _READERS[name](pictures)
    except KeyError:
        known = ", ".join(_READERS)
        raise ConfigError(
            f"There is no reader {name!r}. Choose one of these: {known}."
        ) from None
