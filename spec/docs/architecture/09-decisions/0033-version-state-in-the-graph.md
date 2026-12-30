---
type: adr
title: "0033. Keep the migration version in the graph"
sources:
  - runic/migrate/adapters
  - spec/01-migrate-concept.md
---

# 0033. Keep the migration version in the graph

## Status
<!-- section: status -->

Accepted. Date not recorded in the specification.

## Context
<!-- section: context -->

Graph databases have no version table. The options were a node inside the graph or a key outside it, such as a Redis key.

## Decision
<!-- section: decision -->

The current revision is a node inside the graph being migrated. A node travels with `GRAPH.COPY`, dumps and replication, so the version and the data cannot drift apart. The label is `_FalkorMigrateVersion` on FalkorDB and `_RunicMigrateVersion` on the other backends.

## Consequences
<!-- section: consequences -->

- A copied graph knows its revision.
- Deleting the graph loses the version; `runic stamp` sets it again.
- Code that reads the whole graph has to skip the version node.
