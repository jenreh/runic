---
type: building-blocks
sources:
  - runic
  - runic/rag/facade.py
  - runic/rag/ports.py
  - packages/runic-rag-docling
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

| Module | Responsibility |
| --- | --- |
| `facade.py` | `GraphRAG`, the only place that chooses adapters |
| `ports.py`, `domain.py` | Protocols and value objects |
| `services/` | `IngestionService` with the descriptions of pictures (`figures.py`), the reading of the chunks (`extraction.py`) and the writing of what was found (`fact_writing.py`), `RetrievalService`, the documents that a question may use (`scope.py`), the relations between documents (`documents.py`), the text around a hit (`widening.py`), list answers, corrections ([0003](09-decisions/0003-separate-ingestion-and-retrieval.md)) |
| `adapters/` | Chunking, descriptions of pictures, extraction, embedding, resolution, retrieval, reranking, synthesis, question planning |
| `adapters/readers/` | The Docling reader, the only code that imports Docling |
| `store.py`, `content_store.py`, `document_store.py`, `extraction_store.py`, `list_store.py`, `correction_store.py`, `_dialects.py` | `GraphStore` on top of the mapper, with the differences per backend |
| `models.py` | Node and edge classes of the knowledge graph |
| `ontology*.py`, `facts.py`, `tables.py`, `gaps.py`, `generate.py` | Ontology file, fact checks, table import, gap report, code generator |
| `metadata.py`, `validity.py`, `document_relations.py` | Metadata that every document can have, the rules for outdated documents and annexes, and the search for relations in titles and facts ([0030](09-decisions/0030-document-relations-and-versions.md), [0031](09-decisions/0031-ontology-only-suggests-document-relations.md)) |
| `references.py`, `cross_references.py` | Finds references in English and German texts without a model, and links those to a part of the same document |
| `layout.py` | Rules for headings and layout that apply to every reader |
| `concurrency.py` | `BudgetGuard`, `RateLimiter`, `ContentCache`, thread pool |

The add-on in `packages/runic-rag-docling` is now only a pointer package; reading with Docling is part of the `graphrag` extra on this branch.

## Default wiring

`GraphRAG.with_defaults()` picks these adapters. The public ports and how to replace them are described in [custom ports](https://runic.rehpoehler.de/en/latest/rag/custom-ports.html); `ports.py` also holds internal ones such as `ContentWriter` and `ChunkStore`.

| Role | Without ontology file | With ontology file |
| --- | --- | --- |
| Reader | `DoclingReader` | same |
| Chunker | `BlockChunker` | same |
| Extractor | `PydanticAIExtractor` | `OntologyExtractor` |
| Question planning | none | `OntologyQuestions` |
| Resolver | `TwoStageResolver` | same |
| Reranker | `RRFReranker` | same |
| Synthesizer | `PydanticAISynthesizer` | same |
| Embedder | by `embedding.provider`: OpenAI, Ollama or sentence-transformers | same |

Ingestion and retrieval share one `BudgetGuard`, so the limits count for the whole run.

## Optional dependencies

The core install needs only `typer`, `mako` and `shellingham`. Every backend and the RAG layer are extras in `pyproject.toml`; the list is in the [installation page](https://runic.rehpoehler.de/en/latest/installation.html).
