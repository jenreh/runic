"""The settings of the whole Graph-RAG SDK, composed of one object per concern."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Literal, Self, override

from appkit_commons.configuration.base import BaseConfig
from appkit_commons.registry import service_registry
from dotenv import load_dotenv
from pydantic import Field, model_validator
from pydantic_settings import SettingsConfigDict

from runic.rag.core.config._base import PREFIX
from runic.rag.core.config._moved import EnvFiles, reject_old_names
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

log = logging.getLogger(__name__)

__all__ = ["RagSettings", "load_settings"]


class RagSettings(BaseConfig):
    """Strongly-typed runtime configuration for the Graph-RAG SDK.

    An appkit-commons configuration: values come from the arguments, the variables
    ``RUNIC_RAG_<GROUP>__<FIELD>``, ``.env`` and ``configuration/config.yaml``.
    Each concern has an object of its own, and a mapping given in code is completed
    from the environment::

        RagSettings(llm={"provider": "ollama"}, database={"graph": "docs"})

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
    # Reads the files. Its own settings have their own prefix, e.g. RUNIC_DOCLING_.
    reader: Literal["docling"] = "docling"
    cache_dir: str = ".cache/runic-rag"

    llm: LLMSettings = Field(default_factory=LLMSettings)
    embedding: EmbeddingSettings = Field(default_factory=EmbeddingSettings)
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)

    chunking: ChunkingSettings = Field(default_factory=ChunkingSettings)
    extractor: ExtractionSettings = Field(default_factory=ExtractionSettings)
    figures: FigureSettings = Field(default_factory=FigureSettings)
    resolution: ResolutionSettings = Field(default_factory=ResolutionSettings)
    limits: LimitSettings = Field(default_factory=LimitSettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)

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

    @model_validator(mode="after")
    def _embed_locally_for_anthropic(self) -> Self:
        """Embed locally for Anthropic, which has no embedding model."""
        if (
            self.llm.provider == "anthropic"
            and "provider" not in self.embedding.model_fields_set
        ):
            self.embedding = self.embedding.moved_to_local()
        return self


def load_settings() -> RagSettings:
    """Return the registered settings, else read them from the environment.

    An application that has configured a :class:`RagSettings` section with
    appkit-commons gets exactly that object.
    """
    if service_registry().has(RagSettings):
        return service_registry().get(RagSettings)
    load_dotenv()
    settings = RagSettings()
    log.debug(
        "Loaded RagSettings: backend=%s llm_provider=%s embedding_dim=%d",
        settings.database.backend,
        settings.llm.provider,
        settings.embedding.dim,
    )
    return settings
