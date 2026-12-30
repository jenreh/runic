"""What ``runic-docling`` adds to ``runic.rag``."""

from __future__ import annotations

from runic_docling.configuration import docling_settings
from runic_docling.reader import DoclingReader

__all__ = ["make_reader"]


def make_reader(*, pictures: bool) -> DoclingReader:
    """Return the reader with the settings of the application or the environment."""
    settings = docling_settings()
    # Without pictures the settings decide.
    return DoclingReader(
        settings.model_copy(update={"pictures": True}) if pictures else settings
    )
