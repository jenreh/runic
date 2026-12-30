---
type: adr
title: "0023. Import tables without a model"
sources:
  - packages/runic-rag/runic/rag/extraction/tables.py
---

# 0023. Import tables without a model

## Status
<!-- section: status -->

Accepted, 2026-12-26. The specification marks it Proposed until the branch `feature/rag-ontology-graph` is merged. It was merged (pull request 17) and released in v0.9.0.

## Context
<!-- section: context -->

Large tables are too long for small models, and values slip into the wrong column.

## Decision
<!-- section: decision -->

A second YAML file says what each column means, and code reads the rows. Values under an empty or duplicate header go into the report, not into the graph. A model that maps columns on every run would give changing results.

## Consequences
<!-- section: consequences -->

- Thousands of rows need no model call.
- Someone has to write the mapping once.

Origin: ADR-023 in `spec/10-rag-concept.md` (German).
