"""The settings of the whole Graph-RAG SDK, composed of one object per concern."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Self, override

from appkit_commons.configuration.base import BaseConfig
from dotenv import load_dotenv
from pydantic import Field, field_validator
from pydantic_settings import SettingsConfigDict

from runic.rag.core.config._base import PREFIX
from runic.rag.core.config._moved import EnvFiles, reject_old_names
from runic.rag.core.config.database import DatabaseSettings
from runic.rag.core.config.models import (
    EmbeddingSettings,
    LLMSettings,
)
from runic.rag.core.config.pipeline import (
    ChunkingSettings,
    CommunitySettings,
    ExtractionSettings,
    FigureSettings,
    LimitSettings,
    ResolutionSettings,
    RetrievalSettings,
)
from runic.rag.core.injection import injected
from runic.rag.core.plugins import (
    CHAT_MODELS,
    EMBEDDERS,
)

log = logging.getLogger(__name__)

__all__ = ["RagSettings", "load_settings"]


class RagSettings(BaseConfig):
    """Strongly-typed runtime configuration for the Graph-RAG SDK.

    An appkit-commons configuration: values come from the arguments, the variables
    ``RUNIC_RAG_<GROUP>__<FIELD>``, ``.env`` and ``configuration/config.yaml``.
    Each concern has an object of its own, and a mapping given in code is completed
    from the environment::

        RagSettings(llm={"model": "my-model"}, database={"graph": "docs"})

    An application can make it a section of its ``ApplicationConfig``.
    """

    model_config = SettingsConfigDict(
        env_prefix=PREFIX,
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # The ontology file (YAML) of the project; None → the built-in types.
    ontology_file: str | None = None
    # Reads the files; None → the installed reader. It has settings of its own.
    reader: str | None = None
    cache_dir: str = ".cache/runic-rag"

    # The choice of the models. The key and the address are in the package of the provider.
    llm: LLMSettings = Field(default_factory=LLMSettings)
    embedding: EmbeddingSettings = Field(default_factory=EmbeddingSettings)
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)

    chunking: ChunkingSettings = Field(default_factory=ChunkingSettings)
    extractor: ExtractionSettings = Field(default_factory=ExtractionSettings)
    figures: FigureSettings = Field(default_factory=FigureSettings)
    resolution: ResolutionSettings = Field(default_factory=ResolutionSettings)
    limits: LimitSettings = Field(default_factory=LimitSettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    communities: CommunitySettings = Field(default_factory=CommunitySettings)

    def __init__(self, **values: Any) -> None:
        """Refuse old names before they would be ignored."""
        env_file: EnvFiles = values.get("_env_file", self.model_config.get("env_file"))
        reject_old_names(values, env_file)
        super().__init__(**values)

    @override
    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self:
        """Copy the settings; an *update* with a name from before is refused."""
        reject_old_names(update or {}, env_file=None)
        return super().model_copy(update=update, deep=deep)

    @field_validator("llm")
    @classmethod
    def _default_chat_model(cls, llm: LLMSettings) -> LLMSettings:
        if not llm.provider:  # An application can pass the parts itself.
            return llm
        plugin = CHAT_MODELS.load(llm.provider)
        return llm.model_copy(update={"model": llm.model or plugin.model})

    @field_validator("embedding")
    @classmethod
    def _default_embedding_model(
        cls, embedding: EmbeddingSettings
    ) -> EmbeddingSettings:
        if not embedding.provider:
            return embedding
        plugin = EMBEDDERS.load(embedding.provider)
        return embedding.model_copy(
            update={
                "model": embedding.model or plugin.model,
                "dim": embedding.dim or plugin.dim,
            }
        )


def load_settings() -> RagSettings:
    """Return the registered settings, else read them from the environment.

    An application that has configured a :class:`RagSettings` section with
    appkit-commons gets exactly that object.
    """
    if (registered := injected(RagSettings)) is not None:
        return registered
    load_dotenv()
    settings = RagSettings()
    log.debug(
        "Loaded RagSettings: backend=%s llm_provider=%s embedding_dim=%d",
        settings.database.backend,
        settings.llm.provider,
        settings.embedding.dim,
    )
    return settings
