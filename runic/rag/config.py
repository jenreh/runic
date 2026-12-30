"""Configuration for runic.rag via pydantic-settings.

All ``RUNIC_RAG_*`` environment variables map onto :class:`RagSettings`
field names (env_prefix ``RUNIC_RAG_``). ``OPENAI_API_KEY``,
``ANTHROPIC_API_KEY`` and ``OLLAMA_BASE_URL`` are read UNPREFIXED so they match
the conventions of the underlying OpenAI / Anthropic / Ollama clients (the ``RUNIC_RAG_``-prefixed form and direct
keyword init are also accepted via ``populate_by_name``). Defaults mirror
``.env.example`` exactly.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Literal, Self

from dotenv import load_dotenv
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from runic.rag.exceptions import ConfigError

log = logging.getLogger(__name__)

__all__ = [
    "RagSettings",
    "load_settings",
    "reveal_secret",
]


_PREFIX = "RUNIC_RAG_"
_ANTHROPIC_MODEL = "claude-haiku-5-5"
_LOCAL_EMBEDDING_MODEL = "BAAI/bge-m3"
_LOCAL_EMBEDDING_DIM = 1024

# Settings that have a new name.  Unknown settings are ignored, so the value of an
# old name would get lost without a message.
_RENAMED = {
    "top_passages": "top_chunks",
    "passages_per_document": "chunks_per_document",
}
# Settings that no longer exist, with the reason.
_REMOVED = {"pdf_backend": "Docling reads PDF files now."}


class RagSettings(BaseSettings):
    """Strongly-typed runtime configuration for the Graph-RAG SDK.

    Field names mirror the ``RUNIC_RAG_*`` variables in ``.env.example``.
    ``openai_api_key`` reads the unprefixed ``OPENAI_API_KEY``; ``ollama_base_url``
    reads the unprefixed ``OLLAMA_BASE_URL``.
    """

    model_config = SettingsConfigDict(
        env_prefix=_PREFIX,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    # ── LLM provider ────────────────────────────────────────────────────────
    # The default model belongs to OpenAI; Anthropic has its own default.
    llm_provider: Literal["openai", "ollama", "anthropic"] = "openai"
    llm_model: str = "gpt-5.4-nano"

    # ── Embeddings ──────────────────────────────────────────────────────────
    # "sentence-transformers" runs the model locally and is the default for
    # Anthropic, which has no embedding model.
    embedding_provider: Literal["openai", "ollama", "sentence-transformers"] = "openai"
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536
    # Instructions that some local models expect, e.g. "query: " and "passage: ".
    embedding_query_prefix: str = ""
    embedding_document_prefix: str = ""
    # Max texts per embed_batch request during ingestion (<=0 → one request).
    embed_batch_size: int = 128

    # ── Provider credentials / endpoints ────────────────────────────────────
    openai_api_key: SecretStr | None = Field(
        default=None, validation_alias="OPENAI_API_KEY"
    )
    openai_base_url: str | None = None
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias="ANTHROPIC_API_KEY"
    )
    ollama_base_url: str | None = Field(
        default=None, validation_alias="OLLAMA_BASE_URL"
    )

    # ── Graph backend ───────────────────────────────────────────────────────
    # Any Cypher backend runic supports. FalkorDB, Neo4j and RelateDB use
    # native vector/fulltext search; Memgraph/ArcadeDB/AGE/Neptune use the
    # portable brute-force path.
    backend: Literal[
        "falkordb",
        "neo4j",
        "memgraph",
        "arcadedb",
        "age",
        "neptune",
        "neptune_analytics",
        "relatedb",
    ] = "falkordb"
    falkordb_host: str = "localhost"
    falkordb_port: int = 6379
    falkordb_graph: str = "runic_rag"
    neo4j_uri: str | None = None
    neo4j_username: str | None = None
    neo4j_password: SecretStr | None = None
    neo4j_database: str = "neo4j"
    # Memgraph (Bolt; Neo4j protocol family)
    memgraph_uri: str | None = None
    memgraph_username: str | None = None
    memgraph_password: SecretStr | None = None
    memgraph_database: str = "memgraph"
    # RelateDB (Bolt; "bolt+s://" only behind a TLS-terminating proxy)
    relatedb_uri: str | None = None
    relatedb_username: str = "relate"
    relatedb_password: SecretStr | None = None
    relatedb_database: str = "neo4j"
    # ArcadeDB (Bolt)
    arcadedb_host: str = "localhost"
    arcadedb_port: int = 2424
    arcadedb_database: str = "runic_rag"
    arcadedb_username: str = "root"
    arcadedb_password: SecretStr | None = None
    # Apache AGE (PostgreSQL + AGE extension)
    age_host: str = "localhost"
    age_port: int = 5432
    age_database: str = "postgres"
    age_graph: str = "runic_rag"
    age_username: str = "postgres"
    age_password: SecretStr | None = None
    # Amazon Neptune Database (Bolt; SigV4 IAM auth via botocore)
    neptune_endpoint: str | None = None
    neptune_port: int = 8182
    neptune_region: str | None = None
    neptune_use_iam_auth: bool = True
    neptune_graph: str = "runic_rag"
    # Amazon Neptune Analytics (HTTPS via the neptune-graph boto3 client)
    neptune_analytics_graph_id: str | None = None
    neptune_analytics_region: str | None = None

    # ── Ontology ────────────────────────────────────────────────────────────
    # The ontology file (YAML) of the project; None → the built-in types.
    ontology_file: str | None = None

    # ── Documents ───────────────────────────────────────────────────────────
    # Reads the files. Its own settings have their own prefix, e.g. RUNIC_DOCLING_.
    reader: Literal["docling"] = "docling"

    # ── Chunking ────────────────────────────────────────────────────────────
    # Characters with the default BlockChunker, tokens with the ParagraphChunker.
    # Only the ParagraphChunker uses the overlap.
    chunk_size: int = 1200
    chunk_overlap: int = 200

    # ── Extraction ──────────────────────────────────────────────────────────
    # False → only the structure and the embeddings, without a chat model.  The mode
    # ``auto`` then only searches the chunks.
    extraction: bool = True
    # Further tries after a temporary error of the model, with growing waits.
    extraction_retries: int = Field(default=5, ge=0)

    # ── Entity resolution ───────────────────────────────────────────────────
    resolve_threshold: float = 0.92
    tiebreak_low: float = 0.82
    tiebreak_high: float = 0.92
    llm_tiebreak: bool = False

    # ── Concurrency & rate limiting ─────────────────────────────────────────
    concurrency: int = 8
    requests_per_minute: int = 0

    # ── Cost control (0 means unlimited) ────────────────────────────────────
    max_llm_calls: int = 0
    max_tokens: int = 0
    # Further readings of a chunk for what was missed; None → 1 with an ontology
    # file, else 0.
    gleaning_passes: int | None = None
    cache_dir: str = ".cache/runic-rag"

    # ── Retrieval ───────────────────────────────────────────────────────────
    max_hops: int = 2
    top_k: int = 10
    # Chunks given to the model.  In the tests with three document sets, 20 chunks held
    # the answer of 169 of 181 questions, and 10 of 139.
    top_chunks: int = Field(default=20, ge=1)
    # Hits that every document gets first when the question names none of them.
    chunks_per_document: int = 1
    # The best hits that are shown together with their neighbours.
    context_hits: int = 3
    context_before: int = 1
    context_after: int = 1
    context_page: bool = False
    context_section: bool = False
    # Relations given to the model.
    max_facts: int = 60
    # Things or documents that the model reads at most for a complete list.
    max_listed: int = 400
    # Let the model choose the relations and the kind of a question in the mode
    # ``auto``. It needs an ontology file and one more model call.
    plan_questions: bool = True

    @model_validator(mode="before")
    @classmethod
    def _reject_old_names(cls, given: dict[str, Any]) -> dict[str, Any]:
        """Stop if a setting is given that has a new name or no longer exists."""
        variables = {name.upper() for name in os.environ}
        for old in (*_RENAMED, *_REMOVED):
            variable = f"{_PREFIX}{old.upper()}"
            if old not in given and variable not in variables:
                continue
            if new := _RENAMED.get(old):
                raise ConfigError(
                    f"The setting {old} is now called {new}. "
                    f"Rename {variable} to {_PREFIX}{new.upper()}."
                )
            raise ConfigError(
                f"The setting {old} no longer exists. {_REMOVED[old]} "
                f"Remove {variable}."
            )
        return given

    @model_validator(mode="after")
    def _default_model(self) -> Self:
        """Use a Claude model when only the provider was changed."""
        if self.llm_provider == "anthropic" and "llm_model" not in (
            self.model_fields_set
        ):
            self.llm_model = _ANTHROPIC_MODEL
        return self

    @model_validator(mode="after")
    def _default_embedding(self) -> Self:
        """Embed locally for Anthropic and pick a model that fits the provider."""
        explicit = set(self.model_fields_set)
        if self.llm_provider == "anthropic" and "embedding_provider" not in explicit:
            self._reject_leftover_openai_settings(explicit)
            self.embedding_provider = "sentence-transformers"
        if self.embedding_provider != "sentence-transformers":
            return self
        if "embedding_model" not in explicit:
            self.embedding_model = _LOCAL_EMBEDDING_MODEL
        if "embedding_dim" not in explicit:
            self.embedding_dim = _LOCAL_EMBEDDING_DIM
        return self

    def _reject_leftover_openai_settings(self, explicit: set[str]) -> None:
        """Stop if the settings still describe an OpenAI embedding model."""
        if "embedding_model" in explicit:
            leftover = self.embedding_model.startswith("text-embedding-")
        else:
            leftover = (
                "embedding_dim" in explicit
                and self.embedding_dim != _LOCAL_EMBEDDING_DIM
            )
        if leftover:
            raise ConfigError(
                "With llm_provider='anthropic' embeddings are now created locally, "
                "but the embedding settings are those of an OpenAI model. Set "
                "RUNIC_RAG_EMBEDDING_PROVIDER=openai to keep it, or remove "
                "RUNIC_RAG_EMBEDDING_MODEL and RUNIC_RAG_EMBEDDING_DIM."
            )


def reveal_secret(secret: SecretStr | None) -> str:
    """Return the plain value of *secret*, or ``""`` when it is unset."""
    return secret.get_secret_value() if secret is not None else ""


def load_settings() -> RagSettings:
    """Load ``.env`` (if present) then return validated :class:`RagSettings`.

    ``dotenv.load_dotenv()`` is called first so values placed in a local
    ``.env`` are visible both to pydantic-settings and to any library that
    reads ``os.environ`` directly (e.g. the OpenAI client).
    """
    load_dotenv()
    settings = RagSettings()
    log.debug(
        "Loaded RagSettings: backend=%s llm_provider=%s embedding_dim=%d",
        settings.backend,
        settings.llm_provider,
        settings.embedding_dim,
    )
    return settings
