---
type: adr
title: "0027. Paragraphs, tables and figures become nodes"
sources:
  - spec/runic-rag-structure-concept.md
---

# 0027. Paragraphs, tables and figures become nodes

## Status
<!-- section: status -->

Proposed, 2026-12-29. Implemented on branch `feature/automatic-document-structure` (phases 1 and 3 of the structure plan), not merged or released. Without an ontology file the chunker only sees text, so short paragraphs are not joined there.

## Context
<!-- section: context -->

The graph knows sections, pages and chunks but not what the author wrote. A table split into several chunks is no longer recognisable as one table. The same node was called `Chunk` in the graph and "passage" in search.

## Decision
<!-- section: decision -->

A `ContentElement` with a `kind` of text, table or figure sits between section and chunk. Short paragraphs share one chunk; a long element has several. Every part of a table starts with title and header rows. `NEXT_SECTION` and `NEXT_ELEMENT` keep the reading order. Only the name "Chunk" remains.

One chunk per paragraph would give too little content. A label for each kind is not possible on Apache AGE, which stores one label per node.

## Consequences
<!-- section: consequences -->

- A search can walk from a hit to its section, chapter and document.
- Public names with "passage" change, and existing graphs need a new ingestion.

Origin: ADR-027 in `spec/runic-graph-rag-concept.md` (German).
