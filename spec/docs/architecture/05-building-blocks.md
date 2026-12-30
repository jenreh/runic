---
type: building-blocks
sources:
  - runic
  - packages/runic-rag/runic/rag/facade.py
  - packages/runic-rag/runic/rag/core/ports.py
  - packages/runic-rag/runic/rag/documents/ports.py
  - packages/runic-rag/runic/rag/retrieval/ports.py
  - packages
---

# Building blocks

## Key modules
<!-- section: modules -->

![runic.rag builds on runic.migrate and runic.ogm, which share runic.cypher](../diagrams/building-blocks.svg)

### Dependency direction

- `runic.rag` builds on `runic.ogm` and `runic.migrate`.
- `runic.migrate` builds on `runic.ogm` (drivers and index specifications).
- `runic.cypher` holds escaping and validation and depends on nothing in runic.
- One exception goes the other way: `runic/ogm/schema/runtime_index.py` imports the FalkorDB migration adapter inside a function, so that index operations work with only a driver. Keep such imports lazy, or they become a cycle.

### `runic.ogm`: object-graph mapper

| Package | Responsibility |
| --- | --- |
| `core/` | `Node`, `Edge`, `Field` and `Relation` declarations, types and the model metadata |
| `driver/` | Driver and dialect protocols, one module per backend, `create_driver()` |
| `mapper/` | Encodes and decodes between graph results and objects, loads and writes relationships |
| `session/` | `Session` and `AsyncSession` with identity map and unit of work |
| `query/` | `select()` and the query builder, compiled to Cypher per dialect |
| `repository/` | Repository classes on top of a session |
| `schema/` | Index specifications, `IndexManager`, `SchemaManager` and index operations |

### `runic.migrate`: schema migrations

| Module | Responsibility |
| --- | --- |
| `cli.py` | The `runic` command line, the only console script |
| `context.py` | `Runic`: upgrade, downgrade, stamp and baseline |
| `script.py` | Revision files, the revision graph and its topological order |
| `operations.py` | The `op.*` calls used inside revisions |
| `adapters/` | The `GraphAdapter` protocol and one adapter per backend |
| `introspect*.py`, `autogen.py`, `manifest.py`, `schema.py` | Reading the live schema, autogenerate and `check` |
| `testing.py`, `checksum.py`, `version.py` | Test fixtures, checksums, the version node |

### `runic.rag`: Graph-RAG

`runic.rag` has one package for each feature ([0036](09-decisions/0036-rag-slices-by-feature.md)). A feature imports only the features in the rows below its own, and `lint-imports` checks this.

| Package | Responsibility |
| --- | --- |
| `cli.py`, `facade.py` | The command line and `GraphRAG`, the only place that wires the features together |
| `retrieval/` | `RetrievalService`, retrievers, search over chunks, reranking, synthesis, question planning, list answers, the text around a hit |
| `ingestion/` | `IngestionService`, the writing of what was found, the ingestion report |
| `corrections/` | The file with corrections and the service that applies it ([0024](09-decisions/0024-corrections-file.md)) |
| `graph/` | `GraphStore` on top of the mapper, with the differences per backend |
| `versions/` | Metadata, validity, the relations between documents and the documents that a question may use ([0030](09-decisions/0030-document-relations-and-versions.md), [0031](09-decisions/0031-ontology-only-suggests-document-relations.md)) |
| `extraction/` | Extractors, fact checks, units, quotes, table import and the joining of duplicates |
| `documents/` | The choice of the reader (`readers.py`), layout, content, chunking, descriptions of pictures, references |
| `ontology/` | The ontology file, the node and edge classes of the knowledge graph, the code generator |
| `core/` | Value objects, settings, shared ports, the contract for plugins (`plugins.py`), the service registry (`injection.py`), concurrency and the helpers for model calls |

Each feature defines the ports that it calls in its `ports.py`. The modules `domain.py`, `exceptions.py`, `concurrency.py`, `config.py`, `models.py`, `ontology_file.py`, `ports.py`, `store.py`, `adapters/` and `services/` at the top of `runic.rag` only keep a public import path for users. Code inside the features does not import them.

### Distributions

| Distribution | Module | Holds |
| --- | --- | --- |
| `runic-py` | `runic.cypher`, `runic.ogm`, `runic.migrate` | Mapper and migrations |
| `runic-rag` | `runic.rag` | The pipeline above |
| `runic-openai` | `runic_openai` | Chat models and embedders of OpenAI and Ollama |
| `runic-anthropic` | `runic_anthropic` | The Claude chat model |
| `runic-local` | `runic_local` | The embedder and the reranker that run on the own machine |
| `runic-docling` | `runic_docling` | The Docling reader, the only code that imports Docling |

The last four are plugins. `runic.rag` finds them through entry points when the settings ask for one, and each reads a configuration section of its own ([0037](09-decisions/0037-separate-distributions.md)).

## Default wiring

`GraphRAG.with_defaults()` picks these adapters. The public ports and how to replace them are described in [custom ports](https://runic.rehpoehler.de/en/latest/rag/custom-ports.html); it also exports internal ones such as `ContentWriter` and `ChunkStore`.

| Role | Without ontology file | With ontology file |
| --- | --- | --- |
| Reader | the installed one, or by `reader` | same |
| Chunker | `BlockChunker` | same |
| Extractor | `PydanticAIExtractor` | `OntologyExtractor` |
| Question planning | none | `OntologyQuestions` |
| Resolver | `TwoStageResolver` | same |
| Reranker | `RRFReranker` | same |
| Synthesizer | `PydanticAISynthesizer` | same |
| Embedder | the plugin that `embedding.provider` names | same |

Ingestion and retrieval share one `BudgetGuard`, so the limits count for the whole run.

An argument wins over a port in the service registry of appkit-commons, and that over the table (`core/injection.py`).

## Optional dependencies

The core install needs only `typer`, `mako` and `shellingham`. Every backend and the RAG layer are extras in `pyproject.toml`; the list is in the [installation page](https://runic.rehpoehler.de/en/latest/installation.html).
