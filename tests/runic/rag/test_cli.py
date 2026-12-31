"""The commands hand everything to the facade and report what is missing."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import pytest
from typer.testing import CliRunner

from runic.rag import cli
from runic.rag.communities.domain import CommunityBuildReport
from runic.rag.core.domain import Answer, Citation, DocumentRelation, FailedChunk
from runic.rag.services import IngestionReport


class _Project:
    """Records which file was ingested under which source."""

    def __init__(self, report: IngestionReport | None = None) -> None:
        self.read: list[tuple[str, str | None]] = []
        self.replaced: str | None = None
        self.relations: list[DocumentRelation] = []
        self.known = True
        self.report = report or IngestionReport(chunks=3)

    def ingest_document(
        self,
        path: str,
        *,
        source: str | None = None,
        relations: Iterable[DocumentRelation] = (),
        replaces: str | None = None,
    ) -> Any:
        self.read.append((path, source))
        self.relations = list(relations)
        self.replaced = replaces
        return self.report

    def relate_documents(self, source: str, kind: str, target: str) -> bool:
        self.relations.append(DocumentRelation(kind=kind, target=target))
        self.read.append((source, None))
        return self.known

    def unrelate_documents(self, source: str, kind: str, target: str) -> bool:
        self.read.append((f"{source} {kind} {target}", None))
        return self.known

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


def test_ingest_can_name_the_contracts_of_an_annex(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _Project()
    monkeypatch.setattr(cli, "_build", lambda: project)
    options = ["--annex-of", "a.pdf", "--annex-of", "x.pdf", "--drops", "c.pdf"]
    result = CliRunner().invoke(cli.app, ["ingest", "d.pdf", *options])
    assert result.exit_code == 0
    assert [(r.kind, r.target) for r in project.relations] == [
        ("annex_of", "a.pdf"),
        ("annex_of", "x.pdf"),
        ("drops", "c.pdf"),
    ]


@pytest.mark.parametrize("known", [True, False])
def test_two_documents_can_be_related(
    monkeypatch: pytest.MonkeyPatch, known: bool
) -> None:
    project = _Project()
    project.known = known
    monkeypatch.setattr(cli, "_build", lambda: project)
    result = CliRunner().invoke(cli.app, ["relate", "c.pdf", "annex_of", "a.pdf"])
    assert result.exit_code == 0
    assert project.read == [("c.pdf", None)]
    assert project.relations == [DocumentRelation(kind="annex_of", target="a.pdf")]
    assert ("Not in the graph yet: a.pdf" in result.stderr) is not known


@pytest.mark.parametrize("known", [True, False])
def test_a_relation_can_be_taken_back(
    monkeypatch: pytest.MonkeyPatch, known: bool
) -> None:
    project = _Project()
    project.known = known
    monkeypatch.setattr(cli, "_build", lambda: project)
    command = ["relate", "c.pdf", "annex_of", "a.pdf", "--remove"]
    result = CliRunner().invoke(cli.app, command)
    assert project.read == [("c.pdf annex_of a.pdf", None)]
    assert result.exit_code == (0 if known else 1)
    assert ("no such relation" in result.stderr) is not known


def test_a_wrong_relation_is_no_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Strict(_Project):
        def relate_documents(self, source: str, kind: str, target: str) -> bool:
            raise ValueError(f"{source} would be an annex of itself: {kind} {target}")

    monkeypatch.setattr(cli, "_build", _Strict)
    result = CliRunner().invoke(cli.app, ["relate", "a.pdf", "annex_of", "a.pdf"])
    assert result.exit_code == 1
    assert "a.pdf would be an annex of itself" in result.stderr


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


def test_ingest_fails_if_the_old_version_stays_because_of_its_pictures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _Project(IngestionReport(old_version_kept=True))
    monkeypatch.setattr(cli, "_build", lambda: project)
    result = CliRunner().invoke(cli.app, ["ingest", "scan.png"])
    assert result.exit_code == 1
    assert "old version" in result.stderr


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


@pytest.mark.parametrize(
    ("options", "calls"),
    [([], "Model calls: 3"), (["--dry-run"], "Model calls: at most 3")],
)
def test_communities_are_built_and_counted(
    monkeypatch: pytest.MonkeyPatch, options: list[str], calls: str
) -> None:
    class Project:
        def build_communities(self, *, dry_run: bool) -> CommunityBuildReport:
            return CommunityBuildReport(
                communities={0: 2, 1: 1},
                model_calls=3,
                unconnected=4,
                failed_chunks=1,
                failed_summaries=5,
                dry_run=dry_run,
            )

    monkeypatch.setattr(cli, "_build", Project)
    result = CliRunner().invoke(cli.app, ["communities", *options])

    assert result.exit_code == 0
    assert "Level 0: 2 communities" in result.output
    assert calls in result.output
    assert "Entities without a relation: 4" in result.output
    assert "Communities without a summary: 5" in result.output
