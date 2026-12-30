---
type: adr
title: "0018. No N+1 queries in retrieval"
sources:
  - packages/runic-rag/runic/rag/graph/store.py
---

# 0018. No N+1 queries in retrieval

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

Lazy loading in the synchronous session can cause one query for each result.

## Decision
<!-- section: decision -->

Retrieval reads are batched and the hop depth is limited (setting `max_hops`, default 2). Lazy access in a hot path counts as a bug.

## Consequences
<!-- section: consequences -->

- The number of queries is predictable. The store uses `IN $keys` queries and bounded paths.
- A developer has to declare which relations each read needs.

Origin: ADR-018 in `spec/10-rag-concept.md` (German).
