"""The default reader, which finds the structure of a file with Docling.

`Docling <https://github.com/docling-project/docling>`_ reads PDF, Office, HTML and
Markdown files and pictures.  It finds headings, lists, tables and figures, also in a
PDF.  The models for a PDF are downloaded once.  After that no file leaves the
machine, except in the mode ``server``.
"""

from __future__ import annotations

import re
from functools import cached_property
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

from runic.rag.core.exceptions import RagError, ReadingError
from runic_docling._convert import make_converter
from runic_docling.configuration import DoclingSettings, docling_settings

if TYPE_CHECKING:
    from runic.rag.core.domain import DocumentLayout
    from runic_docling._convert import Converter

__all__ = ["DoclingReader"]

# Change it when the mapping in ``_layout`` finds something else, so that
# stored layouts are read again.
_MAPPING_VERSION = "2"
_MARKDOWN = (".md", ".markdown")
_SUFFIXES = (
    *_MARKDOWN,
    ".pdf",
    ".docx",
    ".pptx",
    ".xlsx",
    ".html",
    ".htm",
    ".adoc",
    ".asciidoc",
    ".epub",
    ".png",
    ".jpg",
    ".jpeg",
    ".tiff",
    ".bmp",
)
_ALT_TEXT = re.compile(r"!\[([^\]]+)\]\(")


class DoclingReader:
    """A :class:`~runic.rag.documents.ports.DocumentReader` that uses Docling.

    Without *settings* they are the ones that the application has registered with
    appkit-commons, else they come from the ``RUNIC_DOCLING_*`` variables.  Tests pass
    a *converter* that returns a ``DoclingDocument`` without a file.
    """

    def __init__(
        self,
        settings: DoclingSettings | None = None,
        *,
        converter: Converter | None = None,
    ) -> None:
        self._settings = settings or docling_settings()
        self._given_converter = converter

    @cached_property
    def _converter(self) -> Converter:
        return self._given_converter or make_converter(self._settings)

    @property
    def fingerprint(self) -> str:
        """Name the versions and the options that decide what is found."""
        used = self._settings.model_dump_json(
            include={"mode", "server_url", "ocr", "pictures", "page_range"}
        )
        versions = [version(name) for name in ("docling", "docling-core")]
        return "|".join(["docling", _MAPPING_VERSION, *versions, used])

    def supports(self, source: str) -> bool:
        """Return whether Docling reads files with the suffix of *source*."""
        return source.lower().endswith(_SUFFIXES)

    def read(self, path: str | Path) -> DocumentLayout:
        """Return what is in the file at *path*."""
        path = Path(path)
        converter = self._converter
        try:
            from runic_docling._layout import document_layout

            return document_layout(
                converter.convert(path),
                alt_texts=_alt_texts(path),
                pictures=self._settings.pictures,
            )
        except RagError:
            raise
        except Exception as exc:
            # Docling and its libraries raise many types, which must not leave here.
            raise ReadingError(path, str(exc) or type(exc).__name__) from exc


def _alt_texts(path: Path) -> frozenset[str]:
    """Return the texts of the pictures in a Markdown file."""
    if not path.name.lower().endswith(_MARKDOWN):
        return frozenset()
    return frozenset(_ALT_TEXT.findall(path.read_text(encoding="utf-8")))
