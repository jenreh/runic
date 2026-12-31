"""Unit tests for how :class:`~runic.rag.facade.GraphRAG` is put together."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from runic.rag.core.config import RagSettings
from runic.rag.core.exceptions import ReadingError
from runic.rag.facade import GraphRAG
from runic_openai import OllamaEmbedder, OpenAIEmbedder
from tests.runic.rag.fakes import CloudReader
from tests.runic.rag.settings_helpers import changed


def test_the_facade_builds_the_embedder_that_the_settings_name() -> None:
    openai = RagSettings()
    ollama = RagSettings(embedding={"provider": "ollama", "model": "m", "dim": 4})

    assert isinstance(GraphRAG._build_embedder(openai), OpenAIEmbedder)
    assert isinstance(GraphRAG._build_embedder(ollama), OllamaEmbedder)


def test_the_settings_can_name_the_ontology_file(
    rag_settings: RagSettings,
) -> None:
    """So the command line works with typed graphs too."""
    path = Path(__file__).parent / "data" / "pump-station.ontology.yaml"
    settings = changed(rag_settings, ontology_file=str(path))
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


def test_with_defaults_takes_a_detector_and_a_summarizer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class Detector:
        def detect(self, edges: Any, *, max_size: int) -> list[Any]:  # noqa: ARG002
            return []

    class Summarizer:
        fingerprint = "mine|1"

        def summarize(self, facts: Any) -> Any:  # noqa: ARG002
            return None

    given: dict[str, Any] = {}
    init = GraphRAG.__init__

    def record(self: GraphRAG, *args: Any, **kwargs: Any) -> None:
        given.update(kwargs)
        init(self, *args, **kwargs)

    monkeypatch.setattr(GraphRAG, "__init__", record)
    detector, summarizer = Detector(), Summarizer()

    GraphRAG.with_defaults(
        object(),
        settings=RagSettings(cache_dir=str(tmp_path)),
        detector=detector,
        summarizer=summarizer,
    )

    assert given["detector"] is detector
    assert given["summarizer"] is summarizer
