"""The command ``ingest`` hands everything to the facade."""

from __future__ import annotations

from typing import Any

import pytest
from typer.testing import CliRunner

from runic.rag import cli
from runic.rag.services import IngestionReport


class _Project:
    """Records which file was ingested under which source."""

    def __init__(self) -> None:
        self.read: list[tuple[str, str | None]] = []

    def ingest_document(self, path: str, *, source: str | None = None) -> Any:
        self.read.append((path, source))
        return IngestionReport(chunks=3)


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
