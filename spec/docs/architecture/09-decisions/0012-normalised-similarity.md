---
type: adr
title: "0012. Vector similarity is normalised to the range 0 to 1"
sources:
  - packages/runic-rag/runic/rag/graph/dialects.py
---

# 0012. Vector similarity is normalised to the range 0 to 1

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

FalkorDB returns a cosine distance, Neo4j a cosine similarity, and they address indexes differently.

## Decision
<!-- section: decision -->

The store returns a normalised similarity between 0 and 1. A FalkorDB distance is converted with `(2 - score) / 2`. The thresholds of the core use this one scale.

## Consequences
<!-- section: consequences -->

- The resolution threshold does not depend on the backend.
- Each backend with a native search needs a verified conversion and index naming.

Origin: ADR-012 in `spec/10-rag-concept.md` (German).
