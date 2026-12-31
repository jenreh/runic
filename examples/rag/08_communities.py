"""Communities: questions about a whole collection, and the graphs of an answer.

The script ingests the invented manual of ``pump_station/``, reads the chunks again
on which the model failed, builds communities, asks one ``global`` question and
prints the two graphs behind the answer.

Prerequisites: same as ``01_quickstart.py``, and ``runic-rag[communities]``.

Run it::

    uv run python examples/rag/08_communities.py
"""
# ruff: noqa: T201 - example scripts print their results for the reader.

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

from runic.rag import GraphRAG, RagSettings

MANUAL = Path(__file__).parent / "pump_station" / "manual.md"


def main() -> None:
    """Build the communities of one document and ask about all of it."""
    load_dotenv()
    rag = GraphRAG.with_defaults(
        settings=RagSettings(
            database={"graph": "rag_communities"},
            communities={"enabled": True, "min_size": 2},
        )
    )
    rag.bootstrap_schema()

    report = rag.ingest_document(MANUAL)
    if report.failed:
        report = rag.extract_missing()
        print(f"Read again: {report.chunks} chunks")

    planned = rag.build_communities(dry_run=True)
    print(f"Communities per level: {planned.communities}")
    print(f"Model calls: at most {planned.model_calls}")
    rag.build_communities()

    answer = rag.query("Which topics does the manual cover?", mode="global")
    print("\nAnswer:", answer.text)
    if answer.context is None:
        return
    for community in answer.context.communities:
        print(f"  {community.title}")

    graphs = rag.graphs(answer.context)
    for name, graph in (
        ("Structure", graphs.structure),
        ("Things", graphs.ontology),
    ):
        print(f"{name}: {len(graph.nodes)} nodes, {len(graph.edges)} edges")


if __name__ == "__main__":
    main()
