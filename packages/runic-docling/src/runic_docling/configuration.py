"""Configuration of the Docling reader."""

from __future__ import annotations

from typing import Annotated, Literal

from appkit_commons.configuration.base import BaseConfig
from pydantic import Field, SecretStr
from pydantic_settings import SettingsConfigDict

from runic.rag.core.injection import injected

__all__ = ["DoclingSettings", "docling_settings"]

type _Page = Annotated[int, Field(ge=1)]


class DoclingSettings(BaseConfig):
    """Settings from the environment, with the prefix ``RUNIC_DOCLING_``.

    ``local`` runs Docling in this process, and ``server`` sends the files to a
    ``docling-serve`` instance at ``server_url``.  ``ocr`` also reads text in
    pictures and scans.  ``pictures`` also returns the pictures, which a model can then
    describe.  ``page_range`` holds the first and the last page to read,
    counted from 1.  ``timeout`` is the longest wait for the server in seconds.
    """

    # A shared ``.env`` also has the settings of other programs.
    model_config = SettingsConfigDict(
        env_prefix="RUNIC_DOCLING_", env_file=".env", extra="ignore"
    )

    mode: Literal["local", "server"] = "local"
    server_url: str | None = None
    api_key: SecretStr | None = None
    ocr: bool = False
    pictures: bool = False
    page_range: tuple[_Page, _Page] | None = None
    timeout: float = 120.0


def docling_settings() -> DoclingSettings:
    """Return the section of the application, else the variables."""
    return injected(DoclingSettings) or DoclingSettings()
