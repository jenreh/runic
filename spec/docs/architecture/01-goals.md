---
type: goals
sources:
  - spec/01-migrate-concept.md
  - spec/10-rag-concept.md
  - runic/ogm/driver
  - packages/runic-rag/runic/rag
---

# Goals

## Goals
<!-- section: goals -->

| Goal | What it means | How the design supports it |
| --- | --- | --- |
| One code base for several graph databases | Application code stays largely the same when the backend changes. | Driver, dialect and adapter protocols ([0035](09-decisions/0035-backend-differences-behind-protocols.md), [portability](08-backend-portability.md)) |
| Schema changes are versioned, testable and reversible where the database allows it | Changes to indexes and constraints are scripts with history, checks and rollback. | Revision graph, stamp after success, snapshots ([0034](09-decisions/0034-stamp-after-success.md)) |
| Graph-RAG with little own machinery | No own store and no own model layer. | Thin layer on the mapper and migrations ([0001](09-decisions/0001-thin-sdk-on-runic.md), [0010](09-decisions/0010-pydantic-ai-for-model-calls.md)) |
| Answers can be checked | Every answer cites the chunks it used. | Provenance edges and a content layer ([0009](09-decisions/0009-provenance-through-mentions.md), [0020](09-decisions/0020-content-layer.md)) |
| Model cost stays bounded | A run cannot spend without limit, and repeated work is not paid twice. | Budget guard and cache ([0016](09-decisions/0016-budget-guard-and-cache.md)) |
| Failures are clear | A feature a backend lacks is refused with a readable error instead of broken Cypher. | `require_feature` in the dialect layer |

## Quality goals

In order of weight for design decisions:

1. **Portability** between Cypher backends.
2. **Correctness of schema changes**: a failed migration must not claim to be applied.
3. **Traceability** of extracted facts to their source.
4. **Testability**: protocols and constructor injection, and an embedded FalkorDB so that most tests need no server.
5. **Safe Cypher**: values are query parameters, identifiers are validated or escaped (see [safety](../safety/safety.md)).

## Stakeholders

- Application developers use the mapper, the RAG facade and the Python API.
- Operators and CI run the `runic` command line.
- Contributors add backends, readers and adapters.
