"""Unit tests for the local embedder and the provider independence (no network)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from runic.rag.core.config import RagSettings
from runic.rag.core.exceptions import ConfigError, RagError
from runic.rag.ingestion.local_embedding import SentenceTransformerEmbedder
from tests.runic.rag.settings_helpers import grouped

pytestmark = pytest.mark.usefixtures("clean_rag_env")


class _FakeModel:
    def __init__(self, dim: int = 1024, error: Exception | None = None) -> None:
        self.dim = dim
        self.error = error
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def encode(self, inputs: list[str], **kwargs: Any) -> list[list[float]]:
        if self.error:
            raise self.error
        self.calls.append((inputs, kwargs))
        return [[1.0] * self.dim for _ in inputs]


def _settings(**kwargs: Any) -> RagSettings:
    return RagSettings(**grouped(embedding_provider="sentence-transformers", **kwargs))


def test_local_provider_defaults_to_bge_m3() -> None:
    settings = _settings()

    assert settings.embedding.model == "BAAI/bge-m3"
    assert settings.embedding.dim == 1024


def test_explicit_model_and_dimension_are_kept() -> None:
    settings = _settings(embedding_model="some/model", embedding_dim=768)

    assert (settings.embedding.model, settings.embedding.dim) == ("some/model", 768)


def test_anthropic_embeds_locally_by_default() -> None:
    settings = RagSettings(llm={"provider": "anthropic"})

    assert settings.embedding.provider == "sentence-transformers"
    assert settings.embedding.model == "BAAI/bge-m3"


def test_anthropic_keeps_an_explicit_embedding_provider() -> None:
    settings = RagSettings(
        llm={"provider": "anthropic"}, embedding={"provider": "openai"}
    )

    assert settings.embedding.model == "text-embedding-3-small"


def test_openai_can_use_the_local_embedder() -> None:
    settings = _settings(llm_provider="openai")

    assert settings.embedding.model == "BAAI/bge-m3"


def test_queries_and_documents_get_their_prefix() -> None:
    model = _FakeModel()
    embedder = SentenceTransformerEmbedder(
        _settings(
            embedding_query_prefix="query: ",
            embedding_document_prefix="passage: ",
        ),
        model=model,
    )

    embedder.embed("Frage")
    embedder.embed_batch(["Text"])

    assert [kwargs["prompt"] for _, kwargs in model.calls] == ["query: ", "passage: "]
    assert all(kwargs["normalize_embeddings"] for _, kwargs in model.calls)


def test_empty_batch_does_not_call_the_model() -> None:
    model = _FakeModel()

    assert SentenceTransformerEmbedder(_settings(), model=model).embed_batch([]) == []
    assert model.calls == []


def test_wrong_dimension_names_the_setting() -> None:
    embedder = SentenceTransformerEmbedder(_settings(), model=_FakeModel(dim=768))

    with pytest.raises(RagError, match="RUNIC_RAG_EMBEDDING__DIM=768"):
        embedder.embed("Frage")


def test_model_error_becomes_rag_error() -> None:
    model = _FakeModel(error=RuntimeError("out of memory"))

    with pytest.raises(RagError, match="out of memory"):
        SentenceTransformerEmbedder(_settings(), model=model).embed("Frage")


def test_missing_package_names_the_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)

    embedder = SentenceTransformerEmbedder(_settings(embedding_model="not/installed"))

    with pytest.raises(ConfigError, match="graphrag-local-embeddings"):
        embedder.embed("Frage")


@pytest.mark.parametrize(
    "leftover",
    [{"embedding_model": "text-embedding-3-large"}, {"embedding_dim": 1536}],
)
def test_leftover_openai_settings_are_named(leftover: dict[str, Any]) -> None:
    with pytest.raises(ConfigError, match="RUNIC_RAG_EMBEDDING__PROVIDER=openai"):
        RagSettings(**grouped(llm_provider="anthropic", **leftover))


def test_an_empty_prefix_keeps_the_default_prompt_of_the_model() -> None:
    model = _FakeModel()

    SentenceTransformerEmbedder(_settings(), model=model).embed("Frage")

    assert model.calls[0][1]["prompt"] is None


def test_the_fingerprint_follows_the_dimension_and_the_prefix() -> None:
    prints = {
        SentenceTransformerEmbedder(_settings(**kwargs)).fingerprint
        for kwargs in (
            {},
            {"embedding_dim": 768},
            {"embedding_document_prefix": "passage: "},
        )
    }

    assert len(prints) == 3


def test_anthropic_stack_imports_without_openai(tmp_path: Path) -> None:
    code = """
import sys
sys.modules["openai"] = None
from runic.rag.adapters import build_chat_model
from runic.rag.core.config import RagSettings
build_chat_model(RagSettings(llm={"provider": "anthropic", "api_key": "x"}))
"""
    env = {**os.environ, "ANTHROPIC_API_KEY": "x"}

    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        capture_output=True,
        check=False,
        cwd=tmp_path,  # without the .env of the developer
        env=env,
        text=True,
    )

    assert result.returncode == 0, result.stderr
