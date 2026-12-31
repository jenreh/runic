"""Typer CLI for runic.rag — a thin stub over :class:`~runic.rag.facade.GraphRAG`.

Six commands mirror the facade verbs, and one writes code:

* ``bootstrap`` — create the entity types and indexes.
* ``ingest <path> [--source] [--replaces] [--annex-of] [--drops]`` — ingest a document
  from disk, and say what it is for others.
* ``relate <source> <kind> <target> [--remove]`` — the same without an ingestion.
* ``extract`` — read the stored chunks that have no entities yet.
* ``communities [--dry-run]`` — group the entities and summarize each group.
* ``query <text> [--mode]`` — ask a question and print the cited answer.
* ``generate <ontology.yaml> <target> [--check]`` — turn an ontology file into a
  package. It needs no database and no settings.

Settings are read from the environment via :func:`~runic.rag.core.config.load_settings`,
so ``python -m runic.rag ...`` works with a local ``.env``, and
``RUNIC_RAG_ONTOLOGY_FILE`` names the ontology file of a project. The CLI owns no
pipeline logic; it only parses arguments and forwards to the facade.

``ingest`` and ``extract`` end with the code 1 if the model could not read a chunk, or if
the old version of the document stays for another reason.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import typer

from runic.rag.core.config import load_settings
from runic.rag.core.domain import DocumentRelation
from runic.rag.core.exceptions import OntologyError
from runic.rag.facade import GraphRAG
from runic.rag.ontology.generate import generate as generate_package
from runic.rag.ontology.generate import outdated
from runic.rag.versions.validity import ANNEX_OF, DROPS

if TYPE_CHECKING:
    from runic.rag.ingestion.report import IngestionReport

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
        None, "--source", help="The name of the document in the graph (the path)."
    ),
    replaces: str | None = typer.Option(
        None, "--replaces", help="The source of the old version of this document."
    ),
    annex_of: list[str] = typer.Option(
        [], "--annex-of", help="The source of a contract that this annex belongs to."
    ),
    drops: list[str] = typer.Option(
        [], "--drops", help="The source of an annex that is not used any more."
    ),
) -> None:
    """Ingest a document at PATH into the knowledge graph."""
    relations = [
        DocumentRelation(kind=kind, target=target)
        for kind, targets in ((ANNEX_OF, annex_of), (DROPS, drops))
        for target in targets
    ]
    report = _build().ingest_document(
        path, source=source, relations=relations, replaces=replaces
    )
    _show(f"Ingested {path}", report)


@app.command()
def relate(
    source: str = typer.Argument(..., help="The source of the first document."),
    kind: str = typer.Argument(
        ..., help="replaces, annex_of, amends, drops, references or an own kind."
    ),
    target: str = typer.Argument(..., help="The source of the second document."),
    remove: bool = typer.Option(
        False, "--remove", help="Take the relation back, or reject a suggestion."
    ),
) -> None:
    """State what the document SOURCE is for the document TARGET."""
    rag = _build()
    try:
        if remove:
            done = rag.unrelate_documents(source, kind, target)
        else:
            done = rag.relate_documents(source, kind, target)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if remove and not done:
        typer.echo(f"There is no such relation: {source} {kind} {target}", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"{'Removed' if remove else 'Stored'}: {source} {kind} {target}")
    if not done:
        typer.echo(f"Not in the graph yet: {target}", err=True)


@app.command()
def extract() -> None:
    """Read the stored chunks that have no entities yet. The files are not needed."""
    _show("Read the missing chunks", _build().extract_missing())


@app.command()
def communities(
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Only count the communities and the model calls."
    ),
) -> None:
    """Group the entities of the graph and summarize each group."""
    report = _build().build_communities(dry_run=dry_run)
    for level, count in report.communities.items():
        typer.echo(f"Level {level}: {count} communities")
    if not report.communities:
        typer.echo("No communities.")
    calls = "at most " if dry_run else ""
    typer.echo(f"Model calls: {calls}{report.model_calls}")
    typer.echo(f"Entities without a relation: {report.unconnected}")
    if report.failed_chunks:
        typer.echo(f"Chunks without entities: {report.failed_chunks}", err=True)
    if report.failed_summaries:
        typer.echo(
            f"Communities without a summary: {report.failed_summaries}", err=True
        )


def _show(done: str, report: IngestionReport) -> None:
    """Print the counts, and fail if a chunk was not read or nothing was written."""
    typer.echo(
        f"{done}: {report.chunks} chunks, {report.entities} entities, "
        f"{report.relations} relations, {report.mentions} mentions."
    )
    if report.missing_documents:
        names = ", ".join(report.missing_documents)
        typer.echo(f"Not in the graph yet: {names}", err=True)
    if report.complete and not report.old_version_kept:
        return
    for chunk in report.failed:
        typer.echo(
            f"Not read: chunk {chunk.chunk_id} of {chunk.source}: {chunk.reason}",
            err=True,
        )
    typer.echo(
        "The old version of the document stays in the graph. Ingest the file again."
        if report.old_version_kept
        else "Read these chunks later with: python -m runic.rag extract",
        err=True,
    )
    raise typer.Exit(code=1)


@app.command()
def query(
    text: str = typer.Argument(..., help="The natural-language question."),
    mode: str = typer.Option(
        "auto",
        "--mode",
        help="Retrieval mode: auto, local, hybrid, chunks, list, or global.",
    ),
) -> None:
    """Answer a question grounded in the knowledge graph."""
    answer = _build().query(text, mode=mode)
    typer.echo(answer.text)
    if answer.citations:
        typer.echo("\nCitations:")
        for citation in answer.citations:
            named = citation.document not in ("", citation.source)
            document = f" ({citation.document})" if named else ""
            typer.echo(f"- [{citation.chunk_id}] {citation.source}{document}")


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
