# Quickstart

`runic.rag` builds a knowledge graph from your text and answers natural-language
questions over it — with citations back to the source. This page walks the
smallest end-to-end loop: install, connect, ingest one short document, and ask a
question. The example uses FalkorDB, the default backend; to swap in another
graph store you change only the settings or the driver — see
[configuration](./configuration.md).

---

## Installation

```bash
uv add runic-rag runic-openai runic-docling "runic-py[falkordb]"   # or: pip install with the same names
```

| Package | What it adds |
| --- | --- |
| `runic-rag` | The pipeline, imported as `runic.rag` |
| `runic-openai` | The models of OpenAI and Ollama. For Claude, take `runic-anthropic` |
| `runic-local` | Embeddings on your own machine, e.g. for Claude. Not needed with OpenAI |
| `runic-docling` | Reading PDF, Office, HTML and Markdown files. Plain text needs no reader |
| `runic-py[falkordb]` | The driver of the database. Take `neo4j` to use Neo4j instead |

Start a local FalkorDB instance for this example:

```bash
docker run -p 6379:6379 falkordb/falkordb
```

Choose the provider of the chat model and of the embeddings, and set the key. Export the
variables or put them in a local `.env`:

```bash
export RUNIC_RAG_LLM__PROVIDER=openai
export RUNIC_RAG_EMBEDDING__PROVIDER=openai
export OPENAI_API_KEY=sk-...
```

::: tip
Set `RUNIC_RAG_CACHE_DIR` (e.g. in your `.env`) to cache LLM and embedding
results, so re-ingesting unchanged text is cheap while you iterate.
:::

---

## Connect

Build the facade with `GraphRAG.with_defaults()`. Pass a `RagSettings` with a
dedicated graph name so this example stays isolated, and the default generic
ontology:

```python
from runic.rag import GraphRAG, Ontology, RagSettings

rag = GraphRAG.with_defaults(
    settings=RagSettings(database={"graph": "rag_quickstart"}),
    ontology=Ontology.default(),
)
```

`with_defaults()` wires the full production adapter stack — block chunker,
pydantic-ai extractor, the embedder of your provider, two-stage resolver, the retrievers, RRF
reranker, and synthesizer — from your settings. Because you did not pass a
driver, it builds the FalkorDB driver itself from `settings.database.backend`.
`Ontology.default()` provides the generic entity types `Person`,
`Organization`, `Location`, `Concept`, `Product`, and `Event` — see
[concepts](./concepts.md) for what an ontology is and [ontologies](./ontologies.md)
for tuning it to your domain.

---

## Bootstrap the schema

```python
rag.bootstrap_schema()
```

This creates the entity types and indexes — including the vector index, sized to
the real `embedding.dim` (1536 for `text-embedding-3-small`, the default of `openai`). It is
idempotent, so it is safe to call on every startup.

::: warning
`bootstrap_schema()` raises `ValueError` if `embedding_dim <= 0`, and the vector
index dimension must match your embedding model. A mismatch breaks similarity
search — keep `RUNIC_RAG_EMBEDDING__DIM` in sync with the model.
:::

---

## Ingest

Feed in a document. `ingest_text()` requires a `source` label, which becomes the
provenance recorded on every citation:

```python
report = rag.ingest_text(
    "Ada Lovelace worked with Charles Babbage on the Analytical Engine.",
    source="inline-demo",
)
print(
    f"Ingested: {report.chunks} chunks, {report.entities} entities, "
    f"{report.relations} relations, {report.mentions} mentions"
)
```

Ingestion runs the pipeline chunk -> embed -> extract entities/relations ->
resolve duplicates -> write the graph, and returns an `IngestionReport` with the
write counts (`chunks`, `entities`, `relations`, `mentions`). If the model could not read
a chunk, `report.complete` is `False`. See
[ingesting documents](./ingestion.md) for how each stage works and how to ingest
files with `ingest_document()`.

---

## Ask

Query the graph in natural language:

```python
answer = rag.query("Who was the first computer programmer and why?")

print(answer.text)
print("\nCitations:")
for citation in answer.citations:
    print(f"  - [{citation.source}] {citation.text[:80]}...")
```

`query()` returns an `Answer` carrying the synthesized `text` and the source
chunks it relied on as `citations` — each `Citation` exposes `source` and `text`
(and a `chunk_id`). The retrieval mode defaults to `auto`, a cheap heuristic that
picks a focused `local` walk for short, entity-pointed questions and a broader
`hybrid` search otherwise. With an [ontology file](./ontology-file.md), the model
chooses instead, and it also recognizes questions for a list or a count. See [retrieval & answers](./retrieval.md) for the
modes and how evidence is gathered.

---

## Next steps

::: info See also
- [What is Graph-RAG?](./concepts.md) — the mental model: ontology, the graph, and how retrieval grounds answers.
- [Ingesting documents](./ingestion.md) — how the graph is built, stage by stage, and ingesting files.
- [Retrieval & answers](./retrieval.md) — `local` / `hybrid` / `auto` modes and how citations are produced.
- [examples/rag/01_quickstart.py](https://github.com/jenreh/runic/blob/main/examples/rag/01_quickstart.py) — the full runnable script behind this page.
:::
