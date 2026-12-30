"""Ontology file: typed graphs, tables without a model, lists and corrections.

An ontology file (YAML) names the types, their attributes and the relations of a
domain. runic then stores every relation with its own edge type, reads tables with
a saved mapping, and can answer questions that need a complete list.

The data in ``pump_station/`` is invented:

* ``ontology.yaml`` holds the types and relations,
* ``machines.csv`` and ``tables.yaml`` hold a table and the meaning of its columns,
* ``manual.md`` is a short document that the model reads, and
* ``corrections.jsonl`` holds two facts that a person corrected.

Prerequisites: same as ``01_quickstart.py`` (a local FalkorDB on
``localhost:6379`` and a provider configured in ``.env``).

Run it::

    uv run python examples/rag/07_ontology_file.py

To get typed classes and a migration for the same file, run::

    uv run python -m runic.rag generate examples/rag/pump_station/ontology.yaml my_graph
"""
# ruff: noqa: T201 - example scripts print their results for the reader.

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

from runic.rag import GraphRAG, Ontology, RagSettings, Subject

DATA = Path(__file__).parent / "pump_station"


def load(rag: GraphRAG) -> None:
    """Fill the graph from the table, the manual and the corrections."""
    rag.bootstrap_schema()

    # 1. The table. Code reads it, so this costs no model call.
    table = rag.ingest_rows(DATA / "machines.csv", mapping=DATA / "tables.yaml")
    print(f"Table: {table.entities} things, {table.relations} relations")
    for item in table.left_out:
        print(f"  not written: {item.item} ({item.reason})")

    # 2. The manual. The model may only use the types and relations of the file.
    manual = rag.ingest_document(DATA / "manual.md", subject=Subject(name="GB-7"))
    print(f"Manual: {manual.entities} things, {manual.relations} relations")
    for fact in manual.sample(3, seed=1):
        print(f"  {fact}")

    # 3. The corrections come last, because each ingestion reads the documents anew.
    corrections = rag.apply_corrections(DATA / "corrections.jsonl")
    print(f"Corrections: {corrections.applied} applied")
    for item in corrections.left_out:
        print(f"  not applied: {item.item} ({item.reason})")
    for question in corrections.questions:
        print(f"  please decide: {question.item} ({question.reason})")

    # Every thing leads to its chunks, and every chunk to its document.
    print("Gaps:", rag.find_gaps() or "none")


def main() -> None:
    """Build the graph and ask a fact and a list."""
    load_dotenv()
    rag = GraphRAG.with_defaults(
        settings=RagSettings(database={"graph": "rag_ontology_file"}),
        ontology=Ontology.from_file(DATA / "ontology.yaml"),
    )
    load(rag)

    print("\nFact:", rag.query("What is the coupling guard made of?").text)

    answer = rag.query("Which machines stand in hall 7?")
    print("\nList:", answer.text)
    for item in answer.items or []:
        print(f"  {item.name}, named in {', '.join(item.documents)}")
    for item in answer.doubtful:
        print(f"  not certain: {item.name}")


if __name__ == "__main__":
    main()
