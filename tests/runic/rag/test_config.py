"""Unit tests for RagSettings and load_settings (no network, no .env on disk)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from runic.rag.config import RagSettings, load_settings, reveal_secret
from runic.rag.exceptions import ConfigError

pytestmark = pytest.mark.usefixtures("clean_rag_env")


def test_defaults_mirror_env_example() -> None:
    settings = RagSettings()
    assert settings.llm_provider == "openai"
    assert settings.llm_model == "gpt-5.4-nano"
    assert settings.embedding_provider == "openai"
    assert settings.embedding_model == "text-embedding-3-small"
    assert settings.embedding_dim == 1536
    assert settings.embed_batch_size == 128
    assert settings.backend == "falkordb"
    assert settings.falkordb_host == "localhost"
    assert settings.falkordb_port == 6379
    assert settings.falkordb_graph == "runic_rag"
    assert settings.neo4j_database == "neo4j"
    assert settings.chunk_size == 1200
    assert settings.chunk_overlap == 200
    assert settings.resolve_threshold == pytest.approx(0.92)
    assert settings.tiebreak_low == pytest.approx(0.82)
    assert settings.tiebreak_high == pytest.approx(0.92)
    assert settings.llm_tiebreak is False
    assert settings.concurrency == 8
    assert settings.requests_per_minute == 0
    assert settings.max_llm_calls == 0
    assert settings.max_tokens == 0
    assert settings.gleaning_passes is None
    assert settings.cache_dir == ".cache/runic-rag"
    assert settings.max_hops == 2
    assert settings.top_k == 10


def test_defaults_for_optional_credentials() -> None:
    settings = RagSettings()
    assert settings.openai_api_key is None
    assert settings.openai_base_url is None
    assert settings.ollama_base_url is None
    assert settings.neo4j_uri is None


def test_prefixed_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RUNIC_RAG_LLM_MODEL", "custom-model")
    monkeypatch.setenv("RUNIC_RAG_EMBEDDING_DIM", "32")
    monkeypatch.setenv("RUNIC_RAG_BACKEND", "neo4j")
    settings = RagSettings()
    assert settings.llm_model == "custom-model"
    assert settings.embedding_dim == 32
    assert settings.backend == "neo4j"


def test_openai_api_key_reads_unprefixed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-from-env")
    settings = RagSettings()
    assert reveal_secret(settings.openai_api_key) == "sk-from-env"


def test_openai_api_key_reads_prefixed(monkeypatch: pytest.MonkeyPatch) -> None:
    # populate_by_name=True also accepts the RUNIC_RAG_-prefixed field name.
    monkeypatch.setenv("RUNIC_RAG_OPENAI_API_KEY", "sk-prefixed")
    settings = RagSettings()
    assert reveal_secret(settings.openai_api_key) == "sk-prefixed"


def test_openai_api_key_accepts_kwarg() -> None:
    # populate_by_name=True lets the field be set by name, not only its alias.
    settings = RagSettings(openai_api_key="sk-kwarg")
    assert reveal_secret(settings.openai_api_key) == "sk-kwarg"


def test_ollama_base_url_reads_unprefixed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    settings = RagSettings()
    assert settings.ollama_base_url == "http://localhost:11434/v1"


def test_extra_env_vars_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RUNIC_RAG_TOTALLY_UNKNOWN", "x")
    # Should not raise despite the unknown variable.
    RagSettings()


_RENAMED = [
    ("top_passages", "top_chunks"),
    ("passages_per_document", "chunks_per_document"),
]


@pytest.mark.parametrize(("old", "new"), _RENAMED)
def test_an_old_name_is_refused_as_a_variable(
    monkeypatch: pytest.MonkeyPatch, old: str, new: str
) -> None:
    monkeypatch.setenv(f"RUNIC_RAG_{old.upper()}", "5")
    with pytest.raises(ConfigError, match=f"RUNIC_RAG_{new.upper()}"):
        RagSettings()


@pytest.mark.parametrize(("old", "new"), _RENAMED)
def test_an_old_name_is_refused_in_an_env_file(
    tmp_path: Path, old: str, new: str
) -> None:
    file = tmp_path / ".env"
    file.write_text(f"RUNIC_RAG_{old.upper()}=5\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=f"RUNIC_RAG_{new.upper()}"):
        RagSettings(_env_file=file)


@pytest.mark.parametrize(("old", "new"), _RENAMED)
def test_an_old_name_is_refused_as_an_argument(old: str, new: str) -> None:
    changes: dict[str, Any] = {old: 5}
    with pytest.raises(ConfigError, match=new):
        RagSettings(**changes)


def test_a_setting_that_no_longer_exists_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RUNIC_RAG_PDF_BACKEND", "pymupdf")
    with pytest.raises(ConfigError, match=r"Docling.*RUNIC_RAG_PDF_BACKEND"):
        RagSettings()


def test_the_reader_can_be_chosen(monkeypatch: pytest.MonkeyPatch) -> None:
    assert RagSettings().reader == "docling"
    monkeypatch.setenv("RUNIC_RAG_READER", "unknown")
    with pytest.raises(ValidationError, match="docling"):
        RagSettings()


def test_a_variable_of_another_program_is_no_old_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TOP_PASSAGES", "5")
    assert RagSettings().top_chunks is None


def test_load_settings_returns_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("runic.rag.config.load_dotenv", lambda *a, **k: False)
    settings = load_settings()
    assert isinstance(settings, RagSettings)
    assert settings.backend == "falkordb"


def test_secrets_are_masked_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-leak-me")
    settings = RagSettings(neo4j_password="pw-leak-me")

    text = repr(settings) + str(settings.model_dump())
    assert "sk-leak-me" not in text
    assert "pw-leak-me" not in text


def test_reveal_secret_handles_unset() -> None:
    assert reveal_secret(None) == ""
