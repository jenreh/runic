# Supported Drivers

Runic's OGM is database-agnostic. Every backend is hidden behind the
`GraphDriver` /
`AsyncGraphDriver` Protocol so the rest of the
stack (Session, Repository, QueryBuilder) never talks to the database
directly.

Use `create_driver()` as the recommended
entry-point, or instantiate a driver class directly for advanced cases.

```python
from runic.ogm import create_driver

# FalkorDB
driver = create_driver("falkordb", host="localhost", port=6379, graph="myapp")
# ArcadeDB (via Bolt)
driver = create_driver(
    "arcadedb", host="localhost", port=7687,
    database="mydb", username="root", password="secret",
)
# Neo4j
driver = create_driver(
    "neo4j", host="localhost", port=7687,
    database="neo4j", username="neo4j", password="secret",
)
# Memgraph
driver = create_driver(
    "memgraph", host="localhost", port=7687,
    database="memgraph", username="", password="",
)
# Apache AGE (PostgreSQL graph extension)
driver = create_driver(
    "age", host="localhost", port=5432,
    database="postgres", graph="my_graph",
    username="postgres", password="secret",
)
# Amazon Neptune Database (Bolt, SigV4 IAM auth)
driver = create_driver(
    "neptune",
    endpoint="my-cluster.cluster-xxxx.eu-central-1.neptune.amazonaws.com",
    use_iam_auth=True, region="eu-central-1",
)
# Amazon Neptune Analytics (HTTPS via boto3)
driver = create_driver(
    "neptune_analytics", graph_id="g-abc123xyz", region="eu-central-1",
)
# RelateDB (via Bolt; every argument has a default)
driver = create_driver(
    "relatedb", host="localhost", port=7687,
    username="relate", password="token",
)
```

---

## Feature matrix

