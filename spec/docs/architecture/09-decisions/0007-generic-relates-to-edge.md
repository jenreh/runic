---
type: adr
title: "0007. One RELATES_TO edge with a rel_type property"
sources:
  - packages/runic-rag/runic/rag/ontology/models.py
---

# 0007. One `RELATES_TO` edge with a `rel_type` property

## Status
<!-- section: status -->

Accepted, 2026-06-21. For graphs built with an ontology file, [ADR 0019](0019-ontology-file-with-typed-edges.md) replaces it.

## Context
<!-- section: context -->

[ADR 0006](0006-hard-entity-types-soft-relations.md) leaves relation types free. An edge label per relation type would need a declared relation and a migration for every new type.

## Decision
<!-- section: decision -->

One declared edge, `RELATES_TO`, carries `rel_type`, `description` and `confidence`.

## Consequences
<!-- section: consequences -->

- New relation types need no schema change, and writing the same relation twice is harmless.
- Queries cannot filter by edge label. Frequent types would have to be promoted to their own relation.

Origin: ADR-007 in `spec/10-rag-concept.md` (German).
