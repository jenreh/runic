---
type: adr
title: "0022. Plan the question and build lists from the graph"
sources:
  - packages/runic-rag/runic/rag/retrieval/lists.py
  - packages/runic-rag/runic/rag/retrieval/questions.py
---

# 0022. Plan the question and build lists from the graph

## Status
<!-- section: status -->

Accepted, 2026-12-26. The specification marks it Proposed until the branch `feature/rag-ontology-graph` is merged. It was merged (pull request 17) and released in v0.9.0.

## Context
<!-- section: context -->

A search returns the best hits, not all of them. A model forgets entries in long texts and counts wrong.

Option: let the model write Cypher. Small models often write wrong queries, which would then need checking.

## Decision
<!-- section: decision -->

The model only plans and selects; code collects, compares and counts. It runs with an ontology file only. The behaviour is described under [retrieval](https://runic.rehpoehler.de/en/latest/rag/retrieval.html).

## Consequences
<!-- section: consequences -->

- The stated count always equals the length of the list.
- A list takes several model calls.

Origin: ADR-022 in `spec/10-rag-concept.md` (German).
