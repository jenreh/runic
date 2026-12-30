---
type: adr
title: "0017. Hybrid retrieval fused with reciprocal rank fusion"
sources:
  - packages/runic-rag/runic/rag/retrieval/retrievers.py
  - packages/runic-rag/runic/rag/retrieval/reranking.py
---

# 0017. Hybrid retrieval fused with reciprocal rank fusion

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

Vector search alone recalls multi-step and thematic questions badly. Community search by default is too expensive.

## Decision
<!-- section: decision -->

Vector, fulltext and theme retrievers are combined, and `RRFReranker` fuses their results. A cross-encoder reranker is optional. The mode picks the retrievers with a dispatch table.

## Consequences
<!-- section: consequences -->

- Better recall without community cost, and each retriever can be tested alone.
- Fusion adds complexity. [ADR 0021](0021-search-chunks-in-every-mode.md) adds chunk search in every mode.

Origin: ADR-017 in `spec/10-rag-concept.md` (German).
