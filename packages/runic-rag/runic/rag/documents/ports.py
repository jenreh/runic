"""What the reading and cutting of documents is called through."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from pathlib import Path

    from runic.rag.core.domain import Chunk, DocumentLayout, ParsedDocument

__all__ = [
    "BlockSplitter",
    "Chunker",
    "DocumentReader",
    "FigureDescriber",
]


@runtime_checkable
class Chunker(Protocol):
    """Splits raw text into ordered :class:`~runic.rag.core.domain.Chunk` objects."""

    def split(self, text: str, *, source: str) -> list[Chunk]:
        """Return ordered chunks for *text* tagged with *source*."""
        ...


@runtime_checkable
class DocumentReader(Protocol):
    """Finds headings, paragraphs, tables and figures in a file.

    It only says what it found.  :mod:`runic.rag.documents.layout` decides what becomes a
    section or a block, and that is the same for every reader.
    """

    @property
    def fingerprint(self) -> str:
        """Name the version and the options, because a change of them reads again."""
        ...

    def supports(self, source: str) -> bool:
        """Return whether this reader reads files with the suffix of *source*."""
        ...

    def read(self, path: str | Path) -> DocumentLayout:
        """Return the complete layout of the file at *path*.

        A service with jobs waits for the result in here.  Every failure is a
        :class:`~runic.rag.core.exceptions.ReadingError`, also if a page is missing.
        """
        ...


@runtime_checkable
class FigureDescriber(Protocol):
    """Says what a picture shows, so that a search finds it.

    ``model`` is stored as the author of the description.  ``fingerprint`` changes with
    everything that changes the answers, e.g. the model or the prompt, because it is a
    part of the cache key.

    The errors have the same meaning as those of an :class:`Extractor`.  After an
    :class:`~runic.rag.core.exceptions.ExtractionError` only this description is missing.
    """

    model: str

    @property
    def fingerprint(self) -> str:
        """Name the model and the prompt."""
        ...

    def describe(
        self, image: bytes, media_type: str, caption: str, headings: tuple[str, ...]
    ) -> str:
        """Return what *image* shows.  *headings* are those above it."""
        ...


@runtime_checkable
class BlockSplitter(Protocol):
    """A chunker that cuts the blocks of a parsed document.

    ``Chunk.blocks`` names the blocks of each chunk.  Without it, and for a plain
    :class:`Chunker`, which only sees the joined text, runic finds the place of the
    chunks afterwards.
    """

    def split_document(self, document: ParsedDocument) -> list[Chunk]:
        """Return the chunks of *document* in reading order."""
        ...
