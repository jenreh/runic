---
type: adr
title: "0028. Extraction always runs and reports failed chunks"
sources:
  - spec/runic-rag-structure-concept.md
---

# 0028. Extraction always runs and reports failed chunks

## Status
<!-- section: status -->

Proposed, 2026-12-29. Not implemented (phase 4 of the plan).

## Context
<!-- section: context -->

If the model fails on one chunk, today the whole document is not stored. Without an ontology file, a relation whose entity is missing from the answer disappears without notice.

## Decision
<!-- section: decision -->

Entities and relations are always extracted. Temporary errors are retried and wrong settings fail at once. A new document is stored even if single chunks fail; each chunk has an `extraction_status`, and `extract_missing()` catches up. A complete version is never replaced by an incomplete one. An application can switch extraction off.

## Consequences
<!-- section: consequences -->

- Missing chunks are reported and can be filled in without the file.
- A document can be incomplete for a while, and the application has to check the report.

Origin: ADR-028 in `spec/runic-graph-rag-concept.md` (German).
