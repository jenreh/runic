---
type: adr
title: "0013. Use graspologic for community detection"
sources:
  - packages/runic-rag/runic/rag
---

# 0013. Use `graspologic` for community detection

## Status
<!-- section: status -->

Accepted, 2026-06-21. Never implemented. [ADR 0032](0032-communities-as-own-step.md) (Proposed, on a branch) replaces it.

## Context
<!-- section: context -->

Leiden is the standard algorithm. `leidenalg` is GPLv3 and `python-igraph` is GPL. `graspologic` is MIT.

## Decision
<!-- section: decision -->

The default community builder uses `graspologic`. The GPL packages would only be available behind a separate extra.

## Consequences
<!-- section: consequences -->

- The core stays under a permissive licence.
- Its maintenance and NumPy compatibility had to be checked. That check later led to ADR 0032.

Origin: ADR-013 in `spec/10-rag-concept.md` (German).
