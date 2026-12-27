"""Unit tests for the local embedder and the provider independence (no network)."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

import pytest

from runic.rag.adapters.local_embedding import SentenceTransformerEmbedder
from runic.rag.config import RagSettings
from runic.rag.exceptions import ConfigError, RagError


@pytest.fixture(autouse=True)
def _clear_rag_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("RUNIC_RAG_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(
        "runic.rag.config.RagSettings.model_config",
        {**RagSettings.model_config, "env_file": None},
    )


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
    return RagSettings(embedding_provider="sentence-transformers", **kwargs)


def test_local_provider_defaults_to_bge_m3() -> None:
    settings = _settings()

    assert settings.embedding_model == "BAAI/bge-m3"
    assert settings.embedding_dim == 1024


def test_explicit_model_and_dimension_are_kept() -> None:
    settings = _settings(embedding_model="some/model", embedding_dim=768)

    assert (settings.embedding_model, settings.embedding_dim) == ("some/model", 768)


def test_anthropic_embeds_locally_by_default() -> None:
    settings = RagSettings(llm_provider="anthropic")

    assert settings.embedding_provider == "sentence-transformers"
    assert settings.embedding_model == "BAAI/bge-m3"


def test_anthropic_keeps_an_explicit_embedding_provider() -> None:
    settings = RagSettings(llm_provider="anthropic", embedding_provider="openai")

    assert settings.embedding_model == "text-embedding-3-small"


def test_openai_can_use_the_local_embedder() -> None:
    settings = _settings(llm_provider="openai")

    assert settings.embedding_model == "BAAI/bge-m3"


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

    with pytest.raises(RagError, match="RUNIC_RAG_EMBEDDING_DIM=768"):
        embedder.embed("Frage")


def test_model_error_becomes_rag_error() -> None:
    model = _FakeModel(error=RuntimeError("out of memory"))

    with pytest.raises(RagError, match="out of memory"):
        SentenceTransformerEmbedder(_settings(), model=model).embed("Frage")


def test_missing_package_names_the_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)

    with pytest.raises(ConfigError, match="graphrag-local-embeddings"):
        SentenceTransformerEmbedder(_settings())


def test_anthropic_stack_imports_without_openai() -> None:
    code = """
import sys
sys.modules["openai"] = None
from runic.rag.adapters import build_chat_model
from runic.rag.config import RagSettings
build_chat_model(RagSettings(llm_provider="anthropic", anthropic_api_key="x"))
"""
    env = {**os.environ, "ANTHROPIC_API_KEY": "x"}

    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )

    assert result.returncode == 0, result.stderr
