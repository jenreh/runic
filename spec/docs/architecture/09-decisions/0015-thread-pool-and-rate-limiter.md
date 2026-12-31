---
type: adr
title: "0015. Concurrency with threads and a rate limiter"
sources:
  - packages/runic-rag/runic/rag/core/concurrency.py
  - packages/runic-rag/runic/rag/ingestion/service.py
---

# 0015. Concurrency with threads and a rate limiter

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

Follows from ADR 0004. Model calls wait on the network, providers limit requests per minute, and a session is not thread-safe.

## Decision
<!-- section: decision -->

Chunks are extracted in parallel with a thread pool. A token-bucket rate limiter guards the model calls. All graph writes happen in one thread, after the parallel part.

## Consequences
<!-- section: consequences -->

- Parallel requests without async, and no write contention.
- Pool size and limits are settings to tune.

Origin: ADR-015 in `spec/10-rag-concept.md` (German).
