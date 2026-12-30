"""The public path of the ingestion. The code is in :mod:`runic.rag.ingestion`."""

from __future__ import annotations

from runic.rag.ingestion.report import IngestionReport
from runic.rag.ingestion.service import IngestionService

__all__ = [
    "IngestionReport",
    "IngestionService",
]
