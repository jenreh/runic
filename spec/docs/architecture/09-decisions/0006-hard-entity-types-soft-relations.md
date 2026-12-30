---
type: adr
title: "0006. Fixed entity types, free relation types"
sources:
  - packages/runic-rag/runic/rag/ontology/models.py
---

# 0006. Fixed entity types, free relation types

## Status
<!-- section: status -->

Accepted, 2026-06-21. For graphs built with an ontology file, [ADR 0019](0019-ontology-file-with-typed-edges.md) replaces it.

## Context
<!-- section: context -->

Without any schema, entity types multiply. A rigid schema needs modelling up front.

## Decision
<!-- section: decision -->

Entity types are a fixed set: polymorphic node labels, and an enum that constrains the model. Relation types stay free and are stored as a property.

## Consequences
<!-- section: consequences -->

- Clean entity labels and flexible relations without a migration.
- Retrieval has to treat the two differently: a label on one side, a property on the other.

Origin: ADR-006 in `spec/10-rag-concept.md` (German).
