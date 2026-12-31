"""The example project ``examples/appkit-rag`` works with the current packages."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from appkit_rag import main
from dotenv import dotenv_values
from typer.testing import CliRunner

from runic.rag import Answer, Citation
from runic.rag.ingestion.report import FailedChunk, IngestionReport

PROJECT = Path(__file__).parents[2] / "examples" / "appkit-rag"
KEYS = {"ANTHROPIC_API_KEY": "key-of-anthropic", "OPENAI_API_KEY": "key-of-openai"}

# Prints what the parts of runic get, not only what the file says.
SHOW_SETTINGS = """
import json
from appkit_rag.configuration import configure
from runic.rag import load_settings
from runic.rag.core.llm import build_chat_model
from runic_anthropic.configuration import anthropic_settings
from runic_openai.configuration import openai_settings

configuration = configure()
rag = load_settings()
model = build_chat_model(rag)
print(json.dumps({
    "same_object": rag is configuration.app.rag,
    "chat": [model.system, model.model_name],
    "embedding": [rag.embedding.provider, rag.embedding.model, rag.embedding.dim],
    "database": rag.database.connection(),
    "anthropic_key": anthropic_settings().api_key.get_secret_value(),
    "openai_key": openai_settings().api_key.get_secret_value(),
}))
"""


def run_in_project(code: str, **variables: str) -> subprocess.CompletedProcess[str]:
    """Run *code* in the folder of the project, where appkit looks for the YAML file."""
    environment = {
        "PATH": os.environ["PATH"],
        "PYTHONPATH": "src",
        "PYTHON_DOTENV_DISABLED": "1",
        **variables,
    }
    return subprocess.run(  # noqa: S603 - fixed code of this test
        [sys.executable, "-c", code],
        cwd=PROJECT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def shown_settings(**variables: str) -> dict[str, Any]:
    result = run_in_project(SHOW_SETTINGS, **KEYS, **variables)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_the_yaml_file_configures_every_part() -> None:
    assert shown_settings() == {
        "same_object": True,
        "chat": ["anthropic", "claude-sonnet-5-6"],
        "embedding": ["openai", "text-embedding-3-small", 1536],
        "database": {"host": "localhost", "port": 6379, "graph": "appkit_rag"},
        "anthropic_key": "key-of-anthropic",
        "openai_key": "key-of-openai",
    }


def test_a_variable_wins_over_the_yaml_file() -> None:
    shown = shown_settings(APP__RAG__DATABASE__HOST="graph.internal")

    assert shown["database"]["host"] == "graph.internal"
    assert shown["database"]["graph"] == "appkit_rag"


def test_the_env_example_selects_the_local_profile_and_secret_store() -> None:
    example = {k: v or "" for k, v in dotenv_values(PROJECT / ".env.example").items()}
    keys = {"anthropic-api-key": "from-anthropic", "openai-api-key": "from-openai"}

    result = run_in_project(SHOW_SETTINGS, **{**example, **keys})

    assert example.items() >= {"PROFILES": "local", "SECRET_PROVIDER": "local"}.items()
    assert example.keys() >= keys.keys()
    assert result.stderr == ""  # the file of the profile exists
    shown = json.loads(result.stdout)
    assert shown["database"]["graph"] == "appkit_dev_rag"
    assert shown["anthropic_key"] == "from-anthropic"
    assert shown["openai_key"] == "from-openai"


def test_a_missing_key_is_named_without_a_traceback() -> None:
    result = run_in_project(SHOW_SETTINGS, OPENAI_API_KEY="key")

    assert result.returncode == 1
    assert "ANTHROPIC_API_KEY" in result.stderr
    assert "Traceback" not in result.stderr


class FakeRag:
    """Records the calls and answers with fixed values."""

    def __init__(self, report: IngestionReport | None = None) -> None:
        self.report = report or IngestionReport(chunks=2, entities=3, relations=1)
        self.ingested: list[str | None] = []
        self.has_schema = False

    def bootstrap_schema(self) -> None:
        self.has_schema = True

    def ingest_document(
        self, path: Path, *, source: str | None = None
    ) -> IngestionReport:
        assert self.has_schema
        self.ingested.append(source)
        return self.report

    def query(self, question: str) -> Answer:
        return Answer(
            text=f"Answer to: {question}",
            citations=[
                Citation(
                    chunk_id="c1",
                    source="a.txt",
                    text="The evidence\n\n" + "word " * 99,
                )
            ],
        )


def run_command(
    monkeypatch: pytest.MonkeyPatch, rag: FakeRag, *arguments: str
) -> tuple[int, str]:
    monkeypatch.setattr(main, "build_rag", lambda: rag)
    result = CliRunner().invoke(main.app, list(arguments))
    return result.exit_code, result.output


def test_ingest_reads_the_visible_files_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("b.txt", "a.txt", ".DS_Store"):
        (tmp_path / name).write_text("text", encoding="utf-8")
    (tmp_path / "folder").mkdir()
    rag = FakeRag()

    code, output = run_command(monkeypatch, rag, "ingest", str(tmp_path))

    assert code == 0
    assert rag.ingested == ["a.txt", "b.txt"]
    assert "a.txt: 2 chunks, 3 entities, 1 relations" in output


def test_ingest_fails_if_the_model_could_not_read_a_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.txt").write_text("text", encoding="utf-8")
    failed = FailedChunk(chunk_id="c1", source="a.txt", reason="cut off")
    rag = FakeRag(IngestionReport(chunks=2, failed=[failed]))

    code, output = run_command(monkeypatch, rag, "ingest", str(tmp_path))

    assert code == 1
    assert "1 chunks could not be read" in output


def test_ask_prints_the_answer_and_its_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    code, output = run_command(monkeypatch, FakeRag(), "ask", "Why?")

    assert code == 0
    assert "Answer to: Why?" in output
    source = output.splitlines()[-1]
    assert source.startswith("  [a.txt] The evidence word")
    assert source.endswith("...")
