"""How the packages of the providers and readers plug into ``runic.rag``."""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Iterator
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import yaml
from appkit_commons.configuration.base import BaseConfig
from appkit_commons.configuration.configuration import ApplicationConfig
from appkit_commons.configuration.yaml import YamlConfigReader
from appkit_commons.registry import ServiceRegistry, service_registry
from pydantic_ai import NativeOutput
from pydantic_ai.models.test import TestModel
from pydantic_settings import SettingsConfigDict

import runic.rag
from runic.rag import Embedder, GraphRAG, RagSettings
from runic.rag.core.config import EmbeddingSettings, LLMSettings, load_settings
from runic.rag.core.exceptions import ConfigError, ReadingError
from runic.rag.core.injection import injected
from runic.rag.core.llm import build_chat_model, output_form
from runic.rag.core.plugins import CHAT_MODELS, EMBEDDERS, ChatPlugin, EmbedderPlugin
from runic.rag.documents.parsing import read_document
from runic.rag.documents.ports import Chunker, DocumentReader, FigureDescriber
from runic.rag.documents.readers import READERS, make_reader
from runic.rag.extraction.ports import Extractor
from runic.rag.retrieval.ports import QuestionReader, Synthesizer
from runic_anthropic import AnthropicSettings
from runic_anthropic import chat as anthropic_chat
from runic_docling import DoclingReader, DoclingSettings
from runic_openai import OpenAISettings
from runic_openai import embedding as openai_embedding
from tests.runic.rag.fakes import CloudReader, FakeEmbedder

pytestmark = pytest.mark.usefixtures("clean_rag_env")


# ── A package that runic does not know ───────────────────────────────────────


class AcmeSettings(BaseConfig):
    """A section of its own, which the core knows nothing about."""

    model_config = SettingsConfigDict(env_prefix="ACME_")

    region: str = "eu"


def acme_settings() -> AcmeSettings:
    return injected(AcmeSettings) or AcmeSettings()


ACME_CHAT = ChatPlugin(
    model="acme-1",
    build=lambda llm: TestModel(model_name=f"{llm.model}@{acme_settings().region}"),
    output_form=NativeOutput,
)
ACME_EMBEDDER = EmbedderPlugin(
    model="acme-e", dim=7, build=lambda embedding: FakeEmbedder(embedding.dim)
)


def acme_reader(*, pictures: bool) -> CloudReader:
    return CloudReader(version="with pictures" if pictures else "plain")


@pytest.fixture
def acme(monkeypatch: pytest.MonkeyPatch) -> None:
    for group, target in (
        (CHAT_MODELS, "ACME_CHAT"),
        (EMBEDDERS, "ACME_EMBEDDER"),
        (READERS, "acme_reader"),
    ):
        entry = EntryPoint("acme", f"{__name__}:{target}", group.name)
        monkeypatch.setitem(group.installed, "acme", entry)


@pytest.mark.usefixtures("acme")
def test_a_new_provider_brings_its_model_and_dimension() -> None:
    settings = RagSettings(
        llm={"provider": "acme"}, embedding={"provider": "acme", "dim": 9}
    )

    assert settings.llm.model == "acme-1"
    assert (settings.embedding.model, settings.embedding.dim) == ("acme-e", 9)


@pytest.mark.usefixtures("acme")
def test_a_provider_reads_a_section_of_its_own(
    monkeypatch: pytest.MonkeyPatch, registry: ServiceRegistry
) -> None:
    settings = RagSettings(llm={"provider": "acme"})

    monkeypatch.setenv("ACME_REGION", "us")
    assert build_chat_model(settings).model_name == "acme-1@us"
    registry.register(AcmeSettings(region="asia"))
    assert build_chat_model(settings).model_name == "acme-1@asia"


@pytest.mark.usefixtures("acme")
def test_a_new_provider_says_how_to_ask_its_model() -> None:
    settings = RagSettings(llm={"provider": "acme"})

    assert isinstance(output_form(settings, dict), NativeOutput)
    assert output_form(settings, str) is str


def test_an_empty_value_means_the_default() -> None:
    settings = RagSettings(llm={"provider": "openai", "model": None})

    assert settings.llm.model == "gpt-5.4-nano"


def test_the_core_settings_hold_nothing_of_a_provider() -> None:
    assert set(LLMSettings.model_fields) == {"provider", "model"}
    assert not {"api_key", "base_url"} & set(EmbeddingSettings.model_fields)


