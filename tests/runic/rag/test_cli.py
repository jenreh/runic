"""The commands hand everything to the facade and report what is missing."""

from __future__ import annotations

from typing import Any

import pytest
from typer.testing import CliRunner

from runic.rag import cli
from runic.rag.domain import Answer, Citation, FailedChunk
from runic.rag.services import IngestionReport


class _Project:
    """Records which file was ingested under which source."""

    def __init__(self, report: IngestionReport | None = None) -> None:
        self.read: list[tuple[str, str | None]] = []
        self.replaced: str | None = None
        self.report = report or IngestionReport(chunks=3)

    def ingest_document(
        self, path: str, *, source: str | None = None, replaces: str | None = None
    ) -> Any:
        self.read.append((path, source))
        self.replaced = replaces
        return self.report

    def extract_missing(self) -> IngestionReport:
        return self.report

    def query(self, text: str, *, mode: str) -> Answer:  # noqa: ARG002
        citations = [
            Citation(
                chunk_id="c-1", source="v2.pdf", text="", document="PS-7, version 2"
            ),
            Citation(chunk_id="c-2", source="note.txt", text="", document="note.txt"),
        ]
        return Answer(text="10 bar", citations=citations)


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


def test_ingest_can_name_the_old_version(monkeypatch: pytest.MonkeyPatch) -> None:
    project = _Project(IngestionReport(chunks=3, missing_documents=["v1.pdf"]))
    monkeypatch.setattr(cli, "_build", lambda: project)
    command = ["ingest", "v2.pdf", "--replaces", "v1.pdf"]
    result = CliRunner().invoke(cli.app, command)
    assert project.replaced == "v1.pdf"
    # The old version can come later, so this is no error.
    assert result.exit_code == 0
    assert "Not in the graph yet: v1.pdf" in result.stderr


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


def test_a_citation_names_the_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_build", _Project)
    result = CliRunner().invoke(cli.app, ["query", "Which pressure?"])
    assert result.stdout.splitlines()[-2:] == [
        "- [c-1] v2.pdf (PS-7, version 2)",
        "- [c-2] note.txt",
    ]
