"""Pytest fixtures for the runic.rag test suite.

Unit tests need only :func:`rag_settings`. Live-backend tests use
:func:`falkordb_driver`, which connects to a real FalkorDB on localhost:6379
with a random graph name and is marked ``integration``; it skips when the
server is unreachable and tears the graph down afterwards.
"""

from __future__ import annotations

import logging
import os
import secrets
from collections.abc import Iterator
from pathlib import Path

import pytest

from runic.rag.core.config import RagSettings

__all__ = ["falkordb_driver", "rag_settings"]


def pytest_runtest_setup(item: pytest.Item) -> None:
    """Skip a test that would have to download the models of Docling."""
    if item.get_closest_marker("docling_models") and not _has_docling_models():
        pytest.skip("the models of Docling are not on this machine")


def _has_docling_models() -> bool:
    if os.environ.get("DOCLING_ARTIFACTS_PATH"):
        return True
    from huggingface_hub.constants import HF_HUB_CACHE

    names = ("docling-layout-heron", "docling-models")
    folders = [Path(HF_HUB_CACHE, f"models--docling-project--{n}") for n in names]
    return all(folder.exists() for folder in folders)


@pytest.fixture
def rag_settings(tmp_path: Path) -> RagSettings:
    """A small, deterministic settings object for unit tests (no network)."""
    graph = f"rag_test_{secrets.token_hex(8)}"
    return RagSettings(
        _env_file=None,
        cache_dir=str(tmp_path / "rag-cache"),
        extractor={"gleaning_passes": 0},
        embedding={"dim": 16},
        database={
            "backend": "falkordb",
            "host": "localhost",
            "port": 6379,
            "graph": graph,
        },
    )


@pytest.fixture
def falkordb_driver() -> Iterator[object]:
    """A live FalkorDB driver on localhost:6379 with a random graph name.

    Skips when FalkorDB is unreachable; deletes the graph on teardown.
    Tests using this fixture should be marked ``@pytest.mark.integration``.
    """
    from runic.ogm.driver.factory import create_driver

    graph = f"rag_it_{secrets.token_hex(8)}"
    try:
        driver = create_driver("falkordb", host="localhost", port=6379, graph=graph)
        driver.execute("RETURN 1", {})
    except Exception as exc:  # noqa: BLE001 - any connection failure → skip
        pytest.skip(f"FalkorDB not reachable on localhost:6379: {exc}")

    try:
        yield driver
    finally:
        try:
            # Drop the whole graph key (not just its nodes) so test graphs do
            # not accumulate as empty keys on the shared FalkorDB instance.
            _db, graph = driver.falkordb_connection()  # ty: ignore[missing-attribute]
            graph.delete()
        except Exception as exc:  # noqa: BLE001 - best-effort teardown
            logging.getLogger(__name__).debug("Teardown graph delete failed: %s", exc)
        close = getattr(driver, "close", None)
        if callable(close):
            close()


@pytest.fixture(autouse=True)
def clean_rag_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove the variables of the settings and ignore ``.env``."""
    others = {"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OLLAMA_BASE_URL"}
    prefixes = ("RUNIC_RAG_", "RUNIC_OPENAI_", "RUNIC_OLLAMA_", "RUNIC_ANTHROPIC_")
    for key in list(os.environ):
        if key.startswith(prefixes) or key in others:
            monkeypatch.delenv(key, raising=False)
    # No provider is a default, and most tests do not care which one it is.
    monkeypatch.setenv("RUNIC_RAG_LLM__PROVIDER", "openai")
    monkeypatch.setenv("RUNIC_RAG_EMBEDDING__PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(
        "runic.rag.core.config.RagSettings.model_config",
        {**RagSettings.model_config, "env_file": None},
    )
    monkeypatch.setattr("runic.rag.core.config._base.dotenv_values", lambda _path: {})
