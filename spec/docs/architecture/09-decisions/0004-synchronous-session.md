---
type: adr
title: "0004. Use the synchronous session only"
sources:
  - packages/runic-rag/runic/rag
---

# 0004. Use the synchronous session only

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

The mapper offers `Session` and `AsyncSession`. The RAG layer should support several backends with little maintenance.

## Decision
<!-- section: decision -->

`runic.rag` is synchronous throughout. Model calls use `Agent.run_sync()`. An async path would mean two code paths for every backend, and `AsyncSession` forbids lazy loading.

## Consequences
<!-- section: consequences -->

- One code path and a simpler mental model.
- Throughput comes from a thread pool ([ADR 0015](0015-thread-pool-and-rate-limiter.md)) instead of `asyncio.gather`.

Origin: ADR-004 in `spec/10-rag-concept.md` (German).
