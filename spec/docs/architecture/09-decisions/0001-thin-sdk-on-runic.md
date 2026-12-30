---
type: adr
title: "0001. Graph-RAG is a thin layer on runic"
sources:
  - packages/runic-rag/runic/rag
---

# 0001. Graph-RAG is a thin layer on runic

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

Microsoft GraphRAG, LightRAG, Graphiti and LlamaIndex each bring their own graph or vector store. runic already had an object-graph mapper and schema migrations for Cypher databases.

Options: fork an existing framework, write a LlamaIndex `PropertyGraphStore` adapter, or build on runic.

## Decision
<!-- section: decision -->

`runic.rag` is a thin layer on `runic.ogm` for persistence and `runic.migrate` for the schema. It has no store and no vector store of its own.

A fork would duplicate persistence and schema handling. A LlamaIndex adapter would bind the library to LlamaIndex's life cycle and abstractions.

## Consequences
<!-- section: consequences -->

- Little code, schema versioning comes from runic, one persistence layer.
- Fewer framework and cloud dependencies.
- The feature set depends on the maturity of the mapper. Where it lacks a primitive, such as nearest-neighbour search, the store uses raw Cypher.

Origin: ADR-001 in `spec/10-rag-concept.md` (German).
