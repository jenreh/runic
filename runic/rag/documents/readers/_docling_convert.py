"""Two ways to get a ``DoclingDocument``: in this process or from a server.

Docling and torch are loaded in the methods, because that takes seconds and a query
does not need them.
"""

from __future__ import annotations

import logging
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import urlsplit

import httpx

from runic.rag.core.exceptions import ConfigError, ReadingError

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter
    from docling_core.types.doc import DoclingDocument

    from runic.rag.documents.readers.docling_settings import DoclingSettings

log = logging.getLogger(__name__)

__all__ = ["Converter", "LocalConverter", "ServerConverter", "make_converter"]

_CONVERT_PATH = "/v1/convert/file"
_SUCCESS = "success"
# Twice the size on the page, so that a model can read the labels in a drawing.
_PICTURE_SCALE = 2.0
# A key for these hosts never leaves the machine, so plain HTTP is fine.
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class Converter(Protocol):
    """Turns a file into a ``DoclingDocument``."""

    def convert(self, path: Path) -> DoclingDocument:
        """Return the complete document, or raise an error if a part is missing."""
        ...


def make_converter(settings: DoclingSettings) -> Converter:
    """Return the converter for the mode in *settings*."""
    if settings.mode == "server":
        return ServerConverter(settings)
    return LocalConverter(settings)


class LocalConverter:
    """Runs Docling in this process."""

    def __init__(self, settings: DoclingSettings) -> None:
        self._settings = settings

    def convert(self, path: Path) -> DoclingDocument:
        """Convert the file at *path*."""
        pages = self._settings.page_range
        options: dict[str, Any] = {"page_range": pages} if pages else {}
        converter = _local_converter(
            ocr=self._settings.ocr, pictures=self._settings.pictures
        )
        result = converter.convert(path, raises_on_error=False, **options)
        reasons = [error.error_message for error in result.errors]
        _require_success(path, result.status.value, reasons)
        return result.document


@cache
def _local_converter(*, ocr: bool, pictures: bool) -> DocumentConverter:
    """Build a converter once, because it loads its models for the first PDF."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        HeadingHierarchyOptions,
        PdfPipelineOptions,
    )
    from docling.document_converter import (
        DocumentConverter,
        ImageFormatOption,
        PdfFormatOption,
    )

    log.debug("Building the Docling converter (ocr=%s, pictures=%s)", ocr, pictures)
    options = PdfPipelineOptions(
        do_ocr=ocr,
        generate_picture_images=pictures,
        images_scale=_PICTURE_SCALE,
        heading_hierarchy_options=HeadingHierarchyOptions(enabled=True),
    )
    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=options),
            InputFormat.IMAGE: ImageFormatOption(pipeline_options=options),
        }
    )


class ServerConverter:
    """Sends the file to a ``docling-serve`` instance."""

    def __init__(self, settings: DoclingSettings) -> None:
        if not settings.server_url:
            raise ConfigError(
                "The mode 'server' of Docling needs RUNIC_DOCLING_SERVER_URL."
            )
        _require_tls_for_key(settings)
        self._settings = settings
        self._url = settings.server_url.rstrip("/") + _CONVERT_PATH

    def convert(self, path: Path) -> DoclingDocument:
        """Upload the file at *path* and return the document that comes back."""
        from docling_core.types.doc import DoclingDocument

        key = self._settings.api_key
        log.debug("Sending %s to docling-serve at %s", path.name, self._url)
        with path.open("rb") as file:
            response = httpx.post(
                self._url,
                files={"files": (path.name, file)},
                data=self._options(),
                headers={"X-Api-Key": key.get_secret_value()} if key else {},
                timeout=self._settings.timeout,
            )
        response.raise_for_status()
        answer = response.json()
        reasons = [str(e.get("error_message", e)) for e in answer.get("errors") or []]
        _require_success(path, answer["status"], reasons)
        return DoclingDocument.model_validate(answer["document"]["json_content"])

    def _options(self) -> dict[str, Any]:
        """Return the options that :func:`_local_converter` sets as well."""
        options: dict[str, Any] = {
            "to_formats": ["json"],
            "do_ocr": self._settings.ocr,
            "do_pdf_heading_hierarchy": True,
            "include_images": self._settings.pictures,
            "image_export_mode": "embedded",
            "images_scale": _PICTURE_SCALE,
        }
        if self._settings.page_range:
            options["page_range"] = list(self._settings.page_range)
        return options


def _require_success(path: Path, status: str, reasons: list[str]) -> None:
    """Refuse a document in which pages are missing."""
    if status != _SUCCESS:
        raise ReadingError(path, "; ".join(reasons) or f"Docling reports {status!r}")


def _require_tls_for_key(settings: DoclingSettings) -> None:
    """Refuse to send an API key over plain HTTP to another machine."""
    parts = urlsplit(settings.server_url or "")
    if (
        settings.api_key is not None
        and parts.scheme == "http"
        and parts.hostname not in _LOOPBACK_HOSTS
    ):
        raise ConfigError(
            f"The API key for Docling would go to {parts.hostname!r} over plain "
            "HTTP. Use an https address in RUNIC_DOCLING_SERVER_URL."
        )
