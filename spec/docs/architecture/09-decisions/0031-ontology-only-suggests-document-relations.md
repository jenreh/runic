---
type: adr
title: "0031. An ontology only suggests document relations"
sources:
  - spec/runic-rag-structure-concept.md
---

# 0031. An ontology only suggests document relations

## Status
<!-- section: status -->

Proposed, 2026-12-29. Not implemented.

## Context
<!-- section: context -->

Contracts contain sentences such as "annex C is dropped". What a wording means depends on the field, and a model can misread it.

## Decision
<!-- section: decision -->

A relation type can declare `document_relation`. Normal extraction then creates a suggestion with a quote and `review: open`. It takes effect only after a person or the application confirms it. A rejected suggestion does not come back.

## Consequences
<!-- section: consequences -->

- No extra model call, and existing ontology files stay valid.
- The application needs a place to confirm suggestions.
- Older versions of runic reject a file with the new field.

Origin: ADR-031 in `spec/runic-graph-rag-concept.md` (German).
