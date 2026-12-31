---
type: adr
title: "0026. Docling reads documents behind a DocumentReader port"
sources:
  - packages/runic-docling
  - packages/runic-rag/runic/rag/documents/layout.py
  - packages/runic-rag/runic/rag/core/ports.py
  - packages/runic-rag/runic/rag/documents/ports.py
  - packages/runic-rag/runic/rag/retrieval/ports.py
---

# 0026. Docling reads documents behind a `DocumentReader` port

## Status
<!-- section: status -->

Proposed, 2026-12-29. Implemented on branch `feature/automatic-document-structure` (phase 2 of the structure plan), not merged or released. It replaces decisions of the older Docling concept. [0037](0037-separate-distributions.md) moved the reader into `runic-docling`, so the `graphrag` extra and the torch install for every user are gone.

## Context
<!-- section: context -->

The built-in readers found no headings or tables in PDF files. The add-on `runic-rag-docling` found both but returned finished chunks, losing most of the structure.

Options: keep Docling as an add-on, or use it directly in the core.

## Decision
<!-- section: decision -->

The `graphrag` extra installs Docling. Docling sits behind the `DocumentReader` port, which returns a neutral `DocumentLayout`. The rules for headings, page headers and captions are in `layout.py` and apply to every reader. Only the adapter imports Docling, and it loads it on first use. Local Docling and `docling-serve` remain available. `DocumentParser`, `DocumentChunker`, `PdfReader` and the separate package go.

Services such as Azure Document Intelligence should be able to read later, so Docling is not used directly in the core.

## Consequences
<!-- section: consequences -->

- Every document gets the same kind of structure, and a new reader needs only an adapter that shared tests check.
- Every user of `runic.rag` installs torch, which on Linux can be several gigabytes.
- Own implementations of the removed ports have to be changed.

Origin: ADR-026 in `spec/10-rag-concept.md` (German).
