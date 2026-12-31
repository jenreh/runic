---
type: home
title: runic architecture
profiles: [software-agentic]
sources:
  - pyproject.toml
  - runic
---

# runic architecture documentation

## About
<!-- section: about -->

runic is a Python 3.14 library for Cypher graph databases. It has three parts:

- `runic.ogm` maps Python classes to nodes and edges.
- `runic.migrate` versions the graph schema.
- `runic.rag` builds a knowledge graph from documents and answers questions over it (Graph-RAG).

These pages are for **architects and developers** who work on runic or need to know how it works inside: structure, runtime behaviour, decisions, safety and open work. How to *use* runic is covered by the user documentation and is not repeated here.

## Where to look

- [Goals](architecture/01-goals.md) and [context](architecture/03-context.md): what runic is for and what it talks to.
- [Building blocks](architecture/05-building-blocks.md) and [runtime view](architecture/06-runtime.md): modules, dependencies and the three write paths.
- [Backend portability](architecture/08-backend-portability.md): how eight databases are handled.
- [Decisions](architecture/09-decisions/index.md): 35 records with their status.
- [Risks and open checks](architecture/11-risks.md) and [roadmap](architecture/13-roadmap.md).
- [Glossary](architecture/12-glossary.md).
- [Safety](safety/safety.md): model calls, untrusted input, stored data.
- [Testing](development/testing.md) and [adding a backend](development/adding-a-backend.md).

## User documentation

| Topic | Where |
| --- | --- |
| Installation and upgrading | [Installation](https://runic.rehpoehler.de/en/latest/installation.html), [upgrading](https://runic.rehpoehler.de/en/latest/upgrading.html) |
| Object-graph mapper | [Quickstart](https://runic.rehpoehler.de/en/latest/ogm/quickstart.html), [supported drivers](https://runic.rehpoehler.de/en/latest/ogm/drivers.html), [API](https://runic.rehpoehler.de/en/latest/ogm/api.html) |
| Migrations | [Overview](https://runic.rehpoehler.de/en/latest/migration/index.html), [CLI reference](https://runic.rehpoehler.de/en/latest/migration/cli-reference.html), [limitations](https://runic.rehpoehler.de/en/latest/migration/limitations.html) |
| Graph-RAG | [Concepts](https://runic.rehpoehler.de/en/latest/rag/concepts.html), [ingestion](https://runic.rehpoehler.de/en/latest/rag/ingestion.html), [retrieval](https://runic.rehpoehler.de/en/latest/rag/retrieval.html), [configuration](https://runic.rehpoehler.de/en/latest/rag/configuration.html), [custom ports](https://runic.rehpoehler.de/en/latest/rag/custom-ports.html) |
| Contributing, branches, releases | [CONTRIBUTING.md](https://github.com/jenreh/runic/blob/main/CONTRIBUTING.md), [releases](https://github.com/jenreh/runic/releases) |

## State of the code

Written on 2026-12-29 against the branch `feature/automatic-document-structure`. The latest release is v0.11.0. The branch holds changes that are **not released**, among them the rename of "passage" to "chunk", the `DocumentReader` port with its Docling adapter, and paragraphs, tables and figures as nodes of their own. The user documentation online shows released versions. Pages here say where the difference matters.

These pages describe the code up to commit `60d8d36`, which holds phases 1 to 3 of the [roadmap](architecture/13-roadmap.md).

## Source specifications

These pages were derived from the files in `spec/` and checked against the code. Some specifications are outdated, so the code wins.

| File in `spec/` | State | Covered in |
| --- | --- | --- |
| `01-migrate-concept.md` | Migration framework concept, implemented | [Goals](architecture/01-goals.md), [runtime](architecture/06-runtime.md), decisions [0033](architecture/09-decisions/0033-version-state-in-the-graph.md) and [0034](architecture/09-decisions/0034-stamp-after-success.md) |
| `02-migrate-phase0-runner-prompt.md`, `03-migrate-phase1-revision-graph-prompt.md`, `04-migrate-phase3-testing-rollback-prompt.md`, `05-migrate-phase4-autogenerate-merge-prompt.md` | Build instructions for the migration phases, historical | No page |
| `06-ogm-implementation-plan.md` | Mapper plan, partly outdated (names one backend and no query builder) | [Building blocks](architecture/05-building-blocks.md) |
| `07-multi-backend-schema-implementation-plan.md` | Index adapters for several backends, implemented | [Portability](architecture/08-backend-portability.md), [0035](architecture/09-decisions/0035-backend-differences-behind-protocols.md) |
| `08-test-suite-refactor-implementation-plan.md` | Implemented | [Testing](development/testing.md) |
| `09-schema-inspection-implementation-plan.md` | Implemented for FalkorDB, Neo4j, Memgraph and RelateDB | [Risks](architecture/11-risks.md) |
| `10-rag-concept.md` | RAG concept and decisions; core phases implemented, communities on a branch, temporal parts not | [Decisions](architecture/09-decisions/index.md) |
| `11-rag-docs-plan.md` | Plan for the RAG user pages, partly outdated | No page |
| `12-rag-docling-concept.md` | Superseded by [0026](architecture/09-decisions/0026-docling-behind-document-reader.md) | No page |
| `13-relatedb-backend-prompt.md` | RelateDB backend, implemented | [Portability](architecture/08-backend-portability.md), [adding a backend](development/adding-a-backend.md) |
| `14-rag-document-structure-concept.md` | Approved; phases 1 and 2 implemented | [Roadmap](architecture/13-roadmap.md) |
| `15-rag-document-structure-implementation-plan.md` | State of the phases | [Roadmap](architecture/13-roadmap.md), [risks](architecture/11-risks.md) |
| `16-packaging-components-concept.md` | Split into installable packages, implemented | [Building blocks](architecture/05-building-blocks.md) |
