---
type: adr
title: "0030. Relations between documents and versions"
sources:
  - spec/runic-rag-structure-concept.md
---

# 0030. Relations between documents and versions

## Status
<!-- section: status -->

Proposed, 2026-12-29. Not implemented (planned for phases 5 and 6).

## Context
<!-- section: context -->

Documents have no relation to each other. A new version with the same source deletes the old one; with another source, both answer.

## Decision
<!-- section: decision -->

A `RELATED_DOCUMENT` edge with a `kind` (`replaces`, `annex_of`, `amends`, `drops`, `references`, or an own kind). A replaced version stays in the graph and is left out of answers unless asked for. When contract B replaces contract A, B takes over A's annexes, computed for a date and not stored. The relations are also stored as a property of the document, so the order of ingestion does not matter.

A single `supersedes` field would not cover annexes and references. Guessing the newest version from a number would risk hiding a valid document.

## Consequences
<!-- section: consequences -->

- Old versions stay findable and a normal question does not mix versions.
- Someone has to say which document replaces which, and every search has to know which sources apply on a date.

Origin: ADR-030 in `spec/runic-graph-rag-concept.md` (German).
