---
type: adr
title: "0030. Relations between documents and versions"
sources:
  - spec/14-rag-document-structure-concept.md
---

# 0030. Relations between documents and versions

## Status
<!-- section: status -->

Proposed, 2026-12-29. Implemented on branch `feature/automatic-document-structure` (phases 5 to 7 of the structure plan). Nothing is merged or released.

## Context
<!-- section: context -->

Documents have no relation to each other. A new version with the same source deletes the old one; with another source, both answer.

## Decision
<!-- section: decision -->

A `RELATED_DOCUMENT` edge with a `kind` (`replaces`, `annex_of`, `amends`, `drops`, `references`, or an own kind). A replaced version stays in the graph and is left out of answers unless asked for. When contract B replaces contract A, B takes over A's annexes, computed for a date and not stored. The property `document_relations` of a document holds all its relations, and the edges are created from it after each change. So the order of ingestion does not matter. Questions read only the property.

A single `supersedes` field would not cover annexes and references. Guessing the newest version from a number would risk hiding a valid document.

## Consequences
<!-- section: consequences -->

- Old versions stay findable and a normal question does not mix versions.
- Someone has to say which document replaces which, and every search has to know which sources apply on a date.
- Whether a document is valid, and which annexes a contract has, is computed for each question from the dates and the stored relations, and never stored. Removing the new version therefore makes the old one valid again.
- An old contract keeps the annexes of its last valid day. If this day is not known, a newer version of an annex only counts if it was stated for the old contract too.
- A `drops` relation of an amendment also counts for the contract that it amends, until the amendment expires or is replaced. An amendment that no longer applies must not hide a valid annex.
- Titles such as "Annex C to Contract A" create `annex_of`, but only if exactly one document fits. `replaces` never comes from a title.
- Names of other documents in a text create `references` without a model. The names are stored in the property `document_names`, so a relation can appear when its document arrives. A name that fits several documents creates none, except if they are versions of one document. Then the version that is valid on the day of the ingestion counts.
- For each new document, the texts of all others are searched for its title.
- Every question reads the relations of all documents. In a test without a database, the rules took 29 ms for 5,000 documents.
- A thing has one value for each attribute. `value_sources` names the document behind each value and description, so a question gets the value of a document that it may use. With `include_outdated`, only the value that was stored last is shown.

Origin: ADR-030 in `spec/10-rag-concept.md` (German).
