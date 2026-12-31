---
type: adr
title: "0035. Put backend differences behind driver, dialect and adapter protocols"
sources:
  - runic/ogm/driver
  - runic/ogm/schema
  - runic/migrate/adapters
  - spec/07-multi-backend-schema-implementation-plan.md
---

# 0035. Put backend differences behind driver, dialect and adapter protocols

## Status
<!-- section: status -->

Accepted. Date not recorded in the specification.

## Context
<!-- section: context -->

The first OGM plan targeted FalkorDB only. Other Cypher databases differ in id functions, vector and fulltext search, index DDL, transactions and supported Cypher.

## Decision
<!-- section: decision -->

Each backend has a `GraphDriver` with a `GraphDialect`, and migrations have a `GraphAdapter` per backend. Index and schema management use the adapter. A construct a backend cannot parse raises `NotImplementedError` before the statement is sent.

## Consequences
<!-- section: consequences -->

- A new backend is added by implementing these protocols (see [adding a backend](../../development/adding-a-backend.md)).
- Features differ between backends, and applications must handle refusals.
