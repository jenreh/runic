# Specifications

The concepts, plans and prompts behind runic, listed in the order they were created. Some are outdated, so the code wins. The pages for architects and developers that were derived from them are in [docs/](docs/index.md).

| No. | Created | Document | Kind | Area | State |
| --- | --- | --- | --- | --- | --- |
| 01 | 2026-05-29 | [Migration framework](01-migrate-concept.md) | Concept | migrate | Implemented |
| 02 | 2026-05-29 | [Phase 0: migration runner](02-migrate-phase0-runner-prompt.md) | Prompt | migrate | Historical |
| 03 | 2026-05-29 | [Phase 1: revision graph and history](03-migrate-phase1-revision-graph-prompt.md) | Prompt | migrate | Historical |
| 04 | 2026-05-30 | [Phase 3: testing and rollback](04-migrate-phase3-testing-rollback-prompt.md) | Prompt | migrate | Historical |
| 05 | 2026-05-30 | [Phase 4: autogenerate, merge and CI gate](05-migrate-phase4-autogenerate-merge-prompt.md) | Prompt | migrate | Historical |
| 06 | 2026-06-05 | [Object-graph mapper](06-ogm-implementation-plan.md) | Implementation plan | ogm | Partly outdated |
| 07 | 2026-06-07 | [Index and schema managers for all backends](07-multi-backend-schema-implementation-plan.md) | Implementation plan | backends | Implemented |
| 08 | 2026-06-07 | [Test suite refactor](08-test-suite-refactor-implementation-plan.md) | Implementation plan | tests | Implemented |
| 09 | 2026-06-07 | [Schema inspection for all backends](09-schema-inspection-implementation-plan.md) | Implementation plan | backends | Implemented for FalkorDB, Neo4j, Memgraph and RelateDB |
| 10 | 2026-06-22 | [Graph-RAG](10-rag-concept.md) (German) | Concept | rag | Core phases implemented, community and temporal parts not |
| 11 | 2026-06-22 | [Graph-RAG user documentation](11-rag-docs-plan.md) | Docs plan | rag | Partly outdated |
| 12 | 2026-06-22 | [Docling integration](12-rag-docling-concept.md) (German) | Concept | rag | Superseded by [14](14-rag-document-structure-concept.md) |
| 13 | 2026-11-30 | [RelateDB backend](13-relatedb-backend-prompt.md) | Prompt | backends | Implemented |
| 14 | 2026-12-29 | [Automatic document structure](14-rag-document-structure-concept.md) | Concept | rag | Approved, being implemented as tracked in 15 |
| 15 | 2026-12-29 | [Automatic document structure](15-rag-document-structure-implementation-plan.md) | Implementation plan | rag | Phases 1 to 7 committed, 8 done but not committed, 9 to 12 open |
| 16 | 2026-12-30 | [Installable components](16-packaging-components-concept.md) | Concept | packaging | Implemented |

There is no prompt for phase 2 of the migration framework.

## Add a document

Name it `NN-topic-kind.md`, for example `14-rag-document-structure-concept.md`. This doesn't apply to `spec/docs/`.

- `NN` is the next free number, so the files list in the order they were created. Don't renumber existing files.
- `topic` is lowercase words with hyphens. Leave out `runic`.
- `kind` says what the document is: `concept` (what to build and why), `implementation-plan` (steps, files to change, tests, state of the work), `docs-plan` (what documentation to write) or `prompt` (instructions for a coding agent).

Add a row to the table above and to the one in [docs/index.md](docs/index.md). Keep the state, such as implemented or superseded, there and not in the file name.
