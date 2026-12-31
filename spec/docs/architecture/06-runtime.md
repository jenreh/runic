---
type: runtime
sources:
  - runic/ogm/session
  - runic/migrate/context.py
  - packages/runic-rag/runic/rag/ingestion/service.py
  - packages/runic-rag/runic/rag/graph/store.py
---

# Runtime view

The three paths that write to a graph. How to call them is in the user documentation: [sessions](https://runic.rehpoehler.de/en/latest/ogm/session.html), [migration](https://runic.rehpoehler.de/en/latest/migration/quickstart.html), [ingestion](https://runic.rehpoehler.de/en/latest/rag/ingestion.html). This page shows where each one can stop halfway.

## Session unit of work
<!-- section: scenario -->

`add()` and `delete()` only stage entities. `commit()` flushes them and then commits the database transaction. `relate()` and `unrelate()` run their statement immediately.

![Session commit: staged entities are flushed, then the driver commits; a failure rolls back](../diagrams/runtime-session.svg)

- Flush order is pending, then changed, then deleted entities, with one query per entity write.
- A transactional driver (Bolt, AGE) starts its transaction with the first query of the session.
- On FalkorDB and Neptune Analytics each query is atomic on its own. `rollback()` only discards what was not yet sent.

## Migration upgrade
<!-- section: scenario -->

`runic upgrade` walks the revision graph from the current version to the target and applies one revision at a time.

![Upgrade: per revision an optional snapshot, the upgrade function, then the version stamp](../diagrams/runtime-upgrade.svg)

- The version is stamped only after a revision succeeded ([0034](09-decisions/0034-stamp-after-success.md)).
- A snapshot is taken only if the revision asks for it and the adapter supports it, which today only FalkorDB does.
- In preview mode there is no snapshot and no stamp.
- What autogenerate and rollback cannot do is listed in [limitations](https://runic.rehpoehler.de/en/latest/migration/limitations.html).

## RAG ingestion write path
<!-- section: scenario -->

All model calls happen before anything is written. The stages are described in [ingestion](https://runic.rehpoehler.de/en/latest/rag/ingestion.html).

![Ingestion: read, chunk, extract and embed first, then one writer session replaces the old version](../diagrams/runtime-ingestion.svg)

- `source` identifies a document. If its text, model or rules have changed, the old version is removed inside the same writer session that writes the new one. A new version with a source of its own keeps the old one, see [versions](https://runic.rehpoehler.de/en/latest/rag/versions.html).
- The relations of a document are a property of its node, and the edges are created from it. So a removed node gets its edges back when its document is ingested again. Titles and facts that name another document are compared again after each change ([0030](09-decisions/0030-document-relations-and-versions.md)).
- The chunks are embedded first. If this fails, nothing is written and nothing was paid for the extraction.
- A chunk that the model cannot read does not stop the others. A new document is written with `extraction_status` `failed` on this chunk. If a complete version is in the graph, nothing is written and that one stays ([0028](09-decisions/0028-extraction-reports-failed-chunks.md)).
- `extract_missing()` reads the chunks that are not `done` from the graph and writes one session for each document. What an application has to do is in [ingestion](https://runic.rehpoehler.de/en/latest/rag/ingestion.html#if-the-model-fails).
- A wrong key or an unknown model stops the ingestion at once, and nothing is written.
- `store.writer()` is one `Session`. On a backend **with** transactions it commits as a whole (see the [feature matrix](https://runic.rehpoehler.de/en/latest/ogm/drivers.html)).
- On a backend **without** transactions (FalkorDB, the default, and Neptune Analytics) every statement is applied at once. A failure during the write leaves a mix of the old and the new version. Running the ingestion again completes the new version, but can leave parts of the old one behind.

Measured on 2026-12-29 with the code of commit `60d8d36`, an embedded FalkorDB, a stand-in extractor and embedder and no ontology file, failing each of the 26 write statements of a replacement once:

- With embeddings that keep different names apart, the second run wrote the new document completely in all 26 cases. In 5 of them, where the failure hit the removal of the old version, an entity that no chunk mentions stayed in the graph. `find_gaps()` reports it as "things that lead to no chunk".
- With coarse embeddings, where entity resolution takes some different names for one, the second run differed from a clean ingestion in 15 of the 26 cases, with missing mentions and relations.
