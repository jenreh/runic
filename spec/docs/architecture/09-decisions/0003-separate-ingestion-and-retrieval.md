---
type: adr
title: "0003. Separate the write path from the read path"
sources:
  - packages/runic-rag/runic/rag/ingestion
  - packages/runic-rag/runic/rag/retrieval
  - packages/runic-rag/runic/rag/corrections
  - packages/runic-rag/runic/rag/versions
---

# 0003. Separate the write path from the read path

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

Building the graph and querying it have different responsibilities, life cycles and scaling behaviour.

## Decision
<!-- section: decision -->

An `IngestionService` (commands) and a `RetrievalService` (queries) instead of one general service. Full CQRS with separate read and write models is not needed: both sides use the same nodes.

## Consequences
<!-- section: consequences -->

- Each side can be tested and tuned alone.
- The facade has slightly more wiring.

Origin: ADR-003 in `spec/10-rag-concept.md` (German).
