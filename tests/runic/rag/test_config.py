"""Unit tests for RagSettings and load_settings (no network, no .env on disk)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from runic.rag.core.config import RagSettings, load_settings, reveal_secret
from runic.rag.core.exceptions import ConfigError

pytestmark = pytest.mark.usefixtures("clean_rag_env")


def test_defaults_mirror_env_example() -> None:
    settings = RagSettings()
    assert settings.llm.provider == "openai"
    assert settings.llm.model == "gpt-5.4-nano"
    assert settings.embedding.provider == "openai"
    assert settings.embedding.model == "text-embedding-3-small"
    assert settings.embedding.dim == 1536
    assert settings.embedding.batch_size == 128
    assert settings.database.backend == "falkordb"
    assert settings.database.connection() == {
        "host": "localhost",
        "port": 6379,
        "graph": "runic_rag",
    }
    assert settings.chunking.size == 1200
    assert settings.chunking.overlap == 200
    assert settings.embedding.context == "title_and_section"
    assert settings.resolution.threshold == pytest.approx(0.92)
    assert settings.resolution.tiebreak_low == pytest.approx(0.82)
    assert settings.resolution.tiebreak_high == pytest.approx(0.92)
    assert settings.resolution.llm_tiebreak is False
    assert settings.limits.concurrency == 8
    assert settings.limits.requests_per_minute == 0
    assert settings.limits.max_llm_calls == 0
    assert settings.limits.max_tokens == 0
    assert settings.extractor.gleaning_passes is None
    assert settings.cache_dir == ".cache/runic-rag"
    assert settings.retrieval.max_hops == 2
    assert settings.retrieval.top_k == 10


def test_defaults_for_optional_credentials() -> None:
    settings = RagSettings()
    assert settings.llm.api_key is None
    assert settings.llm.base_url is None
    assert settings.database.uri is None
    assert settings.database.password is None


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
    with pytest.raises(ConfigError, match=f"RUNIC_RAG_RETRIEVAL__{new.upper()}"):
        RagSettings()


@pytest.mark.parametrize(("old", "new"), _RENAMED)
def test_an_old_name_is_refused_in_an_env_file(
    tmp_path: Path, old: str, new: str
) -> None:
    file = tmp_path / ".env"
    file.write_text(f"RUNIC_RAG_{old.upper()}=5\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=f"RUNIC_RAG_RETRIEVAL__{new.upper()}"):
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
    assert RagSettings().retrieval.top_chunks == 20


def test_load_settings_returns_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "runic.rag.core.config.settings.load_dotenv", lambda *a, **k: False
    )
    settings = load_settings()
    assert isinstance(settings, RagSettings)
    assert settings.database.backend == "falkordb"


def test_secrets_are_masked_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-leak-me")
    settings = RagSettings(database={"password": "pw-leak-me"})

    text = repr(settings) + str(settings.model_dump())
    assert "sk-leak-me" not in text
    assert "pw-leak-me" not in text


def test_reveal_secret_handles_unset() -> None:
    assert reveal_secret(None) == ""