| Feature | FalkorDB | ArcadeDB | Neo4j | Memgraph | Apache AGE | Neptune Database | Neptune Analytics | RelateDB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Protocol / client | Redis (falkordb) | Bolt (neo4j) | Bolt (neo4j) | Bolt (neo4j) | SQL (psycopg3) | Bolt (neo4j) + SigV4 (botocore) | HTTPS (boto3 `neptune-graph`) | Bolt (neo4j) |
| Sync driver | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Async driver | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✓ |
| Vector KNN queries | ✓ — `CALL db.idx.vector.queryNodes` | ✓ — `CALL vector.neighbors` | ✓ — `CALL db.index.vector.queryNodes` | ✓ — `CALL vector_search.search` | ✗ — use pgvector | ✗ — Analytics-only feature | ✓ — `CALL neptune.algo.vectors.topK.byEmbedding` | ✓ — `SEARCH … VECTOR INDEX` |
| Relationship alternation `[:A\|B]` | ✓ | ✓ | ✓ | ✓ | ✗ — no alternation in AGE's openCypher | ✓ | ✓ | ✓ |
| Undirected `MERGE` (`merge_edge(directed=False)`) | ✗ — `NotImplementedError`; directed edges only | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `CALL … YIELD` (arbitrary procedures) | ✓ | ✗ | ✓ | ✓ | ✗ | ✗ | ✓ — built-in `neptune.algo.*` only | ✓ |
| Fulltext search | ✓ — `db.idx.fulltext.queryNodes` | ✗ — not supported by ArcadeDB OGM driver | ✓ — `CALL db.index.fulltext.queryNodes` | ✓ — `CALL text_search.search_all` | ✗ — use PostgreSQL FTS | ✗ — use the OpenSearch integration | ✗ | ✓ — `SEARCH … FULLTEXT INDEX` |
| String interning (`intern()`) | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |
| TypeConverter Cypher wrappers | ✓ — `vecf32()`, `point()` | ✓ — `point()` | ✓ — `point()` | ✓ — `point()` | ✗ | ✗ | ✗ | ✓ — `point()` |
| TLS / encrypted connections | ✗ — Redis, no TLS | ✗ — `bolt://` only | ✓ — `bolt+s://` | ✓ — `bolt+s://` | ✓ — via PostgreSQL SSL | ✓ — `bolt+s://` (required) | ✓ — HTTPS always | ✗ — only behind a TLS proxy |
| Multiple graphs per connection | ✓ — `select_graph()` | ✗ | ✗ | ✗ | ✓ — one graph per driver | ✗ — one graph per cluster | ✗ — driver bound to one graph id | ✗ — one `neo4j` namespace |
| ACID transactions | ✗ — each query is atomic | ✓ — `begin` / `commit` / `rollback` | ✓ — `begin` / `commit` / `rollback` | ✓ — `begin` / `commit` / `rollback` | ✓ — psycopg3 implicit `BEGIN` | ✓ — `begin` / `commit` / `rollback` | ✗ — each `ExecuteQuery` is atomic | ✓ — optimistic; a conflicting commit fails |
| Migrate adapter (`create_adapter`) | ✓ — `FalkorDBAdapter` | ✓ — `ArcadeDBAdapter` | ✓ — `Neo4jAdapter` | ✓ — `MemgraphAdapter` | ✓ — `AGEAdapter` | ✓ — `NeptuneAdapter` | ✓ — `NeptuneAdapter` | ✓ — `RelateDBAdapter` |
| IndexManager DDL | ✓ — range / fulltext / vector / unique | ✓ — range / fulltext / unique (vector via HTTP API) | ✓ — range / fulltext / vector / unique (`IF NOT EXISTS`) | ✓ — range / text / vector / unique | ✗ — log.warning only (PostgreSQL-level DDL required) | ✗ — log.warning only (indexes are automatic) | ✗ — log.warning only (vector index fixed at graph creation) | ✓ — range / fulltext / vector / unique |
| Multi-label nodes | ✓ | ✓ | ✓ | ✓ | ✗ — emulated via `_labels` property | ✓ | ✓ | ✓ |
| Engine-assigned ids (`Field(generated=True)`) | `int` — matched with `id()` | `str` RID `#1:0` — matched with `elementId()` | `str` element id `4:<db-uuid>:285` — matched with `elementId()` | `str` element id `285` — matched with `elementId()` | `int` — matched with `id()` | `str` — matched with `id()` | `str` — matched with `id()` | `str` element id `4:rl-id:n0` — matched with `elementId()` |
| `find_all_by_ids()` on a generated id | one `IN` predicate | one `IN` predicate | one `IN` predicate | one `IN` predicate | expanded to an `OR` chain — `id(n) IN <list>` crashes the server | one `IN` predicate | one `IN` predicate | one `IN` predicate |
| GeoLocation in-place update | ✓ — `SET n.geo = point($v)` | ✓ — `SET n.geo = point($v)` (26.10.1 or later) | ✓ — `SET n.geo = point($v)` | ✓ — `SET n.geo = point($v)` | ✗ — agtype point not supported via psycopg | ✗ — stored as `{latitude, longitude}` map | ✓ — stored as `{latitude, longitude}` map | ✓ — `SET n.geo = point($v)` |
| `relate()` on a `direction="BOTH"` relation | ✗ — the `MERGE` is written `OUTGOING` instead | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Required Python package | `falkordb` | `neo4j` | `neo4j` | `neo4j` | `psycopg[binary]` | `neo4j` + `botocore` | `boto3` | `neo4j` |

::: tip Unsupported constructs are refused, not emitted
Where a backend cannot parse a construct, runic raises `NotImplementedError`
naming both the construct and the backend, rather than sending Cypher the
backend answers with a syntax error pointing at a character. The check runs when
a statement is compiled for a session — a `select()` statement does not know its
backend until then.
:::

### Engine-assigned ids are opaque

A `Field(generated=True)` primary key holds whatever the backend calls that
node, and that value is stored and compared verbatim — runic never parses,
casts, or arithmetically adjusts it.

The type therefore varies: FalkorDB and Apache AGE hand back an integer, while
every Bolt backend hands back its element id as a string (`"4:<db-uuid>:285"`
on Neo4j, `"285"` on Memgraph, the RID `"#1:0"` on ArcadeDB). Annotate such a
field `str | int | None` if your models must cover both families, and treat the
value as a token to hand back to `session.get()` / `find_all_by_ids()` rather
than as a number to sort or compute with.

The reason is that a backend may report *two different* identifiers for the
same node. ArcadeDB is the sharp case: Bolt sends the RID, while Cypher `id()`
packs bucket and position into a long using a different shift width — and which
width it uses is a **server setting**. Any client that reconstructs one from the
other is guessing, so the Bolt dialects match on `elementId()`, which compares
the value runic actually holds.

