---
type: adr
title: "0032. Build communities as a separate step with graspologic-native"
sources:
  - spec/14-rag-document-structure-concept.md
---

# 0032. Build communities as a separate step with `graspologic-native`

## Status
<!-- section: status -->

Proposed, 2026-12-29. Implemented on branch `feature/automatic-document-structure` (phase 10 of the structure plan). Nothing is merged or released. It replaces ADR 0013 and part of ADR 0016.

## Context
<!-- section: context -->

Questions about a whole collection need summaries. `graspologic` cannot be installed from ready-made packages on Python 3.14. ADR 0016 wanted summaries only at query time.

## Decision
<!-- section: decision -->

`build_communities()` and a `communities` command read only the graph and run independently of ingestion, off until `RUNIC_RAG_COMMUNITIES__ENABLED` is set. Leiden from `graspologic-native` (MIT) sits behind a `CommunityDetector` port. A run writes all summaries, and a dry run names the number of model calls first. A `global` mode searches the summaries and cites chunks.

## Consequences
<!-- section: consequences -->

- The cost is known before the run, and a new run pays only for changed communities.
- After new documents the communities are out of date until the step runs again.
- The extra `runic-rag[communities]` installs `graspologic-native`, whose function `hierarchical_leiden` the default detector calls with a fixed seed.
- A dry run names the largest number of model calls, because it does not look into the cache.

Origin: ADR-032 in `spec/10-rag-concept.md` (German).
