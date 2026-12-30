"""Names that settings had before.

Unknown settings are ignored, so the value of an old name would get lost without a
message.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from pathlib import Path

from dotenv import dotenv_values

from runic.rag.core.config._base import PREFIX
from runic.rag.core.exceptions import ConfigError

__all__ = ["MOVED", "EnvFiles", "reject_old_names"]

type EnvFiles = str | Path | Sequence[str | Path] | None

# Settings that no longer exist, with the reason.
_REMOVED = {"pdf_backend": "Docling reads PDF files now."}


def _grouped(group: str, *names: str) -> dict[str, str]:
    """Return the new place of names that started with the name of their group."""
    return {f"{group}_{name}": f"{group}.{name}" for name in names}


def _collected(group: str, *names: str) -> dict[str, str]:
    """Return the new place of names that kept their name inside *group*."""
    return {name: f"{group}.{name}" for name in names}


def _database(backend: str, *names: str, **renamed: str) -> dict[str, str]:
    """Return the new place of the settings of one backend.

    *names* kept their name, and *renamed* maps an old name to a new one.
    """
    fields = dict(zip(names, names, strict=True)) | renamed
    return {f"{backend}_{old}": f"database.{new}" for old, new in fields.items()}


# Fields that kept their name in the settings of the database.
_LOGIN = ("uri", "username", "password", "database")
_SERVER = ("host", "port", "database", "username", "password")


MOVED: dict[str, str] = {
    **_grouped("llm", "provider", "model"),
    **_grouped(
        "embedding",
        "provider",
        "model",
        "dim",
        "query_prefix",
        "document_prefix",
        "context",
    ),
    "embed_batch_size": "embedding.batch_size",
    "openai_api_key": "llm.api_key",
    "openai_base_url": "llm.base_url",
    "anthropic_api_key": "llm.api_key",
    "ollama_base_url": "llm.base_url",
    "backend": "database.backend",
    **_database("falkordb", "host", "port", "graph"),
    **_database("neo4j", *_LOGIN),
    **_database("memgraph", *_LOGIN),
    **_database("relatedb", *_LOGIN),
    **_database("arcadedb", *_SERVER),
    **_database("age", *_SERVER, "graph"),
    **_database("neptune", "port", "region", "use_iam_auth", "graph", endpoint="host"),
    **_database("neptune_analytics", "region", graph_id="graph"),
    "chunk_size": "chunking.size",
    "chunk_overlap": "chunking.overlap",
    "extraction": "extractor.enabled",
    "extraction_retries": "extractor.retries",
    "gleaning_passes": "extractor.gleaning_passes",
    "resolve_threshold": "resolution.threshold",
    **_collected("resolution", "tiebreak_low", "tiebreak_high", "llm_tiebreak"),
    **_collected(
        "limits", "concurrency", "requests_per_minute", "max_llm_calls", "max_tokens"
    ),
    **_collected(
        "retrieval",
        "max_hops",
        "top_k",
        "top_chunks",
        "chunks_per_document",
        "context_hits",
        "context_before",
        "context_after",
        "context_page",
        "context_section",
        "max_facts",
        "max_listed",
        "plan_questions",
    ),
    "top_passages": "retrieval.top_chunks",
    "passages_per_document": "retrieval.chunks_per_document",
}


# Settings that both models shared. Each model has its own one now.
_ALSO_MOVED = {
    "openai_api_key": "embedding.api_key",
    "openai_base_url": "embedding.base_url",
    "ollama_base_url": "embedding.base_url",
}


def reject_old_names(given: Iterable[str], env_file: EnvFiles) -> None:
    """Stop if an argument or a variable still has an old name.

    *given* are the argument names, and *env_file* names the ``.env`` files that are
    read.
    """
    arguments = set(given)
    variables = {name.upper() for name in os.environ}
    for file in _each_file(env_file):
        variables |= {name.upper() for name in dotenv_values(file)}
    for old in (*MOVED, *_REMOVED):
        variable = f"{PREFIX}{old.upper()}"
        if old not in arguments and variable not in variables:
            continue
        if old in _REMOVED:
            raise ConfigError(
                f"The setting {old} no longer exists. {_REMOVED[old]} "
                f"Remove {variable}."
            )
        places = [MOVED[old], *filter(None, [_ALSO_MOVED.get(old)])]
        raise ConfigError(
            f"The setting {old} is now {' and '.join(places)}. "
            f"Use {' and '.join(map(_variable, places))} in place of {variable}."
        )


def _each_file(env_file: EnvFiles) -> list[str | Path]:
    if env_file is None:
        return []
    return [env_file] if isinstance(env_file, str | Path) else [*env_file]


def _variable(place: str) -> str:
    """Return the variable of a setting, e.g. of ``llm.model``."""
    return PREFIX + place.upper().replace(".", "__")
