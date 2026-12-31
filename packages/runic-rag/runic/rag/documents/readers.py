"""Find the reader for files.  It comes from a plugin."""

from __future__ import annotations

from typing import Protocol

from runic.rag.core.plugins import PluginGroup
from runic.rag.documents.ports import DocumentReader

__all__ = ["READERS", "ReaderPlugin", "make_reader"]


class ReaderPlugin(Protocol):
    """Creates the reader with its own settings."""

    def __call__(self, *, pictures: bool) -> DocumentReader:
        """Return the reader.

        With *pictures* it returns the pictures of a file too, and without them its own
        settings decide.
        """
        ...


READERS = PluginGroup[ReaderPlugin]("runic.rag.readers", "reader", "READER")


def make_reader(name: str | None = None, *, pictures: bool = False) -> DocumentReader:
    """Return the installed reader called *name*.

    Without *name* it is the only installed one, and with several of them this is a
    :class:`~runic.rag.core.exceptions.ConfigError`.  With *pictures* it also returns
    the pictures of a file.
    """
    if name is None and len(READERS.installed) == 1:
        (name,) = READERS.installed
    return READERS.load(name or "")(pictures=pictures)
