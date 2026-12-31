"""Configuration for runic.rag, built on appkit-commons.

``RagSettings`` holds one object per concern: the chat model, the embedder, the graph
database and each step of the pipeline. The key and the address of a provider are
not here but in the configuration of its package.  The variables are ``RUNIC_RAG_<GROUP>__<FIELD>``.
"""

from runic.rag.core.config._base import environment_field, reveal_secret
from runic.rag.core.config.database import DatabaseSettings
from runic.rag.core.config.models import EmbeddingSettings, LLMSettings
from runic.rag.core.config.pipeline import (
    ChunkingSettings,
    ExtractionSettings,
    FigureSettings,
    LimitSettings,
    ResolutionSettings,
    RetrievalSettings,
)
from runic.rag.core.config.settings import RagSettings, load_settings

__all__ = [
    "ChunkingSettings",
    "DatabaseSettings",
    "EmbeddingSettings",
    "ExtractionSettings",
    "FigureSettings",
    "LLMSettings",
    "LimitSettings",
    "RagSettings",
    "ResolutionSettings",
    "RetrievalSettings",
    "environment_field",
    "load_settings",
    "reveal_secret",
]
