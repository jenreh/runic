---
title: Risks and open checks
sources:
  - spec/15-rag-document-structure-implementation-plan.md
  - packages/runic-rag/runic/rag
  - .github/workflows/01_ci.yml
---

# Risks and open checks

## Technical risks

| Risk | Effect | Where |
| --- | --- | --- |
| No transaction on FalkorDB and Neptune Analytics | A failed ingestion write leaves a mixed graph. A second run does not always restore what a clean ingestion would have written: entities of the old version can stay, and entity resolution can then match new names against them. | [Runtime](06-runtime.md#rag-ingestion-write-path) |
| Question planning offers document titles to the model without a data rule | A title can try to steer what a question searches for. Not tested. | [Safety](../safety/safety.md#prompt-injection-and-data-leaks) |
| An application ignores `report.complete` | A document can stay in the graph without the facts of its failed chunks. `find_gaps()` counts them. | [0028](09-decisions/0028-extraction-reports-failed-chunks.md) |
| Brute-force search on five backends | Search time and memory grow with the graph. | [Portability](08-backend-portability.md#rag-search-paths) |
| Live schema reading only on FalkorDB and RelateDB | Autogenerate on other backends produces a full create script. | [Limitations](https://runic.rehpoehler.de/en/latest/migration/limitations.html) |
| `runic-docling` installs Docling and torch | Larger installs, several gigabytes on Linux. | [0026](09-decisions/0026-docling-behind-document-reader.md), [0037](09-decisions/0037-separate-distributions.md) |
| The grey band of entity resolution is never merged | No model judge is shipped although the setting exists. | [0014](09-decisions/0014-two-stage-entity-resolution.md) |

## Not verified

Recorded in `spec/15-rag-document-structure-implementation-plan.md`:

- The tests on Neo4j, Memgraph, ArcadeDB, Apache AGE and RelateDB have not run since the rename of phase 1. CI runs FalkorDB only.
- The effect of the changed prompt wording on answer quality is not measured.
- The server mode of the Docling reader was never tested against a real `docling-serve`.
- Docling has converted only two small PDF files in this work.
- The functions of `graspologic-native` are not tried.

## Accepted security finding

The advisory GHSA-rr9w-vmjp-9cg9 (CVE-2026-137940, Pillow) is ignored in the dependency audit until a fixed version exists. On 2026-12-29 no fixed version existed: the advisory names 13.0.0 as the last affected version, which is also the newest on PyPI. `uv audit` reports it again once a fix exists.
