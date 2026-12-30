---
type: adr
title: "0036. Cut runic.rag into one package per feature"
sources:
  - packages/runic-rag
  - pyproject.toml
---

# 0036. Cut `runic.rag` into one package per feature

## Status
<!-- section: status -->

Accepted, 2026-12-30. It keeps the ports of [0002](0002-hexagonal-ports.md) and moves each one to the feature that calls it. [0037](0037-separate-distributions.md) replaces the part about one distribution.

## Context
<!-- section: context -->

`runic.rag` had grown to about 19,600 lines. Most modules were at the top level or in folders named after their technical role (`adapters/`, `services/`), so one change touched several folders, and nothing checked which module could import which.

Options: keep the layout, cut it by feature inside the one distribution, or publish `runic-rag` as its own distribution.

## Decision
<!-- section: decision -->

`runic.rag` has the packages `core`, `ontology`, `documents`, `extraction`, `versions`, `ingestion`, `retrieval`, `corrections` and `graph` ([building blocks](../05-building-blocks.md)). The import-linter contracts in `pyproject.toml` fix the direction of the imports, and `task lint` and CI run them.

The import paths that the documentation and the generated code use stay. They are modules that re-export the same objects. The `__init__.py` of a feature has no exports: the facade loads everything at once, and re-exports there would add import cycles.

runic stays one distribution. The extras already keep the large dependencies optional.

## Consequences
<!-- section: consequences -->

- A change to one feature stays in one folder, and a wrong import fails the check.
- Code that imports a module which was never documented, such as `runic.rag.services.lists`, has to change. This is a breaking change.
- `GraphStore` stays one class in `graph/`, so a new statement for a feature is written there.
