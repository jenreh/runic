---
type: adr
title: "0034. Stamp after success, snapshot where possible"
sources:
  - runic/migrate/context.py
  - spec/01-migrate-concept.md
---

# 0034. Stamp after success, snapshot where possible

## Status
<!-- section: status -->

Accepted. Date not recorded in the specification.

## Context
<!-- section: context -->

The design started from FalkorDB, which has no transaction over several statements and no transactional DDL. A migration with several statements is not atomic.

## Decision
<!-- section: decision -->

The version is stamped only after a revision succeeded. A revision can ask for a graph snapshot (`snapshot = True`), which is restored on failure. A revision can be marked `irreversible`, and downgrading over it needs `--force`. Migration steps should be written so they can run again.

## Consequences
<!-- section: consequences -->

- A failed run leaves the version at the last complete revision.
- Without a snapshot, a failed revision can leave a partly changed graph.
- Only the FalkorDB adapter supports snapshots; other adapters log a warning and run without one.
