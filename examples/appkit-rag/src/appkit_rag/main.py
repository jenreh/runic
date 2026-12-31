"""The commands of the application: read documents and answer questions."""

from __future__ import annotations

from pathlib import Path
from textwrap import shorten
from typing import Annotated

import typer
from appkit_commons.configuration.logging import init_logging

from appkit_rag.configuration import configure
from runic.rag import GraphRAG

__all__ = ["app", "build_rag"]

app = typer.Typer(
    add_completion=False,
    help="Graph-RAG with runic in an appkit application.",
    no_args_is_help=True,
)


def build_rag() -> GraphRAG:
    """Return the pipeline that ``config.yaml`` describes."""
    configuration = configure()
    init_logging(configuration)
    return GraphRAG.with_defaults(settings=configuration.app.rag)


@app.command()
def ingest(
    folder: Annotated[
        Path, typer.Argument(exists=True, file_okay=False, help="Folder with documents")
    ] = Path("documents"),
) -> None:
    """Read every document in FOLDER into the graph."""
    rag = build_rag()
    rag.bootstrap_schema()
    failed = 0
    for path in _documents(folder):
        report = rag.ingest_document(path, source=path.name)
        typer.echo(
            f"{path.name}: {report.chunks} chunks, {report.entities} entities, "
            f"{report.relations} relations"
        )
        failed += len(report.failed)
    if failed:
        typer.echo(f"{failed} chunks could not be read", err=True)
        raise typer.Exit(code=1)


@app.command()
def ask(question: str) -> None:
    """Answer QUESTION from the documents and name the sources."""
    answer = build_rag().query(question)
    typer.echo(answer.text)
    typer.echo("\nSources:")
    for citation in answer.citations:
        text = shorten(citation.text, width=100, placeholder=" ...")
        typer.echo(f"  [{citation.source}] {text}")


def _documents(folder: Path) -> list[Path]:
    """Return the files in *folder* by name, without hidden ones."""
    return sorted(
        path
        for path in folder.iterdir()
        if path.is_file() and not path.name.startswith(".")
    )


if __name__ == "__main__":
    app()
