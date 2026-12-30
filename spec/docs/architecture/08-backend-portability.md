---
title: Backend portability
sources:
  - runic/ogm/driver
  - runic/migrate/adapters
  - packages/runic-rag/runic/rag/graph/dialects.py
  - runic/cypher.py
---

# Backend portability

Which backend can do what is listed in the [feature matrix](https://runic.rehpoehler.de/en/latest/ogm/drivers.html). This page shows the four places where the differences are handled.

## Four layers

| Layer | Extension point | Handles |
| --- | --- | --- |
| Query execution | `GraphDriver`, optionally `TransactionalGraphDriver` and `AsyncGraphDriver` | Protocol and transactions |
| Cypher text | `GraphDialect` | Generated ids, type wrappers, vector and fulltext calls, result wrapping |
| Schema and migrations | `GraphAdapter` and `IndexAdapter` | DDL, version node, snapshots, introspection |
| RAG search | dialect table in `packages/runic-rag/runic/rag/graph/dialects.py` | Native vector and fulltext calls, score normalisation |

## Refusing instead of guessing

A dialect declares only the features it lacks, in `unsupported_features`; anything it does not name counts as supported. `require_feature` raises `NotImplementedError` with the construct and backend name before anything is sent. Which backend lacks what is in the [feature matrix](https://runic.rehpoehler.de/en/latest/ogm/drivers.html). The burden is on the unusual backend: a new dialect that declares nothing is assumed to support everything.

## RAG search paths

The dialect table in `graph/dialects.py` holds a native vector and fulltext call per backend, or none. Without one, the store loads all candidates and scores them in memory. [Configuration](https://runic.rehpoehler.de/en/latest/rag/configuration.html) names the backends of each kind.

The brute-force path works everywhere but its cost grows with the size of the graph. If a native index is missing, vector search falls back to brute force and fulltext search returns no hits. Both log a warning. Every other error is raised.

## Identifiers and values

Labels, relationship types and property names cannot be query parameters. Model names are validated against a simple identifier pattern when the class is defined, and `runic.cypher` escapes identifiers and strings that come from elsewhere. All values are passed as parameters.
