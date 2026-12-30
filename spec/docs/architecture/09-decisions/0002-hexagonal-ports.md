---
type: adr
title: "0002. Ports and adapters with Protocol interfaces"
sources:
  - packages/runic-rag/runic/rag/core/ports.py
  - packages/runic-rag/runic/rag/documents/ports.py
  - packages/runic-rag/runic/rag/retrieval/ports.py
---

# 0002. Ports and adapters with Protocol interfaces

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

Every pipeline step (chunking, extraction, resolution, embedding, retrieval, reranking) has several reasonable implementations.

Options: concrete classes with inheritance, one large base class, or small `typing.Protocol` ports.

## Decision
<!-- section: decision -->

The core depends only on `typing.Protocol` ports. Adapters connect Pydantic AI, embedding providers and runic. Dependencies are passed to constructors.

## Consequences
<!-- section: consequences -->

- Adapters can be tested alone, and a new strategy needs no change to the core.
- More files and indirection, which raises the entry barrier for occasional contributors.

Origin: ADR-002 in `spec/10-rag-concept.md` (German).
