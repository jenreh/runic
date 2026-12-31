---
type: adr
title: "0031. An ontology only suggests document relations"
sources:
  - spec/14-rag-document-structure-concept.md
---

# 0031. An ontology only suggests document relations

## Status
<!-- section: status -->

Proposed, 2026-12-29. Implemented on branch `feature/automatic-document-structure` (phase 6 of the structure plan). Nothing is merged or released.

## Context
<!-- section: context -->

Contracts contain sentences such as "annex C is dropped". What a wording means depends on the field, and a model can misread it.

## Decision
<!-- section: decision -->

A relation type can declare `document_relation`. Normal extraction then creates a suggestion with a quote and `review: open`. It takes effect only after a person or the application confirms it. A rejected suggestion does not come back. `references` needs no confirmation, because it hides no document.

The suggestions are read again from the graph after each change of a document. So a suggestion goes away together with its text, and it appears when a named document arrives later.

## Consequences
<!-- section: consequences -->

- No extra model call, and existing ontology files stay valid.
- The application needs a place to confirm suggestions.
- Older versions of runic reject a file with the new field.

Origin: ADR-031 in `spec/10-rag-concept.md` (German).
