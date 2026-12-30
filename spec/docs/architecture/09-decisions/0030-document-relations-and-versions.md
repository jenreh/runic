---
type: adr
title: "0030. Relations between documents and versions"
sources:
  - spec/runic-rag-structure-concept.md
---

# 0030. Relations between documents and versions

## Status
<!-- section: status -->

Proposed, 2026-12-29. On branch `feature/automatic-document-structure`, `replaces` and the rules for outdated documents are implemented (phase 5 of the structure plan). The other kinds and the annexes follow in phase 6. Nothing is merged or released.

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
- Whether a document is valid is computed for each question from the dates and the `replaces` edges, and never stored. Removing the new version therefore makes the old one valid again.
- A thing has one value for each attribute. `value_sources` names the document behind each value and description, so a question gets the value of a document that it may use. With `include_outdated`, only the value that was stored last is shown.

Origin: ADR-030 in `spec/runic-graph-rag-concept.md` (German).
