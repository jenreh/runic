---
type: adr
title: "0025. Generate classes, migration and pipeline from the ontology file"
sources:
  - packages/runic-rag/runic/rag/ontology/generate.py
  - packages/runic-rag/runic/rag/ontology/templates.py
---

# 0025. Generate classes, migration and pipeline from the ontology file

## Status
<!-- section: status -->

Accepted, 2026-12-26. The specification marks it Proposed until the branch `feature/rag-ontology-graph` is merged. It was merged (pull request 17) and released in v0.9.0.

## Context
<!-- section: context -->

Classes created at runtime from the file are unknown to the editor and the type checker, and their indexes have no migration.

## Decision
<!-- section: decision -->

`python -m runic.rag generate` writes a Python package with classes, a migration and a pipeline. Custom code lives in `custom.py`, which is never overwritten. `--check` reports an outdated package in CI. Runtime classes remain possible.

## Consequences
<!-- section: consequences -->

- Own queries can use typed classes.
- The generator must run after each change to the file.

Origin: ADR-025 in `spec/10-rag-concept.md` (German).
