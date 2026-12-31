"""The reader for files, which uses Docling.

It is the distribution ``runic-docling``.  Docling itself is loaded when a file is read.
"""

from __future__ import annotations

from runic_docling.reader import DoclingReader
from runic_docling.configuration import DoclingSettings

__all__ = ["DoclingReader", "DoclingSettings"]
