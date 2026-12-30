---
type: adr
title: "0009. Link every extracted fact to its chunk"
sources:
  - packages/runic-rag/runic/rag/ontology/models.py
---

# 0009. Link every extracted fact to its chunk

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

Answers should cite their sources, and wrong entity merges should be traceable.

## Decision
<!-- section: decision -->

A chunk links to each entity it names with `MENTIONS`, and a relation records the chunk it came from. A full episode subgraph was left for a later phase.

## Consequences
<!-- section: consequences -->

- Answers can cite chunks, and extraction errors are easier to debug.
- The graph has more edges.

Origin: ADR-009 in `spec/10-rag-concept.md` (German).
