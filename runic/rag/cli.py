"""Typer CLI for runic.rag — a thin stub over :class:`~runic.rag.facade.GraphRAG`.

Three commands mirror the facade verbs, and one writes code:

* ``bootstrap`` — create the entity types and indexes.
* ``ingest <path> [--source]`` — ingest a document from disk.
* ``query <text> [--mode]`` — ask a question and print the cited answer.
* ``generate <ontology.yaml> <target> [--check]`` — turn an ontology file into a
  package. It needs no database and no settings.

Settings are read from the environment via :func:`~runic.rag.config.load_settings`,
so ``python -m runic.rag ...`` works with a local ``.env``, and
``RUNIC_RAG_ONTOLOGY_FILE`` names the ontology file of a project. The CLI owns no
pipeline logic; it only parses arguments and forwards to the facade.
"""

from __future__ import annotations

import logging
from pathlib import Path

import typer

from runic.rag.config import load_settings
from runic.rag.exceptions import OntologyError
from runic.rag.facade import GraphRAG
from runic.rag.generate import generate as generate_package
from runic.rag.generate import outdated

log = logging.getLogger(__name__)

__all__ = ["app", "main"]

app = typer.Typer(
    add_completion=False,
    help="runic.rag — Graph-RAG over the runic graph OGM.",
    no_args_is_help=True,
)


def _build() -> GraphRAG:
    """Construct a default-wired facade from environment settings."""
    return GraphRAG.with_defaults(settings=load_settings())


@app.command()
def bootstrap() -> None:
    """Create the knowledge-graph entity types and indexes (idempotent)."""
    _build().bootstrap_schema()
    typer.echo("Schema bootstrapped.")


@app.command()
def ingest(
    path: str = typer.Argument(
        ..., help="Path to a PDF, Office, HTML, Markdown or text file."
    ),
    source: str | None = typer.Option(
        None, "--source", help="Override the source tag (defaults to the path)."
    ),
) -> None:
    """Ingest a document at PATH into the knowledge graph."""
    rag = _build()
    if source is None:
        report = rag.ingest_document(path)
    else:
        from runic.rag.adapters import documents

        report = rag.ingest_text(documents.load_text(path), source=source)
    typer.echo(
        f"Ingested {path}: {report.chunks} chunks, {report.entities} entities, "
        f"{report.relations} relations, {report.mentions} mentions."
    )


@app.command()
def query(
    text: str = typer.Argument(..., help="The natural-language question."),
    mode: str = typer.Option(
        "auto",
        "--mode",
        help="Retrieval mode: auto, local, hybrid, chunks, or list.",
    ),
) -> None:
    """Answer a question grounded in the knowledge graph."""
    answer = _build().query(text, mode=mode)
    typer.echo(answer.text)
    if answer.citations:
        typer.echo("\nCitations:")
        for citation in answer.citations:
            typer.echo(f"- [{citation.chunk_id}] {citation.source}")


@app.command()
def generate(
    source: Path = typer.Argument(..., help="The ontology file (YAML)."),
    target: Path = typer.Argument(..., help="The folder of the package to write."),
    check: bool = typer.Option(
        False, "--check", help="Write nothing and fail if the package is outdated."
    ),
) -> None:
    """Write the classes, the migration and the pipeline for an ontology file."""
    try:
        if check:
            names = outdated(source, target)
        else:
            names = [
                str(path.relative_to(target))
                for path in generate_package(source, target)
            ]
    except (OntologyError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    if not names:
        typer.echo(f"{target} fits {source}.")
        return
    typer.echo(f"{target}: {'outdated' if check else 'written'}: {', '.join(names)}")
    if check:
        raise typer.Exit(code=1)


def main() -> None:
    """Console-script entry point."""
    app()


if __name__ == "__main__":  # pragma: no cover - module CLI guard
    main()
