---
type: adr
title: "0016. Limit model cost with a budget and a cache"
sources:
  - packages/runic-rag/runic/rag/core/concurrency.py
---

# 0016. Limit model cost with a budget and a cache

## Status
<!-- section: status -->

Accepted, 2026-06-21. The lazy community summaries were never implemented; [ADR 0032](0032-communities-as-own-step.md) (Proposed, on a branch) replaces that part.

## Context
<!-- section: context -->

Model calls for extraction and summaries dominate the cost.

## Decision
<!-- section: decision -->

A `BudgetGuard` enforces hard limits on calls and tokens. Extra extraction passes are off by default. Extraction and embedding results are cached by content hash. Community summaries would be written lazily, when a question needs them.

## Consequences
<!-- section: consequences -->

- Cheap defaults, thorough runs on request, hard upper limits.
- The cache stores results on disk (see [safety](../../safety/safety.md)).

Origin: ADR-016 in `spec/10-rag-concept.md` (German).
