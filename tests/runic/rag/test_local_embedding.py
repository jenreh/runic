"""Unit tests for the local embedder and the provider independence (no network)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from runic.rag.core.config import EmbeddingSettings, RagSettings
from runic.rag.core.exceptions import RagError
from runic_local import SentenceTransformerEmbedder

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


def _embedding(**values: Any) -> EmbeddingSettings:
    given = {"provider": "sentence-transformers", **values}
    return RagSettings.model_validate({"embedding": given}).embedding


def test_the_default_is_bge_m3() -> None:
    settings = RagSettings(embedding={"provider": "sentence-transformers"}).embedding

    assert (settings.model, settings.dim) == ("BAAI/bge-m3", 1024)


def test_the_chat_model_does_not_decide_the_embedder() -> None:
    settings = RagSettings(llm={"provider": "anthropic"})

    assert settings.embedding.provider == "openai"  # as the variable says


def test_queries_and_documents_get_their_prefix() -> None:
    model = _FakeModel()
    embedder = SentenceTransformerEmbedder(
        _embedding(
            query_prefix="query: ",
            document_prefix="passage: ",
        ),
        model=model,
    )

    embedder.embed("Frage")
    embedder.embed_batch(["Text"])

    assert [kwargs["prompt"] for _, kwargs in model.calls] == ["query: ", "passage: "]
    assert all(kwargs["normalize_embeddings"] for _, kwargs in model.calls)


def test_empty_batch_does_not_call_the_model() -> None:
    model = _FakeModel()

    assert SentenceTransformerEmbedder(_embedding(), model=model).embed_batch([]) == []
    assert model.calls == []


def test_wrong_dimension_names_the_setting() -> None:
    embedder = SentenceTransformerEmbedder(_embedding(), model=_FakeModel(dim=768))

    with pytest.raises(RagError, match="RUNIC_RAG_EMBEDDING__DIM=768"):
        embedder.embed("Frage")


def test_model_error_becomes_rag_error() -> None:
    model = _FakeModel(error=RuntimeError("out of memory"))

    with pytest.raises(RagError, match="out of memory"):
        SentenceTransformerEmbedder(_embedding(), model=model).embed("Frage")


def test_an_empty_prefix_keeps_the_default_prompt_of_the_model() -> None:
    model = _FakeModel()

    SentenceTransformerEmbedder(_embedding(), model=model).embed("Frage")

    assert model.calls[0][1]["prompt"] is None


def test_the_fingerprint_follows_the_dimension_and_the_prefix() -> None:
    changes: list[dict[str, Any]] = [{}, {"dim": 768}, {"document_prefix": "passage: "}]
    prints = {
        SentenceTransformerEmbedder(_embedding(**kwargs)).fingerprint
        for kwargs in changes
    }

    assert len(prints) == 3


def test_anthropic_stack_imports_without_openai(tmp_path: Path) -> None:
    code = """
import sys
sys.modules["openai"] = None
from runic.rag.adapters import build_chat_model
from runic.rag.core.config import RagSettings
build_chat_model(RagSettings(llm={"provider": "anthropic"}))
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
