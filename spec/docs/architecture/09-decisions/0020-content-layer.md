---
type: adr
title: "0020. A content layer of documents, sections, pages and chunks"
sources:
  - packages/runic-rag/runic/rag/documents/content.py
  - packages/runic-rag/runic/rag/graph/content.py
---

# 0020. A content layer of documents, sections, pages and chunks

## Status
<!-- section: status -->

Accepted, 2026-12-26. The specification marks it Proposed until the branch `feature/rag-ontology-graph` is merged. It was merged (pull request 17) and released in v0.9.0.

## Context
<!-- section: context -->

The graph knew only chunks with a source, so the text around a hit was not reachable.

## Decision
<!-- section: decision -->

Every ingestion writes `ContentDocument`, `ContentSection`, `ContentPage` and the `NEXT_CHUNK` chain. Every entity and relation names the chunks it comes from. A changed source replaces the old text.

[0027](0027-elements-as-nodes.md) adds a `ContentElement` node between section and chunk. It is on the branch and not released.

## Consequences
<!-- section: consequences -->

- Every fact can be traced to a page. `find_gaps()` checks this.
- The graph has more nodes, and older graphs need a new ingestion.

Origin: ADR-020 in `spec/10-rag-concept.md` (German).