::: warning Upgrading from 0.6.0 or earlier on a Bolt backend

Through 0.6.0, `Field(generated=True)` handed back an **integer** on Neo4j,
Memgraph and ArcadeDB, because runic read the Bolt driver's deprecated
`Node.id`. It now returns the element id verbatim, which is a **string**.

```python
# through 0.6.0, on Neo4j
doc.id == 317

# now
doc.id == "4:9b38fab1-085e-46aa-b72b-825702e59dcf:317"
```

Values created and read back in the same version round-trip fine either way.
What breaks is a generated id you **persisted somewhere outside the graph** — a
SQL column, a cache key, a URL path, an export. Those integers no longer
resolve, and they fail *quietly*:

```python
session.get(Doc, 317)   # 0.6.0 → the node;  now → None
```

So audit anywhere you stored a generated primary key and re-key it from a fresh
query before upgrading. FalkorDB and Apache AGE are unaffected — they return
integers as before.

The change is not optional: `Node.id` is removed in the next major of the Neo4j
driver, and on ArcadeDB the old integer path did not merely differ, it raised
`ValueError` on every write of a generated key.

:::

---

## Transport security

Bolt backends (Neo4j, Memgraph, ArcadeDB, Neptune, RelateDB) take their TLS setting from the URI scheme. `BoltDriver` logs a warning when a connection is cleartext (`bolt://`) to a host other than `localhost`, `127.0.0.1` or `::1`, and always warns for `bolt+ssc://`, which skips certificate verification. Memgraph and ArcadeDB default to `encrypted=False`; pass `encrypted=True` against a TLS-enabled server. runic always connects to ArcadeDB without TLS, so keep it on a private network. `relate serve` has no TLS at all: keep it on a loopback or private network, or put a TLS-terminating proxy in front and pass `encrypted=True`.

## FalkorDB

**Supported**

- Sync (`FalkorDBDriver`) and async (`AsyncFalkorDBDriver`) execution.
- Full fulltext search via `CALL db.idx.fulltext.queryNodes()`.
- Vector KNN via `CALL db.idx.vector.queryNodes('Label', 'field', $k,
  vecf32($vec))` — the index procedure. FalkorDB rejects the `<->` distance
  operator in a `RETURN`, so runic never emits it.
- `Field()` options `interned=True`
  (wraps the value in `intern()` on write) and custom
  `TypeConverter` Cypher functions
  (e.g. `vecf32`, `point`).
- Multiple named graphs on the same server via `graph=` parameter.

**Not supported / limitations**

- No TLS — FalkorDB communicates over Redis, which this driver does not
  encrypt.
- `AsyncFalkorDBDriver` requires an
  *async* FalkorDB graph handle; there is no built-in
  `create_async_falkordb_driver` factory — you must pass the handle
  yourself.

```python
from runic.ogm import create_driver, Session

driver = create_driver("falkordb", host="localhost", port=6379, graph="myapp")
with Session(driver) as session:
    ...

# Async — build the handle manually
from falkordb import FalkorDB
from runic.ogm.driver.falkordb import AsyncFalkorDBDriver

async_handle = FalkorDB(host="localhost", port=6379).select_graph("myapp")
async_driver = AsyncFalkorDBDriver(async_handle)
```

---

## ArcadeDB

ArcadeDB is accessed over the **Bolt protocol** using the `neo4j`
Python driver (`encrypted=False`).

**Supported**

- Sync execution via `BoltDriver`.
- Vector KNN via `CALL vector.neighbors('<type>[<field>]', $vec, $k) YIELD node, distance`.
- Standard `MATCH`/`MERGE`/`DELETE` Cypher queries.

**Not supported / limitations**

- **No async driver.**
- **No fulltext search** via the OGM query builder. The migrate adapter
  issues `CREATE FULLTEXT INDEX ON \`{label}\` (prop)` DDL where
  supported; ArcadeDB may accept or reject it depending on configuration.
