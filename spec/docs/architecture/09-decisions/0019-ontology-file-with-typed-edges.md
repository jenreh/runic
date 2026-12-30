---
type: adr
title: "0019. An ontology file gives every relation its own edge type"
sources:
  - packages/runic-rag/runic/rag/ontology/file.py
  - packages/runic-rag/runic/rag/extraction/facts.py
---

# 0019. An ontology file gives every relation its own edge type

## Status
<!-- section: status -->

Accepted, 2026-12-26. The specification marks it Proposed until the branch `feature/rag-ontology-graph` is merged. It was merged (pull request 17) and released in v0.9.0.

## Context
<!-- section: context -->

With free relation types ([ADR 0006](0006-hard-entity-types-soft-relations.md), [ADR 0007](0007-generic-relates-to-edge.md)) a small model invents many names for one relation. Questions about a specific relation, an exact value or a complete list cannot be answered.

Options: keep the type as a property, or merge free relations afterwards. Neither allows filtering by edge type without mixing different relations.

## Decision
<!-- section: decision -->

A YAML file names types, attributes, relations and allowed type pairs. With the file, every relation gets its own edge type, the model may only use names from the file, and code checks every fact before it is written. What is not written appears in the report with the reason. Without a file, ADR 0006 and 0007 still apply.

## Consequences
<!-- section: consequences -->

- Readable queries and checked edge types.
- A new relation needs a new version of the file and a new ingestion.

Origin: ADR-019 in `spec/10-rag-concept.md` (German).
