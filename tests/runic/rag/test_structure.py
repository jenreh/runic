"""The layout of ``runic.rag``: one package per feature, and the old import paths."""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

import runic.rag

_ROOT = Path(runic.rag.__file__).parent

_SLICES = (
    "core",
    "ontology",
    "documents",
    "extraction",
    "versions",
    "ingestion",
    "retrieval",
    "corrections",
    "graph",
)

# The command line and the facade, then the modules that only keep a public path.
_TOP_LEVEL = {
    "__init__.py",
    "__main__.py",
    "cli.py",
    "facade.py",
    "concurrency.py",
    "config.py",
    "domain.py",
    "exceptions.py",
    "models.py",
    "ontology_file.py",
    "ports.py",
    "store.py",
}


def test_every_module_belongs_to_a_feature() -> None:
    modules = {path.name for path in _ROOT.glob("*.py")}
    assert modules <= _TOP_LEVEL, sorted(modules - _TOP_LEVEL)


@pytest.mark.parametrize("name", _SLICES)
def test_each_feature_is_a_package(name: str) -> None:
    assert (_ROOT / name / "__init__.py").is_file()


@pytest.mark.parametrize(
    ("public", "home", "name"),
    [
        ("domain", "core.domain", "Chunk"),
        ("exceptions", "core.exceptions", "ConfigError"),
        ("concurrency", "core.concurrency", "BudgetGuard"),
        ("config", "core.config", "RagSettings"),
        ("config", "core.config", "load_settings"),
        ("config", "core.config", "LLMSettings"),
        ("models", "ontology.models", "Entity"),
        ("ontology", "ontology.ontology", "Ontology"),
        ("ontology_file", "ontology.file", "load_ontology"),
        ("ports", "core.ports", "GraphStore"),
        ("ports", "documents.ports", "Chunker"),
        ("ports", "extraction.ports", "Extractor"),
        ("ports", "versions.ports", "DocumentStore"),
        ("ports", "ingestion.ports", "ContentWriter"),
        ("ports", "retrieval.ports", "Retriever"),
        ("store", "graph.store", "GraphStore"),
        ("services", "ingestion.report", "IngestionReport"),
        ("services.ingestion", "ingestion.report", "IngestionReport"),
        ("services.ingestion", "ingestion.service", "IngestionService"),
        ("adapters", "documents.chunking", "BlockChunker"),
        ("adapters.documents", "documents.parsing", "read_document"),
    ],
)
def test_the_public_path_gives_the_same_object(
    public: str, home: str, name: str
) -> None:
    moved = getattr(importlib.import_module(f"runic.rag.{home}"), name)
    kept = getattr(importlib.import_module(f"runic.rag.{public}"), name)
    assert kept is moved


def test_the_old_ports_module_still_exports_every_port() -> None:
    from runic.rag import ports

    homes = (
        "communities",
        "core",
        "documents",
        "extraction",
        "versions",
        "ingestion",
        "retrieval",
    )
    moved = set()
    for home in homes:
        moved.update(importlib.import_module(f"runic.rag.{home}.ports").__all__)
    assert set(ports.__all__) == moved