@pytest.mark.usefixtures("acme")
def test_the_facade_uses_the_embedder_of_a_plugin() -> None:
    assert isinstance(
        GraphRAG._build_embedder(RagSettings(embedding={"provider": "acme"})),
        FakeEmbedder,
    )


@pytest.mark.usefixtures("acme")
def test_the_reader_of_the_settings_reads_the_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_self: CloudReader, path: Path) -> None:
        raise ReadingError(path, "read by acme")

    monkeypatch.setattr(CloudReader, "read", refuse)
    manual = tmp_path / "manual.html"
    manual.write_text("<h1>Pump</h1>", encoding="utf-8")
    rag = GraphRAG.with_defaults(
        driver=object(),
        settings=RagSettings(reader="acme", cache_dir=""),
        extractor=MagicMock(),
        embedder=MagicMock(),
        synthesizer=MagicMock(),
    )

    with pytest.raises(ReadingError, match="read by acme"):
        rag.ingest_document(manual)


@pytest.mark.usefixtures("acme")
def test_a_reader_is_told_whether_pictures_are_needed() -> None:
    plain, pictures = make_reader("acme"), make_reader("acme", pictures=True)

    assert plain.fingerprint != pictures.fingerprint


# ── Packages that are not installed ──────────────────────────────────────────


@pytest.fixture
def nothing_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    for group in (CHAT_MODELS, EMBEDDERS, READERS):
        monkeypatch.setattr(group, "installed", {})


@pytest.fixture
def nothing_chosen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RUNIC_RAG_LLM__PROVIDER")
    monkeypatch.delenv("RUNIC_RAG_EMBEDDING__PROVIDER")


@pytest.mark.usefixtures("acme", "nothing_chosen")
def test_no_provider_is_chosen_by_itself() -> None:
    settings = RagSettings()

    with pytest.raises(ConfigError, match=r"RUNIC_RAG_LLM__PROVIDER.*acme.*openai"):
        build_chat_model(settings)
    with pytest.raises(ConfigError, match=r"RUNIC_RAG_EMBEDDING__PROVIDER.*acme"):
        GraphRAG._build_embedder(settings)


@pytest.mark.parametrize("group", ["llm", "embedding"])
def test_a_provider_that_is_not_installed_is_refused(group: str) -> None:
    with pytest.raises(ConfigError, match=r"'opnai' is not installed.*openai"):
        RagSettings(**{group: {"provider": "opnai"}})


@pytest.mark.usefixtures("nothing_installed", "nothing_chosen")
def test_the_pipeline_needs_no_package_if_its_parts_are_given() -> None:
    rag = GraphRAG.with_defaults(
        driver=object(),
        settings=RagSettings(),
        extractor=MagicMock(),
        embedder=MagicMock(),
        synthesizer=MagicMock(),
    )

    assert isinstance(rag, GraphRAG)


@pytest.mark.usefixtures("nothing_installed")
def test_plain_text_needs_no_reader(tmp_path: Path) -> None:
    notes = tmp_path / "notes.txt"
    notes.write_text("A pump.", encoding="utf-8")

    assert [b.text for b in read_document(notes).blocks] == ["A pump."]


@pytest.mark.usefixtures("nothing_installed")
def test_another_file_names_the_reader_package(tmp_path: Path) -> None:
    manual = tmp_path / "manual.md"
    manual.write_text("# Pump", encoding="utf-8")

    with pytest.raises(ReadingError, match=r"manual\.md .*RUNIC_RAG_READER"):
        read_document(manual)


# ── The packages of this repository ──────────────────────────────────────────


def test_reading_the_settings_loads_no_library_of_a_provider(tmp_path: Path) -> None:
    code = """
import sys
from runic.rag import RagSettings
from runic.rag.documents.readers import make_reader
for provider in ("openai", "ollama", "anthropic"):
    RagSettings(llm={"provider": provider})
make_reader()
heavy = ("openai", "anthropic", "sentence_transformers", "docling", "torch")
print([name for name in heavy if name in sys.modules])
"""
    result = subprocess.run(  # noqa: S603 - our own code
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
    )
    assert result.stdout.strip() == "[]"


@pytest.mark.usefixtures("acme")
def test_two_readers_need_a_choice() -> None:
    with pytest.raises(ConfigError, match=r"RUNIC_RAG_READER.*acme, docling"):
        make_reader()


