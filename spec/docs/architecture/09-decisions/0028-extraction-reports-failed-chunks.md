---
type: adr
title: "0028. Extraction always runs and reports failed chunks"
sources:
  - spec/runic-rag-structure-concept.md
---

# 0028. Extraction always runs and reports failed chunks

## Status
<!-- section: status -->

Proposed, 2026-12-29. Implemented on branch `feature/automatic-document-structure` (phase 4 of the structure plan), not merged or released.

## Context
<!-- section: context -->

Before this decision, one failed chunk kept the whole document out of the graph. Without an ontology file, a relation whose entity was missing from the answer disappeared without notice.

## Decision
<!-- section: decision -->

Entities and relations are always extracted. Temporary errors are retried and wrong settings fail at once. A new document is stored even if single chunks fail; each chunk has an `extraction_status`, and `extract_missing()` catches up. A complete version is never replaced by an incomplete one. An application can switch extraction off.

## Consequences
<!-- section: consequences -->

- Missing chunks are reported and can be filled in without the file.
- A document can be incomplete for a while, and the application has to check the report.
- A failed answer costs money too, so the budget counts it. The limit can be passed by the calls that run at the same time.
- An incomplete document whose ontology version has changed needs a new ingestion, because one document must not mix two versions.

Origin: ADR-028 in `spec/runic-graph-rag-concept.md` (German).
