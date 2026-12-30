"""Configuration for runic.rag, built on appkit-commons.

:class:`RagSettings` holds one object per concern: the chat model and the embedder
(both a :class:`ModelSettings`), the graph database (:class:`DatabaseSettings`) and
each step of the pipeline.  The variables are ``RUNIC_RAG_<GROUP>__<FIELD>``.
"""

from runic.rag.core.config._base import reveal_secret
from runic.rag.core.config.database import DatabaseSettings
from runic.rag.core.config.models import EmbeddingSettings, LLMSettings, ModelSettings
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
    "ModelSettings",
    "RagSettings",
    "ResolutionSettings",
    "RetrievalSettings",
    "load_settings",
    "reveal_secret",
]