# ── The service registry of appkit-commons ───────────────────────────────────


@pytest.fixture
def registry() -> Iterator[ServiceRegistry]:
    services = service_registry()
    saved = services.snapshot()
    yield services
    services.restore(saved)


def test_a_registered_port_is_used_in_place_of_the_plugin(
    registry: ServiceRegistry,
) -> None:
    ours, given = FakeEmbedder(3), FakeEmbedder(4)
    registry.register_as(Embedder, ours)
    parts: dict[str, Any] = {
        "driver": object(),
        "settings": RagSettings(),
        "extractor": MagicMock(),
        "synthesizer": MagicMock(),
    }

    assert GraphRAG.with_defaults(**parts)._ingestion._embedder is ours
    rag = GraphRAG.with_defaults(**parts, embedder=given)
    assert rag._ingestion._embedder is given


def test_every_replaceable_port_can_come_from_the_registry(
    registry: ServiceRegistry,
) -> None:
    ports: dict[str, type] = {
        "chunker": Chunker,
        "extractor": Extractor,
        "embedder": Embedder,
        "synthesizer": Synthesizer,
        "questions": QuestionReader,
        "reader": DocumentReader,
        "describer": FigureDescriber,
    }
    ours = {name: MagicMock() for name in ports}
    for name, port in ports.items():
        registry.register_as(port, ours[name])
    built: dict[str, Any] = {}

    class Recorder(GraphRAG):
        def __init__(self, _store: Any, **parts: Any) -> None:
            built.update(parts)

    Recorder.with_defaults(object(), settings=RagSettings())

    assert {name: built[name] for name in ports} == ours


def test_an_application_puts_the_sections_of_the_packages_side_by_side(
    registry: ServiceRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    class AppConfig(ApplicationConfig):
        rag: RagSettings
        openai: OpenAISettings
        anthropic: AnthropicSettings
        docling: DoclingSettings

    config = yaml.safe_load("""
profile: local
app:
  version: "1"
  name: a
  logging: l
  rag:
    llm: {provider: anthropic}
    embedding: {provider: openai}
  openai: {api_key: openai-key, base_url: "https://gateway.example/v1"}
  anthropic: {api_key: claude-key}
  docling: {ocr: true}
""")
    monkeypatch.setattr(
        YamlConfigReader, "read_and_merge_files", lambda *_a, **_k: config
    )
    for group in ("LLM", "EMBEDDING"):
        monkeypatch.delenv(f"RUNIC_RAG_{group}__PROVIDER")
    for package in (openai_embedding, anthropic_chat):
        name = "OpenAI" if package is openai_embedding else "AnthropicProvider"
        monkeypatch.setattr(package, name, MagicMock())

    registry.configure(AppConfig)
    settings = load_settings()
    GraphRAG._build_embedder(settings)
    monkeypatch.setattr(anthropic_chat, "AnthropicModel", MagicMock())
    build_chat_model(settings)

    openai_embedding.OpenAI.assert_called_once_with(  # ty: ignore[missing-attribute]
        api_key="openai-key", base_url="https://gateway.example/v1"
    )
    anthropic_chat.AnthropicProvider.assert_called_once_with(  # ty: ignore[missing-attribute]
        api_key="claude-key", base_url=None
    )
    assert '"ocr":true' in DoclingReader().fingerprint


# ── What stays out of the core ───────────────────────────────────────────────


def test_the_core_has_no_code_of_a_provider_or_reader() -> None:
    """Defaults, variables and libraries of a plugin are in its own package."""
    foreign = re.compile(
        r"runic[._](rag\.)?(openai|anthropic|docling|local)\b"
        r"|OPENAI_|ANTHROPIC_|OLLAMA_|RUNIC_DOCLING_"
        r"|sentence_transformers|SentenceTransformer|DoclingReader|OpenAIEmbedder"
        r"|gpt-|claude-|text-embedding-|bge-m3"
        r"|[\"']((sentence-)?transformers|openai|ollama|anthropic|docling)[\"']"
    )
    package = Path(runic.rag.__file__).parent
    found = [
        f"{path.relative_to(package)}: {line.strip()}"
        for path in package.rglob("*.py")
        for line in path.read_text(encoding="utf-8").splitlines()
        if foreign.search(line)
    ]
    assert not found
