---
type: adr
title: "0008. Declare indexes on the model fields"
sources:
  - packages/runic-rag/runic/rag/ontology/models.py
  - runic/ogm/schema
---

# 0008. Declare indexes on the model fields

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

runic has index annotations on fields, `SchemaManager.sync_schema()`, `runic baseline` and versioned revisions.

## Decision
<!-- section: decision -->

Indexes and constraints are declared with `Field(...)` on the model. Development uses `sync_schema()`. Production uses `runic baseline` followed by revisions.

## Consequences
<!-- section: consequences -->

- The model is the single source of the schema.
- The vector dimension must be corrected once after `baseline`, because the model holds a placeholder of `0`.

Origin: ADR-008 in `spec/10-rag-concept.md` (German).
