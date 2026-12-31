---
type: adr
title: "0005. Keep backend specifics in the graph store"
sources:
  - packages/runic-rag/runic/rag/graph/store.py
  - packages/runic-rag/runic/rag/graph/dialects.py
---

# 0005. Keep backend specifics in the graph store

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

The mapper smooths out most Cypher differences, but vector search, fulltext search and vector writes differ between backends.

## Decision
<!-- section: decision -->

Backend specifics live only in the `GraphStore` adapter. Services, domain objects and ontology do not know which backend they use. The specification asks for one adapter per dialect. The code has one `GraphStore` with a table of dialect entries in `graph/dialects.py`.

## Consequences
<!-- section: consequences -->

- A new backend needs a new dialect entry, not a change to the services.
- Each backend with native search needs a small raw-Cypher path that must be tested.
- Backends without a native entry search by brute force in Python (see [backend portability](../08-backend-portability.md)).

Origin: ADR-005 in `spec/10-rag-concept.md` (German).
