"""The commands hand everything to the facade and report what is missing."""

from __future__ import annotations

from typing import Any

import pytest
from typer.testing import CliRunner

from runic.rag import cli
from runic.rag.domain import FailedChunk
from runic.rag.services import IngestionReport


class _Project:
    """Records which file was ingested under which source."""

    def __init__(self, report: IngestionReport | None = None) -> None:
        self.read: list[tuple[str, str | None]] = []
        self.report = report or IngestionReport(chunks=3)

    def ingest_document(self, path: str, *, source: str | None = None) -> Any:
        self.read.append((path, source))
        return self.report

    def extract_missing(self) -> IngestionReport:
        return self.report


@pytest.mark.parametrize(
    ("options", "source"), [([], None), (["--source", "manual.pdf"], "manual.pdf")]
)
def test_ingest_reads_the_structure_of_the_file(
    monkeypatch: pytest.MonkeyPatch, options: list[str], source: str | None
) -> None:
    project = _Project()
    monkeypatch.setattr(cli, "_build", lambda: project)
    result = CliRunner().invoke(cli.app, ["ingest", "upload.pdf", *options])
    assert result.exit_code == 0
    assert project.read == [("upload.pdf", source)]
    assert "upload.pdf: 3 chunks" in result.output


FAILED = FailedChunk(chunk_id="c-2", source="upload.pdf", reason="refused")


@pytest.mark.parametrize("command", [["ingest", "upload.pdf"], ["extract"]])
def test_a_failed_chunk_ends_with_an_error_code(
    monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    project = _Project(IngestionReport(chunks=3, failed=[FAILED]))
    monkeypatch.setattr(cli, "_build", lambda: project)
    result = CliRunner().invoke(cli.app, command)
    assert result.exit_code == 1
    assert "3 chunks" in result.stdout
    assert "c-2 of upload.pdf: refused" in result.stderr
    assert "runic.rag extract" in result.stderr


def test_ingest_says_that_the_old_version_stays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _Project(IngestionReport(failed=[FAILED], old_version_kept=True))
    monkeypatch.setattr(cli, "_build", lambda: project)
    result = CliRunner().invoke(cli.app, ["ingest", "upload.pdf"])
    assert result.exit_code == 1
    assert "old version" in result.stderr
    # The command extract cannot help here, because the new text is not in the graph.
    assert "runic.rag extract" not in result.stderr


def test_extract_reads_the_missing_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_build", _Project)
    result = CliRunner().invoke(cli.app, ["extract"])
    assert result.exit_code == 0
    assert "3 chunks" in result.stdout
    assert result.stderr == ""
