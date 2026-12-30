---
type: adr
title: "0010. Use Pydantic AI for model calls"
sources:
  - packages/runic-rag/runic/rag/documents
  - packages/runic-rag/runic/rag/extraction
  - packages/runic-rag/runic/rag/ingestion
  - packages/runic-rag/runic/rag/retrieval
---

# 0010. Use Pydantic AI for model calls

## Status
<!-- section: status -->

Accepted, 2026-06-21.

## Context
<!-- section: context -->

Extraction needs structured output and synthesis needs a model client. An own abstraction, or the LLM layer of LangChain or LlamaIndex, would add code or a heavy dependency.

## Decision
<!-- section: decision -->

Extraction and synthesis use a Pydantic AI `Agent`. runic has no model layer of its own.

## Consequences
<!-- section: consequences -->

- Validated structured output, with enums carrying the type constraint of ADR 0006.
- Coupled to the stability of the Pydantic AI API.

Origin: ADR-010 in `spec/10-rag-concept.md` (German).