- **No TypeConverter Cypher wrappers.** Raw Python values stored as-is.
- **Plaintext Bolt only.** `create_arcadedb_driver` forces `bolt://`.
- **Generated ids are RIDs, not numbers.** A `Field(generated=True)` primary
  key holds the RID Bolt reports (`"#1:0"`), and lookups compare
  `elementId(n)`. ArcadeDB's Cypher `id()` returns a *different* encoding of
  the same vertex whose bit layout is a server setting, so runic never derives
  one from the other. See [Engine-assigned ids are
  opaque](#engine-assigned-ids-are-opaque).
- **No vector index DDL.** `create_vector_index()` logs a warning and
  directs you to the ArcadeDB HTTP management API.
- **GeoLocation needs ArcadeDB 26.10.1 or later.** `GeoLocation` is stored as a
  native `point()`. Older servers cannot run `SET n.geo = point($v)`, so
  updating a location fails there.

::: warning Upgrading from 0.7.0 or earlier with ArcadeDB

Through 0.7.0, a `GeoLocation` was stored as a `{latitude, longitude}` map. Those
values are still read, but should be converted once. See
[Upgrading to 0.8.0](/upgrading-0.8.0#arcadedb-geolocation-is-stored-as-a-point).
:::

```python
from runic.ogm import create_driver, Session

driver = create_driver(
    "arcadedb",
    host="localhost", port=7687,
    database="mydb", username="root", password="playwithdata",
)
with Session(driver) as session:
    ...
```

---

## Neo4j

Neo4j is accessed over the **Bolt protocol** using the `neo4j` Python
driver.

**Supported**

- Sync execution via `BoltDriver`.
- Fulltext search via `CALL db.index.fulltext.queryNodes()`. The
  query uses an index named after the label (e.g. `Person`).
- Vector KNN via `CALL db.index.vector.queryNodes()`. A vector index
  named `{label}_{prop}` (e.g. `Article_embedding`) must exist.
- TLS via `bolt+s://` (set `encrypted=True`, the default).
- **Migrate adapter** (`create_adapter("neo4j", ...)`) — issues full
  DDL for all index/constraint types via `IF NOT EXISTS` for
  idempotency.
- **IndexManager** — pass a `Neo4jAdapter` to
  `IndexManager` to create indexes from your
  entity definitions:

  ```python
  from runic.migrate.adapters import create_adapter
  from runic.migrate import IndexManager

  adapter = create_adapter("neo4j", database="neo4j", password="secret")
  manager = IndexManager(adapter)
  manager.create_indexes(Person)   # issues CREATE INDEX / CONSTRAINT DDL
  ```

**Index naming convention** (Neo4j 5.x)

```text
fulltext:  CREATE FULLTEXT INDEX {label}  IF NOT EXISTS FOR (n:{label}) ON EACH [n.prop1, n.prop2]
range:     CREATE INDEX {label}_{prop}    IF NOT EXISTS FOR (n:{label}) ON (n.{prop})
vector:    CREATE VECTOR INDEX {label}_{prop}  IF NOT EXISTS FOR (n:{label}) ON (n.{prop})
unique:    CREATE CONSTRAINT {label}_{prop}_unique  IF NOT EXISTS FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE
```

**Not supported / limitations**

- **No async driver.**
- **No TypeConverter Cypher wrappers.**
- **Generated ids are element-id strings.** A `Field(generated=True)` primary
  key holds `"4:<db-uuid>:285"` and lookups compare `elementId(n)`. Neo4j
  deprecated `id()` in 5.x and removes it in 6, and the driver's `Node.id`
  along with it.
- Vector index dimension is not stored in `Field()` metadata; pass
  `dimension` when calling `create_vector_index()` directly, or
  pre-create vector indexes via Cypher DDL.

```python
from runic.ogm import create_driver, Session

driver = create_driver(
    "neo4j",
    host="localhost", port=7687,
    database="neo4j", username="neo4j", password="secret",
    encrypted=True,
)
with Session(driver) as session:
    ...
```

---

## Memgraph

Memgraph is accessed over the **Bolt protocol** using the `neo4j`
Python driver, with Memgraph-specific `text_search` and
`vector_search` MAGE module procedures.

**Supported**

- Sync execution via `BoltDriver`.
- Fulltext search via `CALL text_search.search_all()`. Uses a
  whole-label text index named after the label (`CREATE TEXT INDEX
  {label} ON :{label}`).
- Vector KNN via `CALL vector_search.search()`. A vector index named
  `{label}_{prop}` must exist.
- TLS available (set `encrypted=True`).
- **Migrate adapter** (`create_adapter("memgraph", ...)`) — issues
  DDL for range, text, vector, and unique constraint creation.
- **IndexManager** — pass a `MemgraphAdapter` to
  `IndexManager`:

  ```python
  from runic.migrate.adapters import create_adapter
  from runic.migrate import IndexManager

  adapter = create_adapter("memgraph", database="memgraph")
  manager = IndexManager(adapter)
  manager.create_indexes(Post)    # issues CREATE INDEX / CONSTRAINT DDL
  ```

**Index naming convention** (Memgraph)

```text
text index: CREATE TEXT INDEX {label} ON :{label}         (whole-label; one per label)
range:      CREATE INDEX ON :{label}({prop})               (idempotent)
vector:     CREATE VECTOR INDEX {label}_{prop} ON :{label}({prop}) WITH CONFIG {...}
unique:     CREATE CONSTRAINT ON (n:{label}) ASSERT n.{prop} IS UNIQUE
```

::: info
Memgraph text indexes cover the **entire label** — a single text index
per label is created regardless of how many `index_type="FULLTEXT"`
fields are declared. Full-text queries search all string properties on
the node. Requires the MAGE `text_search` module.
:::

**Not supported / limitations**

- **No async driver.**
- **No TypeConverter Cypher wrappers.**
- **Generated ids are element-id strings.** A `Field(generated=True)` primary
  key holds Memgraph's element id — the integer id rendered as a string, e.g.
  `"285"` — and lookups compare `elementId(n)`. Compare and sort on a property
  of your own if you need ordering.
- Vector index dimension is not stored in `Field()` metadata; pass
  `dimension` when calling `create_vector_index()` directly, or
  pre-create vector indexes via Cypher DDL.

```python
from runic.ogm import create_driver, Session

driver = create_driver(
    "memgraph",
    host="localhost", port=7687,
    database="memgraph", username="", password="",
)
with Session(driver) as session:
    ...
```

---

## Apache AGE

[Apache AGE](https://age.apache.org/) is a **PostgreSQL extension** that
adds openCypher graph query support to an existing PostgreSQL database.
Cypher queries are executed via the `cypher()` SQL function wrapped in a
`SELECT` statement:

```text
SELECT * FROM cypher('graph_name', $$ CYPHER $$ [, params::agtype])
    AS (col0 agtype, ...);
```

The runic driver uses **psycopg3** (`psycopg[binary]`) for the
PostgreSQL connection and handles the `cypher()` wrapping automatically.
Parameters are serialised as an agtype JSON map and passed as the third
argument to `cypher()`, making them available inside the Cypher query as
`$param_name` — identical to how runic's QueryBuilder emits `$p0`,
`$p1`, etc.

**Supported**

- Sync execution via `AGEDriver`.
- Automatic agtype decoding — vertices and edges are returned as
  `AGENode` /
  `AGEEdge` wrappers.
- Standard `MATCH`/`MERGE`/`DELETE` Cypher queries.
- Automatic graph creation on first connect (if the graph does not exist).
- TLS — supported via PostgreSQL SSL (pass SSL keyword arguments directly
  to `psycopg.connect` by instantiating
  `AGEDriver` manually).
- Properties named after Cypher keywords (`count`, `end`, `order`, `where`, …).
  AGE's parser reads an unquoted key as the keyword it spells — `WHERE r.count
  > 0` raises `syntax error at or near ">"` — so runic backtick-quotes every
  property key and result alias it emits. See
  [Why property names are backtick-quoted](/ogm/query-builder#why-property-names-are-backtick-quoted).

**Not supported / limitations**

- **No async driver.** Async support requires an async psycopg3 connection
  which is not yet wired up.
- **No multi-label nodes.** AGE stores each vertex under exactly one
  PostgreSQL table (one label). The OGM emulates multi-label hierarchies by
  injecting a `_labels` array property on `CREATE` and filtering with
  `WHERE "SubLabel" IN n._labels` on queries. Tests requiring true
  multi-label behaviour (`@pytest.mark.requires_multi_label`) are
  automatically skipped for this backend
  (`AGEDriver.supports_multi_label = False`).
- **No GeoLocation in-place update.** AGE's agtype does not expose a
  `point()` constructor via the psycopg3 interface.
  `GeoLocation` values are stored as a plain
  agtype map (`{"latitude": …, "longitude": …}`) and read back the same
  way. Re-saving the full node is required to update geo coordinates.
- **No fulltext search** in Cypher. Use PostgreSQL `tsvector`/`tsquery`
  full-text search directly on the underlying tables.
- **No vector KNN** in Cypher. Use [pgvector](https://github.com/pgvector/pgvector) on the underlying tables.
- **No TypeConverter Cypher wrappers** (no `vecf32()`, `intern()`).
- **No `id(n) IN <list>`.** Comparing a node id against a list segfaults the
  PostgreSQL backend (signal 11 — verified on AGE 1.8 / PG 18); a literal list
  fails with `not a common type`. Client-side this appears only as
  `server closed the connection unexpectedly`, and it takes every other session
  on that server down with it. `AGEDialect.generated_ids_where` therefore
  expands a batch lookup on a `Field(generated=True)` id into an `OR` chain of
  single comparisons, so `Repository.find_all_by_ids()` works normally — but
  the statement grows with the batch, so prefer batches in the hundreds rather
  than tens of thousands. `IN` over an ordinary *property* is unaffected.
- **No index DDL** in runic's migration adapter. AGE does not expose
  Cypher-level index creation; create PostgreSQL indexes on the underlying
  `ag_label` tables directly.
- **Reserved words as query aliases.** 52 names — `count`, `end`, `order`,
  `where`, `match`, … — cannot be a Cypher variable on AGE, and unlike a
  property key they cannot be rescued by quoting. The builder rejects them at
  `build()` with a message naming the backend; see
  [Aliases are checked, not quoted](/ogm/query-builder#aliases-are-checked-not-quoted).
  Every backend refuses `true` and `false`; FalkorDB also refuses `case`,
  `distinct` and `not`, and RelateDB `all`, `distinct` and `not`.

::: warning Reading AGE errors
A Cypher syntax error aborts the enclosing PostgreSQL transaction, so every
later statement in the same `Session` fails with `current transaction is
aborted`. The first error in the run is the real one.
:::

```python
from runic.ogm import create_driver, Session

driver = create_driver(
    "age",
    host="localhost",
    port=5432,
    database="postgres",
    graph="my_graph",
    username="postgres",
    password="secret",
)
with Session(driver) as session:
    ...
```

**Prerequisites** — the `age` extension must be installed in PostgreSQL:

```sql
-- run once as superuser
CREATE EXTENSION IF NOT EXISTS age;
```

The runic driver runs `LOAD 'age'` and sets
`search_path = ag_catalog, "$user", public` automatically on every new
connection.

---

## Amazon Neptune Database

[Amazon Neptune Database](https://aws.amazon.com/neptune/) is AWS's managed
graph database. It speaks openCypher over the **Bolt protocol** (cluster
endpoint, default port 8182), so runic reuses `BoltDriver` with a
Neptune-specific dialect.

::: warning Not yet live-verified
Neptune is **VPC-only** and has no local emulator, so this backend is
implemented against AWS's documented behaviour but has not yet been validated
against a live cluster. The endpoint must be reachable from where your code
runs (in-VPC deployment, VPN, or bastion).
:::

**Supported**

- Sync execution via `BoltDriver`, including explicit
  `begin` / `commit` / `rollback` transactions.
- **IAM (SigV4) authentication** — the default. `create_neptune_driver`
  installs a refreshing auth manager that re-signs the token before AWS's
  ~5-minute signature expiry and re-signs again after auth errors (requires
  `botocore` and resolvable AWS credentials). For clusters with IAM database
  authentication disabled, pass `use_iam_auth=False` — Neptune then ignores
  the Bolt auth parameters entirely.
- TLS is always on (`bolt+s://`) — Neptune requires it.
- **String node IDs** — Neptune's `id()` returns strings (UUIDs when
  auto-assigned); the dialect never casts to integer.
- **Migrate adapter** (`create_adapter("neptune", ...)`) — version and
  checksum tracking via plain Cypher.

**Not supported / limitations**

- **No async driver.**
- **No `CALL … YIELD`** for arbitrary procedures.
- **No fulltext search** in Cypher — Neptune integrates with Amazon
  OpenSearch Service instead.
- **No vector search** — vector similarity is a Neptune Analytics feature.
- **No index or constraint DDL.** Neptune manages indexes automatically; the
  migrate adapter logs a warning and continues.
- **No TypeConverter Cypher wrappers.** `GeoLocation` is stored as a
  `{"latitude": …, "longitude": …}` map.
- `shortestPath()` / `allShortestPaths()`, user-defined functions, the `^`
  operator, and non-static `SKIP`/`LIMIT` are rejected by Neptune's
  openCypher implementation.

```python
from runic.ogm import create_driver, Session

driver = create_driver(
    "neptune",
    endpoint="my-cluster.cluster-xxxx.eu-central-1.neptune.amazonaws.com",
    port=8182,
    use_iam_auth=True,
    region="eu-central-1",
)
with Session(driver) as session:
    ...
```

::: info IAM auth connection lifetime
SigV4 signatures expire after about five minutes. runic re-signs on every new
Bolt connection, but a long-pooled connection past the 10-day server limit or
an aborted handshake will surface as an auth error — the auth manager then
invalidates its token and the driver retries with a fresh signature.
:::

---

## Amazon Neptune Analytics

[Amazon Neptune Analytics](https://aws.amazon.com/neptune/) is a separate
product from Neptune Database: an in-memory graph engine with **no Bolt
endpoint**. runic talks to it over HTTPS through the `neptune-graph` AWS API
(`boto3`), which handles SigV4 authentication itself.

::: warning Not yet live-verified
Implemented against AWS's documented behaviour but not yet validated against
a live graph — Neptune Analytics has no local emulator.
:::

**Supported**

- Sync execution via `NeptuneAnalyticsDriver` — each query is one
  `ExecuteQuery` request, individually atomic.
- **Native vector KNN** via
  `CALL neptune.algo.vectors.topK.byEmbedding(...)`, with the node label
  applied as a `vertexFilter`. The yielded `score` is a squared Euclidean
  distance — lower is closer, matching runic's ascending `__score` ordering.
- `CALL … YIELD` for the built-in `neptune.algo.*` procedures.
- **String node IDs**, multi-label nodes, undirected `MERGE`.
- **Migrate adapter** (`create_adapter("neptune_analytics", ...)`) — version
  and checksum tracking via plain Cypher.

**Not supported / limitations**

- **No async driver.**
- **No explicit transactions** — like FalkorDB, every query is atomic on its
  own; `Session.commit()` batches nothing at the database level.
- **No fulltext search** in Cypher.
- **One vector index per graph**, its dimension fixed at graph creation.
  runic's per-field vector model maps onto it loosely: the field name is
  ignored and only the label filter narrows results.
- **`Vector` fields are auto-synced into the vector index.** Embeddings live
  in a dedicated index, not in node properties, so whenever a Session write
  stores a `Vector` field the mapper appends
  `CALL neptune.algo.vectors.upsert(n, $embedding)` to the same statement —
  the property and the index stay in sync with no extra round trip:

  ```python
  from runic.ogm import Session, Vector, create_driver

  driver = create_driver(
      "neptune_analytics", graph_id="g-abc123xyz", region="eu-central-1"
  )
  with Session(driver) as session:
      article = Article(title="Graphs!", embedding=Vector([0.1, 0.2, 0.3]))
      session.add(article)
      session.commit()   # node written AND indexed for vector search
  ```

  Two caveats: the graph must have been created with a
  `vectorSearchConfiguration` whose dimension matches (pass
  `sync_vectors=False` to the driver for graphs without one — writes with
  `Vector` fields would otherwise fail), and writes that bypass the Session's
  entity mapper (raw `session.execute`, the query-builder write pipeline)
  still need a manual `driver.upsert_vector(node_id, embedding)`.
- **No index or constraint DDL** — the vector index is configured when the
  graph is created (`vectorSearchConfiguration`), and everything else is
  automatic.

---

## RelateDB

[RelateDB](https://relatedb.ai/docs/) is an embedded Cypher graph database that
`relate serve --bolt PORT` serves over the **Bolt protocol**. runic connects with
the `neo4j` Python driver (6.x) and was verified against RelateDB **1.4.0**.
Install it with `uv add "runic-py[relatedb]"`.

```python
from runic.ogm import create_driver, Session

driver = create_driver(
    "relatedb",
    host="localhost", port=7687,
    username="relate", password="token",   # ignored with `--auth none`
)
with Session(driver) as session:
    ...
```

The async driver pairs with `AsyncSession`:

```python
from runic.ogm import AsyncSession
from runic.ogm.driver.relatedb import create_async_relatedb_driver

driver = create_async_relatedb_driver(port=7687, password="token")
async with AsyncSession(driver) as session:
    posts = await session.fulltext_search(Post, query="graph").all()
await driver.close()
```

`AsyncSession` has no transaction handling, so every statement of an async
session commits on its own.

**Supported**

- Sync execution via `BoltDriver` with explicit transactions, and async execution
  via `AsyncBoltDriver`.
- Fulltext and vector search through RelateDB's `SEARCH` clause. The deprecated
  `db.index.*.queryNodes` procedures are not used.
- **Migrate adapter** (`create_adapter("relatedb", ...)`), schema introspection
  for `runic baseline` / `check`, and the RelateDB constraint and relationship
  index options — see [Schema Operations](../migration/operations-reference.md).
- Native vector and fulltext search in `runic.rag`.

**Search behaviour**

- A `where()` after a search filters the rows the index returned, as on every
  other backend: it does not widen the search, so raise `k` to compensate.
- Hits are ranked by score unless you call `order_by()`.
- Fulltext query text uses RelateDB's syntax: `AND` / `OR` / `NOT`,
  `field:term`, wildcards, fuzzy terms and boosts. Phrases, parentheses,
  brackets, a leading `+ - !`, a trailing `:` or an empty string raise
  `Neo.ClientError.Statement.SyntaxError`. Tokenise caller input first.
- Vector indexes take 1 to 4096 dimensions. A vector of another length, or an
  all-zero vector on a cosine index, is skipped without an error.

**Index naming convention** (RelateDB)

```text
fulltext:    {label}                      vector:  {label}_{prop}
range:       {label}_{prop}               unique:  {label}_{prop}_unique
exists:      {label}_{prop}_exists        key:     {label}_{prop}_key
type:        {label}_{prop}_type          composite props are joined with "__"
relationship indexes and constraints add "_rel" (before any constraint suffix)
```

**Limits**

| Area | Behaviour |
| --- | --- |
| Security | No TLS. One credential (default user `relate`, generated token) or `--auth none` |
| Namespaces | Only `neo4j` and `system`; no `CREATE DATABASE`, so `runic test` is refused |
| Processes | One writer per store, the graph is held in memory, no cluster |
| Transactions | Optimistic: the later of two conflicting commits fails with the retryable `Neo.TransientError.Transaction.Outdated`. runic does not retry. On a `--read-only` server, writes fail at commit |
| Statement timeout | `relate serve` cancels long statements after 30 s by default (`Neo.ClientError.Transaction.TransactionTimedOut`); change it with `--query-timeout-secs` |
| Connections | The server closes a Bolt connection idle for 300 s; runic's driver tests connections idle for 240 s before reusing them |
| Sizes | Results up to 256 MiB, commits up to 64 MiB. Delete large graphs in batches |
| Values | Typed `vector()` values arrive as strings (runic parses them for `Vector` fields), UUIDs arrive as strings, byte arrays cannot be stored |
| Variables | `all`, `distinct` and `not` cannot be used as aliases |

---

## Generic Bolt (custom backends)

`BoltDriver` can connect to **any
Bolt-compatible graph database** by supplying a custom
`GraphDialect`.

```python
from runic.ogm.driver.bolt import BoltDriver
from myapp.dialects import MyDialect

driver = BoltDriver.from_params(
    host="localhost",
    port=7687,
    database="neo4j",
    username="neo4j",
    password="secret",
    dialect=MyDialect(),
    encrypted=True,          # switches to bolt+s://
)
```

**TLS note** — the `encrypted` flag is a convenience wrapper: it
rewrites `bolt://` → `bolt+s://` (or vice-versa). You can bypass it
by passing a URI directly to the `BoltDriver` constructor.
