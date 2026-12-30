---
type: adr
title: "0014. Resolve entities in two stages"
sources:
  - packages/runic-rag/runic/rag/extraction/resolution.py
---

# 0014. Resolve entities in two stages

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

Without consolidation, extracted entities fall apart into variants. A single threshold is hard to justify.

## Decision
<!-- section: decision -->

First a deterministic key from the normalised name. Then vector matching, which merges at a similarity of at least `resolve_threshold` (default 0.92) within the same entity type. Optionally a model judges the grey band between 0.82 and 0.92; this is off by default.

## Consequences
<!-- section: consequences -->

- Most cases are decided cheaply and deterministically.
- The thresholds depend on the data and belong in an evaluation set.
- runic provides the hook for the model judge but ships no implementation, so the grey band is not merged.
- Names with digits only merge if they differ in signs or spaces. Two model numbers have nearly equal embeddings.

Origin: ADR-014 in `spec/10-rag-concept.md` (German).
