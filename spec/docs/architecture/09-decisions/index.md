---
title: Decisions
sources:
  - spec/runic-graph-rag-concept.md
  - spec/runic_concept.md
---

# Decisions

One record per decision. Records 0001 to 0032 are English summaries of the decisions in `spec/runic-graph-rag-concept.md` and keep its numbers, because code comments refer to them. Records 0033 to 0035 record decisions from the migration and mapper specifications.

Status follows the code. A decision whose phase is not merged stays Proposed, and the older decision it would replace still applies.

| Number | Decision | Status |
| --- | --- | --- |
| [0001](0001-thin-sdk-on-runic.md) | Graph-RAG is a thin layer on runic | Accepted |
| [0002](0002-hexagonal-ports.md) | Ports and adapters with Protocol interfaces | Accepted |
| [0003](0003-separate-ingestion-and-retrieval.md) | Separate the write path from the read path | Accepted |
| [0004](0004-synchronous-session.md) | Use the synchronous session only | Accepted |
| [0005](0005-backend-specifics-in-graph-store.md) | Keep backend specifics in the graph store | Accepted |
| [0006](0006-hard-entity-types-soft-relations.md) | Fixed entity types, free relation types | Accepted, replaced with an ontology file |
| [0007](0007-generic-relates-to-edge.md) | One `RELATES_TO` edge with a `rel_type` property | Accepted, replaced with an ontology file |
| [0008](0008-schema-from-model-fields.md) | Declare indexes on the model fields | Accepted |
| [0009](0009-provenance-through-mentions.md) | Link every extracted fact to its chunk | Accepted |
| [0010](0010-pydantic-ai-for-model-calls.md) | Use Pydantic AI for model calls | Accepted |
| [0011](0011-core-first-community-and-temporal-optional.md) | Build the core first, community and temporal features later | Accepted, partly implemented |
| [0012](0012-normalised-similarity.md) | Vector similarity is normalised to the range 0 to 1 | Accepted |
| [0013](0013-graspologic-for-communities.md) | Use `graspologic` for community detection | Accepted, not implemented |
| [0014](0014-two-stage-entity-resolution.md) | Resolve entities in two stages | Accepted |
| [0015](0015-thread-pool-and-rate-limiter.md) | Concurrency with threads and a rate limiter | Accepted |
| [0016](0016-budget-guard-and-cache.md) | Limit model cost with a budget and a cache | Accepted, partly implemented |
| [0017](0017-hybrid-retrieval-with-rrf.md) | Hybrid retrieval fused with reciprocal rank fusion | Accepted |
| [0018](0018-avoid-n-plus-one.md) | No N+1 queries in retrieval | Accepted |
| [0019](0019-ontology-file-with-typed-edges.md) | An ontology file gives every relation its own edge type | Accepted |
| [0020](0020-content-layer.md) | A content layer of documents, sections, pages and chunks | Accepted |
| [0021](0021-search-chunks-in-every-mode.md) | Search chunks directly in every mode | Accepted |
| [0022](0022-question-plan-and-lists-from-graph.md) | Plan the question and build lists from the graph | Accepted |
| [0023](0023-tables-without-a-model.md) | Import tables without a model | Accepted |
| [0024](0024-corrections-file.md) | Keep human corrections in their own file | Accepted |
| [0025](0025-generator.md) | Generate classes, migration and pipeline from the ontology file | Accepted |
| [0026](0026-docling-behind-document-reader.md) | Docling reads documents behind a `DocumentReader` port | Proposed, on branch |
| [0027](0027-elements-as-nodes.md) | Paragraphs, tables and figures become nodes | Proposed, on branch |
| [0028](0028-extraction-reports-failed-chunks.md) | Extraction always runs and reports failed chunks | Proposed, not implemented |
| [0029](0029-title-and-headings-in-embedding.md) | Embed the title and the chapter path with each chunk | Proposed, not implemented |
| [0030](0030-document-relations-and-versions.md) | Relations between documents and versions | Proposed, not implemented |
| [0031](0031-ontology-only-suggests-document-relations.md) | An ontology only suggests document relations | Proposed, not implemented |
| [0032](0032-communities-as-own-step.md) | Build communities as a separate step with `graspologic-native` | Proposed, not implemented |
| [0033](0033-version-state-in-the-graph.md) | Keep the migration version in the graph | Accepted |
| [0034](0034-stamp-after-success.md) | Stamp after success, snapshot where possible | Accepted |
| [0035](0035-backend-differences-behind-protocols.md) | Put backend differences behind driver, dialect and adapter protocols | Accepted |
