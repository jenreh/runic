---
type: adr
title: "0021. Search chunks directly in every mode"
sources:
  - packages/runic-rag/runic/rag/retrieval/service.py
---

# 0021. Search chunks directly in every mode

## Status
<!-- section: status -->

Accepted, 2026-12-26. The specification marks it Proposed until the branch `feature/rag-ontology-graph` is merged. It was merged (pull request 17) and released in v0.9.0.

## Context
<!-- section: context -->

Chunks reached the context only through found entities, so simple questions failed when extraction had missed the entity.

Option: a separate chunk mode. The caller would have to know which question is simple.

## Decision
<!-- section: decision -->

Every mode searches chunks by meaning and by words and fuses the results with RRF. Neighbouring chunks and matching facts are added. The word search counts itself how rare a word is, because the FalkorDB fulltext score varies between runs.

## Consequences
<!-- section: consequences -->

- Simple questions need no complete graph.
- The context is longer, and answers can differ from 0.8.0.

Origin: ADR-021 in `spec/10-rag-concept.md` (German).
