---
type: adr
title: "0029. Embed the title and the chapter path with each chunk"
sources:
  - spec/runic-rag-structure-concept.md
---

# 0029. Embed the title and the chapter path with each chunk

## Status
<!-- section: status -->

Proposed, 2026-12-29. Implemented on branch `feature/automatic-document-structure` (phase 5 of the structure plan), not merged or released.

## Context
<!-- section: context -->

The embedding holds the chapter path but not the title, so "the pressure is 5 bar" matches every manual.

Option: let a model write a context sentence per chunk. That costs one call per chunk.

## Decision
<!-- section: decision -->

The embedded text is title, chapter path and chunk. The stored `text` stays the text of the document. The setting `embedding.context` restores the old behaviour so the effect can be measured.

## Consequences
<!-- section: consequences -->

- Chunks from similar documents should be easier to tell apart. The evaluation has not shown this yet.
- A new title needs new embeddings.

Origin: ADR-029 in `spec/runic-graph-rag-concept.md` (German).
