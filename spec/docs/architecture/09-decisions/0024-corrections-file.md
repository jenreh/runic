---
type: adr
title: "0024. Keep human corrections in their own file"
sources:
  - packages/runic-rag/runic/rag/corrections/schema.py
  - packages/runic-rag/runic/rag/graph/corrections.py
---

# 0024. Keep human corrections in their own file

## Status
<!-- section: status -->

Accepted, 2026-12-26. The specification marks it Proposed until the branch `feature/rag-ontology-graph` is merged. It was merged (pull request 17) and released in v0.9.0.

## Context
<!-- section: context -->

A new ingestion overwrites changes a person made in the graph. Locking corrected nodes would hide what was changed and why.

## Decision
<!-- section: decision -->

Corrections are lines in a JSONL file. They are applied after every ingestion and name types and relations by `id`. A new value in a document that contradicts a correction does not overwrite it; the report asks about it.

## Consequences
<!-- section: consequences -->

- Corrections can be versioned and undone.
- The file must be applied after each ingestion.

Origin: ADR-024 in `spec/10-rag-concept.md` (German).
