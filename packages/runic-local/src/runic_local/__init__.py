"""Embeddings and reranking on the own machine, with sentence-transformers.

It is the distribution ``runic-local``.  sentence-transformers itself is loaded with the
first model.
"""

from __future__ import annotations

from runic_local.embedding import SentenceTransformerEmbedder
from runic_local.reranking import CrossEncoderReranker

__all__ = [
    "CrossEncoderReranker",
    "SentenceTransformerEmbedder",
]
