# Refined prompt: RelateDB backend for runic

## Task

Add `relatedb` as a first-class runic backend for [RelateDB](https://relatedb.ai/docs/llms.txt) (verified against its docs for **1.4.0**, Apache-2.0). Connect over **Bolt only**, to `relate serve --bolt`, with the `neo4j` 6.x Python driver. Cover the OGM sync driver, a new async driver, vector and full-text search through RelateDB's **`SEARCH` clause**, the migration adapter, schema introspection (baseline/autogenerate), RelateDB-specific schema features, native search in `runic.rag`, a test server image, tests and docs.

The backend key `relatedb` and the class prefix `RelateDB` are used throughout.

## Context: how RelateDB differs from Neo4j

Re-read the pages behind these points before coding (`<page>.md` under `https://relatedb.ai/docs/`; start at `llms.txt`). Key pages: `reference/cypher/differences-from-neo4j`, `reference/cypher/search`, `reference/cypher/schema-clauses`, `reference/server/bolt`, `reference/limitations`, `guides/serve/bolt`.

| Area | RelateDB behavior | Consequence for runic |
| --- | --- | --- |
| Protocol | Bolt 4.4 and 5.4. Server agent `Relate/x`. Python driver 6.x connects without `--bolt-identity` (5.23–5.28 refuse) | Reuse `BoltDriver`. No identity flag needed |
| Security | No TLS. One basic credential (default user `relate`, generated token) or `--auth none` | `encrypted=False` by default; keep the cleartext warning |
| Databases | Fixed namespaces `neo4j` and `system`. No `CREATE DATABASE` | `database="neo4j"`; no per-graph isolation |
| Processes | One writer per store, graph held in memory, no cluster | Document |
| Transactions | Optimistic. The later commit fails with retryable `Neo.TransientError.Transaction.Outdated`; no automatic retry. On a `--read-only` server, writes fail only at commit | Let the error propagate; document |
| Limits | Idle Bolt connection closed after 300 s; result ≤ 256 MiB; commit ≤ 64 MiB; no statement timeout; path bound ≤ 500 hops | Set driver `liveness_check_timeout` below 300 s |
| Ids | `elementId()` supported (`4:rl-id:n0`); `id()` deprecated | Inherit Neo4j behavior |
| Cypher | Cypher 25, no APOC or GDS. Relationship alternation, undirected `MERGE`, `CALL` subqueries, `point()`, `timestamp()` supported | `unsupported_features` empty |
| Search | `db.index.*.queryNodes` run but are deprecated. `SEARCH` requires `LIMIT`; score only via `SCORE AS`. Cosine score is 0..1 | New statement shape, same `1.0 - score` distance |
| Full-text syntax | BM25. `AND/OR/NOT`, `field:term`, wildcards, fuzzy, boosts. Phrases and `+ - !` are not read | Sanitize free text in RAG; document |
| Vectors | Index dimensions 1–4096; wrong-length values are skipped silently. Typed `vector()` values come back over Bolt as **strings** | Store plain float lists, never `vector()` |
| Other values | UUID returns as string; bytes cannot be stored | Document |
| Schema | `SHOW CONSTRAINTS` reports `NODE_PROPERTY_UNIQUENESS` (not `UNIQUENESS`). Unique and key constraints own an index. Two lookup indexes always exist. A uniqueness constraint cannot be added over an existing range index | The Neo4j adapter's `get_existing_specs` is wrong here |
| Relationship index DDL | Documented only as `FOR ()-[r:T]-()` | Neo4j adapter emits `->`; override |

## Context: runic code to reuse

- Dialect: [runic/ogm/driver/neo4j.py](runic/ogm/driver/neo4j.py). Subclass `Neo4jDialect`.
- Bolt driver: [runic/ogm/driver/bolt.py](runic/ogm/driver/bolt.py). Factory: [runic/ogm/driver/factory.py](runic/ogm/driver/factory.py).
- Search builders: [runic/ogm/query/specialised.py](runic/ogm/query/specialised.py) call `fulltext_call` and `vector_knn_call`, then emit `WITH alias, ... AS __score`.
- Adapter: [runic/migrate/adapters/neo4j.py](runic/migrate/adapters/neo4j.py), [_base.py](runic/migrate/adapters/_base.py), `create_adapter` in [**init**.py](runic/migrate/adapters/__init__.py).
- Introspection and autogen: [introspect.py](runic/migrate/introspect.py), [manifest.py](runic/migrate/manifest.py), [autogen.py](runic/migrate/autogen.py), [operations.py](runic/migrate/operations.py). Today FalkorDB-shaped.
- RAG: `_DIALECTS` and `_build_adapter` in [runic/rag/store.py](runic/rag/store.py), `_build_driver` in [facade.py](runic/rag/facade.py), [config.py](runic/rag/config.py).
- Tests: [tests/_backends.py](tests/_backends.py), [tests/conftest.py](tests/conftest.py), [docker-compose.test.yml](docker-compose.test.yml), `tests/runic/ogm/integration/test_catalog_parity_live.py`.
- Memgraph is the best checklist of touch points: grep for it.

## Requirements

Follow [CLAUDE.md](CLAUDE.md): tests first, minimal diff, Python 3.14, full type annotations, no f-strings in logger calls, files ≤ 1000 lines. Never commit.

### A. Test server first

1. `docker/relatedb/Dockerfile`: pinned release 1.4.0 binary (`relate-linux-amd64` / `-arm64` from `github.com/relatedb/relate/releases`), SHA-256 pinned per architecture and taken from the signed `SHA256SUMS` (signing key on the install docs page), non-root user, `DO_NOT_TRACK=1`, `serve --database :memory: --host 0.0.0.0 --bolt 7687 --auth none`.
2. Compose service `relatedb`, published as `127.0.0.1:7689:7687`, with a healthcheck.
3. Before writing adapter code, run the **live checklist** (below) against it and record the answers.

### B. OGM

4. `runic/ogm/driver/relatedb.py`: `RelateDBDialect(Neo4jDialect)` and `create_relatedb_driver(host="localhost", port=7687, username="relate", password="", database="neo4j", encrypted=False)`. Register `"relatedb"` in `create_driver`.
2. Vector search emits:
   `MATCH (n:<Label>)` + `SEARCH n IN (VECTOR INDEX <Label>_<field> FOR $__knn_vec LIMIT $__knn_k) SCORE AS score`.
   Full-text emits the same shape with `FULLTEXT INDEX <Label>`. Validate interpolated identifiers.
3. Keep runic's semantics: the builder's `WITH` stays directly after `SEARCH`, so `where()` filters **after** the search window. A `WHERE` placed right after `SEARCH` would pre-filter in RelateDB.
4. `fulltext_search` has no `k`: use a large constant `LIMIT` (candidate 2147483647) so "all matches" is preserved.
5. Preserve relevance order: when the caller gives no `order_by`, add `ORDER BY __score DESC` for this dialect through a dialect capability flag. `count()` and aggregations must keep working. Other backends' Cypher stays byte-identical.
6. Handle vector properties that arrive as strings (typed vectors written by other tools): parse them or raise a clear error. Never return a list of characters.

### C. Async driver
 1. Async Bolt driver on `neo4j.AsyncGraphDatabase` implementing `AsyncGraphDriver`, plus `create_async_relatedb_driver`. Results are fully consumed. `AsyncSession` has no transaction handling, so each statement auto-commits; document this and do not add transactions.
 2. From code reading (not run): `AsyncSession` inherits `fulltext_search`/`vector_search`, which return **sync** builders, while [docs/ogm/async.md](docs/ogm/async.md) says they are async. Write a failing test; if confirmed, return async variants.

### D. Migration adapter
 1. `runic/migrate/adapters/relatedb.py`: `RelateDBAdapter`, reusing the Neo4j adapter where behavior matches; register in `create_adapter`. Use the Neo4j index naming (`{Label}`, `{Label}_{prop}`, `{Label}_{prop}_unique`).
 2. `fork()` **must raise**. Returning an adapter for the same store would make `runic test` migrate and then `delete_graph()` the real data.
 3. Vector index: similarity limited to cosine and euclidean, dimension ≤ 4096, dimension 0 warns and skips as Neo4j does; pass `m` and `ef_construction` as `vector.hnsw.*`. Full-text `language`/`stopwords`: warn that they are ignored.
 4. `get_existing_specs`: accept RelateDB's constraint type names, skip indexes with `owningConstraint`, lookup indexes, and use only the first property of a vector index (the rest are filter properties).

### E. RelateDB schema features
 1. Constraint kinds `UNIQUE`, `MANDATORY` (`IS NOT NULL`), `KEY`, `TYPE` (`IS :: <type>`, new `property_type` argument), for `NODE` and `RELATIONSHIP`, composite where RelateDB allows. Deterministic names, distinct between node and relationship. Validate `property_type` against an allow-list grammar.
 2. Relationship range, vector and full-text indexes (`rel=True`).
 3. Vector filter properties: `filter_props` on `create_vector_index` emits `WITH [...]`.
 4. Other backends behave as today. Passing a new option to a backend without support raises `NotImplementedError` naming it; never ignore it silently.

### F. Introspection and autogenerate
 1. Implement `read_live_schema` and `introspect_schema` from `SHOW INDEXES YIELD *` and `SHOW CONSTRAINTS YIELD *`, in a separate module. Exclude owned and lookup indexes and `_RunicMigrateVersion`. Warn about index kinds runic cannot represent (TEXT, POINT) and about graph-type constraints.
 2. Extend manifest, autogen diff keys, renderers, `full_upgrade_ops`/`full_downgrade_ops` and `render_manifest_code` for `KeyConstraint`, `TypeConstraint`, relationship flags and `filter_props`. `_constraint_key` currently treats every non-unique constraint as MANDATORY.
 3. Round trip: baseline, apply to an empty store, then `runic check` reports no diff. FalkorDB output stays unchanged.

### G. runic.rag
 1. Settings `relatedb_uri/username/password/database`, backend literal, driver and adapter construction.
 2. Native `_Dialect` using `SEARCH`, with `WITH node, score` before any `type_filter` `WHERE` so the existing over-fetch logic holds. Score is already a similarity (clamp). Raw list vector writes.
 3. Make `_is_index_missing` recognize `IndexDoesNotExist` even if the message starts with `syntax error` (it treats "syntax" as a hard error today), without weakening other backends.
 4. Neutralize full-text operators in raw user queries so ordinary punctuation cannot raise.

### H. Packaging, tests, docs
 1. Extra `relatedb = ["neo4j>=6.2.0,<7.0.0"]` via `uv`; no new runtime dependency.
 2. Unit tests with fake drivers for every new behavior. Add `_make_relatedb` (`RUNIC_RELATEDB_URI`, default `bolt://localhost:7689`, skip if unreachable; teardown deletes data **and** all constraints and non-lookup indexes), both migrate fixtures, catalog parity search DDL, RAG integration test.
 3. Docs in the same change: README, `docs/index.md`, `installation.md`, `ogm/{drivers,api,async,query-builder}.md`, `migration/{index,api,schema,autogenerate,operations-reference,limitations}.md`, `rag/{configuration,api}.md`, both `skill/` directories. State the limits from the table above and that `SEARCH` needs a RelateDB version that supports it.

## Live checklist (unverified assumptions)

1. A vector index returns plain `LIST<FLOAT>` properties written as parameters.
2. `SEARCH ... LIMIT $param` works over Bolt for both index kinds; the large full-text limit is accepted.
3. Full-text `SEARCH` result order without `ORDER BY`.
4. Exact Bolt error for a missing index and for invalid full-text syntax.
5. String format of a typed vector read over Bolt.
6. Every DDL form runs in auto-commit; whether `FOR ()-[r:T]->()` is rejected.
7. Row shapes of both `SHOW` commands (`propertyType`, `options`, name of each constraint type).
8. `point()` write and read-back to `GeoLocation`.
9. Reserved variable names (run the reserved-variable tests).
10. Version and checksum tracking queries, and `DETACH DELETE` on a large graph.

If an assumption is false, report it and adjust before continuing. Do not work around it silently.

## Deliverables

- New: driver/dialect module, async Bolt driver, migrate adapter, introspection module, Dockerfile, tests.
- Changed: factory, adapter registry, search builders and sessions, manifest/autogen/operations, RAG modules, `pyproject.toml`, compose file, docs and skills.
- A short compatibility report: checklist answers and any feature left unsupported.

## Success criteria

```bash
task format && task lint && task typecheck
```

```bash
task test
```

```bash
docker compose -f docker-compose.test.yml up -d --wait relatedb
```

```bash
RUNIC_TEST_BACKENDS=falkordb,relatedb uv run pytest --cov
```

- All green; coverage ≥ 85 % (`fail_under`); no file over 1000 lines.
- Catalog parity passes on RelateDB, or each exception carries a recorded reason.
- Live: ordered vector and full-text search, baseline round trip, `runic test` refused cleanly with data intact, RAG ingest and query using native indexes (assert no brute-force fallback).
- If `neo4j` is also available, its tests still pass.

## Out of scope

- Embedded `relate-db` driver; `relate` CLI, MCP, HTTP Query API.
- Pre-filtering inside `SEARCH` from the query builder; hybrid `COMBINE` (preview).
- Graph types, ontology, TEXT and POINT index operations.
- Automatic conflict retry; transactions in `AsyncSession`.
- Switching Neo4j to `SEARCH`; changing the CI workflow; version bump or release.
