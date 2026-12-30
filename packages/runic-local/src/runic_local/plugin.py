"""What ``runic-local`` adds to ``runic.rag``."""

from __future__ import annotations

from runic.rag.core.plugins import EmbedderPlugin
from runic_local.embedding import SentenceTransformerEmbedder

__all__ = ["EMBEDDER"]

EMBEDDER = EmbedderPlugin(
    model="BAAI/bge-m3", dim=1024, build=SentenceTransformerEmbedder
)
