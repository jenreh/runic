"""Unit tests for :class:`~runic.rag.facade.GraphRAG` construction helpers.

These need no live backend and make no network calls — both embedder
constructors only build a (lazy) OpenAI-compatible client object. They pin the
``embedding_provider`` dispatch so the batteries-included path can run fully
offline against Ollama.

Field values are forced via ``model_copy`` rather than the constructor so the
tests are deterministic regardless of any ambient ``.env`` / ``OPENAI_API_KEY``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import SecretStr

from runic.rag.adapters import OllamaEmbedder, OpenAIEmbedder
from runic.rag.config import RagSettings
from runic.rag.exceptions import ConfigError, ReadingError
from runic.rag.facade import GraphRAG
from tests.runic.rag.fakes import CloudReader


def test_build_embedder_selects_ollama() -> None:
    """``embedding_provider='ollama'`` builds an OllamaEmbedder (no OpenAI key)."""
    settings = RagSettings().model_copy(
        update={"embedding_provider": "ollama", "openai_api_key": None}
    )

    embedder = GraphRAG._build_embedder(settings)

    assert isinstance(embedder, OllamaEmbedder)


def test_build_embedder_defaults_to_openai() -> None:
    """The default embedding provider stays OpenAI."""
    settings = RagSettings().model_copy(
        update={"embedding_provider": "openai", "openai_api_key": SecretStr("sk-test")}
    )

    embedder = GraphRAG._build_embedder(settings)

    assert isinstance(embedder, OpenAIEmbedder)


def test_build_embedder_openai_still_requires_key() -> None:
    """Selecting the OpenAI embedder without a key fails fast (unchanged contract)."""
    settings = RagSettings().model_copy(
        update={"embedding_provider": "openai", "openai_api_key": None}
    )

    with pytest.raises(ConfigError):
        GraphRAG._build_embedder(settings)


def test_the_settings_can_name_the_ontology_file(
    rag_settings: RagSettings,
) -> None:
    """So the command line works with typed graphs too."""
    path = Path(__file__).parent / "data" / "pump-station.ontology.yaml"
    settings = rag_settings.model_copy(update={"ontology_file": str(path)})
    rag = GraphRAG.with_defaults(object(), settings=settings)
    assert rag.ontology.spec is not None
    assert rag.ontology.spec.id == "pump-station"


def test_the_facade_passes_the_reader_on(
    rag_settings: RagSettings, tmp_path: Path
) -> None:
    """So an application can use a service of its own with the default stack."""
    page = tmp_path / "page.html"
    page.write_text("<p>", encoding="utf-8")
    reader = CloudReader(fails=True)
    rag = GraphRAG.with_defaults(object(), settings=rag_settings, reader=reader)

    with pytest.raises(ReadingError):
        rag.ingest_document(page)
