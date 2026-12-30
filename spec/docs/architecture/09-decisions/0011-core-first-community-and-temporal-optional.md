---
type: adr
title: "0011. Build the core first, community and temporal features later"
sources:
  - packages/runic-rag/runic/rag
---

# 0011. Build the core first, community and temporal features later

## Status
<!-- section: status -->

Accepted, 2026-06-21. The community and temporal features are not implemented.

## Context
<!-- section: context -->

Community detection with hierarchical summaries and bi-temporal data are powerful but expensive, and only some use cases need them.

## Decision
<!-- section: decision -->

The core is hybrid extraction and hybrid retrieval (phases 1 and 2). Community search (phase 3) and incremental or temporal data (phase 4) are optional additions.

## Consequences
<!-- section: consequences -->

- A smaller and cheaper core with clear extension points.
- Questions about a whole corpus are not covered yet. [ADR 0032](0032-communities-as-own-step.md) plans them.

Origin: ADR-011 in `spec/10-rag-concept.md` (German).
