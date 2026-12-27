---
title: Upgrading to runic 0.8.0
description: Breaking changes in runic 0.8.0 for ArcadeDB and FalkorDB users, and how to migrate stored GeoLocation data.
---

# Upgrading to the version after 0.8.0

This part is about changes that are not released yet. They only affect `runic.rag`,
except the last one.

| If you use | Check |
| --- | --- |
| One `source` for several texts | [Changed text](#a-changed-text-replaces-the-old-one) |
| An existing graph | [New indexes](#new-indexes-and-the-content-layer) and [names with digits](#names-with-digits-stay-apart) |
| Tests or costs that depend on the prompt | [More text in the prompt](#passages-are-searched-directly) and [the cache](#the-cache-is-filled-again) |
| Two model classes with the same labels | [The class of a loaded node](#the-class-of-a-loaded-node) |

## A changed text replaces the old one

Until now, a second `ingest_text()` with the same `source` and another text added its
chunks to the old ones. Now runic removes the old chunks of this `source` first, and all
entities and relations that only they support. The same happens if you ingest the same
text again with another model or prompt, and if the text is empty now. If you ingest a
document in parts, give every part its own `source`:

```python
for number, text in pages:
    rag.ingest_text(text, source=f"manual.pdf, page {number}")
```

## Passages are searched directly

Every mode now searches the chunks by meaning and by words. The model reads the best
`top_k` chunks and the neighbours of the best three. Before, it read only chunks of the
found entities. So answers can change, and a question needs more input tokens. Set
`RUNIC_RAG_CONTEXT_HITS=0` to leave the neighbours out. See
[Retrieval & answers](./rag/retrieval.md#passages-in-every-mode).

## New indexes and the content layer

Call `bootstrap_schema()` once, or create a migration for the new indexes. Documents that
are already in the graph have no `ContentDocument`, so a search cannot show their
neighbours. Ingest them again to add it.

## The cache is filled again

The cache key now holds the model and the prompt. So the first ingestion after the
upgrade asks the model again, also for texts that were cached.

## Names with digits stay apart

Names with digits are not joined by similarity any more, e.g. `KX50A` and `KX50AB`.
Only signs and spaces may differ, as in `pump 21` and `pump-21`. Entities that were joined earlier stay joined until you ingest their documents
into a new graph.

## The class of a loaded node

If two classes have the same labels, `runic.ogm` now uses the class from the module of
the queried model. Before, it used the class that was defined last.

---

# Upgrading to 0.8.0

This page lists what can stop working when you move from 0.7.0 to 0.8.0.

| If you use | Check |
| --- | --- |
| ArcadeDB | [Server version](#arcadedb-26-10-1-or-later) and, if you store `GeoLocation`, [existing data](#migrate-stored-locations) |
| FalkorDB | [Query aliases](#falkordb-three-more-reserved-aliases) and the [client version](#falkordb-client-1-8-2-or-later) |
| `count()` with paging or ordering | [Changed result](#count-ignores-ordering-and-paging) |

## ArcadeDB: GeoLocation is stored as a point

Up to 0.7.0, runic stored a `GeoLocation` on ArcadeDB as a map. From 0.8.0 it
stores a native `point()`, as it does on Neo4j and Memgraph. Your models and
query code stay the same, and a loaded field is still a `GeoLocation`.

| | 0.7.0 | 0.8.0 |
| --- | --- | --- |
| Stored value | `{latitude: 48.1, longitude: 11.5}` | `point({latitude: 48.1, longitude: 11.5})` |
| Cypher on write | `$location` | `point($location)` |
| `ArcadeDBDialect.supports_geo_update` | `False` | `True` |
| ArcadeDB server | 26.9.x or older | 26.10.1 or later |

Raw Cypher that reads `n.location.latitude` works with both forms.

### ArcadeDB 26.10.1 or later

ArcadeDB 26.10.1 and later reject map-valued properties, so runic 0.7.0 cannot
write a `GeoLocation` there. Older servers cannot run `SET n.location =
point(...)`, so on 26.9.x runic 0.8.0 can create a node with a location but
cannot update it. Upgrade the server and runic together.

### Migrate stored locations

Locations written by 0.7.0 stay maps after the server upgrade. runic 0.8.0 still
reads them, but the graph then holds two forms of the same property until each
one is rewritten. Convert them once, in this order:

1. Back up the database.
2. Upgrade the ArcadeDB server to 26.10.1 or later.
3. Upgrade runic to 0.8.0.
4. Run a migration that rewrites every `GeoLocation` property.

Create a revision with `runic revision -m "geolocation to point"` and fill it
in. Add one statement per label and property, and one per relationship type that
has a location. Here `Store.location` and `DELIVERS_TO.drop_off` stand for your
own names:

```python
def upgrade(op: Any) -> None:
    op.run_cypher(
        "MATCH (n:Store) WHERE n.location IS NOT NULL "
        "SET n.location = point({latitude: n.location.latitude, "
        "longitude: n.location.longitude})"
    )
    op.run_cypher(
        "MATCH ()-[r:DELIVERS_TO]->() WHERE r.drop_off IS NOT NULL "
        "SET r.drop_off = point({latitude: r.drop_off.latitude, "
        "longitude: r.drop_off.longitude})"
    )
```

Both statements are safe to run again: a value that is already a point is
rewritten unchanged. Each statement updates all matching records at once, so
try it on a copy first if you have many.

## FalkorDB: three more reserved aliases

runic now refuses `case`, `distinct` and `not` as query aliases on FalkorDB, in
any letter case. Newer FalkorDB engines cannot parse them. runic refuses them on
older servers too, so that a query keeps working when you upgrade the server.

```python
c = alias(Case, "case")   # 0.8.0: ValueError at build time
c = alias(Case, "c")      # works on every version
```

The same applies to traversal names (`to=`, `edge=`) and `unwind(..., as_=)`.
Property names are not affected.

## FalkorDB client 1.8.2 or later

The `falkordb` and `all` extras now require `falkordb>=1.8.2` (before:
`>=1.6.0`). Update your lockfile if you pin an older client.

runic also creates fulltext indexes with `CREATE FULLTEXT INDEX` instead of the
`db.idx.fulltext.createNodeIndex` procedure, which newer engines no longer
accept with property names. Your migration scripts do not change. Update tests
that compare the generated Cypher.

## `count()` ignores ordering and paging

`count()` now returns the number of all matches and ignores `order_by()`,
`skip()` and `limit()`. In 0.7.0 these stayed in the statement, so `skip()`
could turn the result into `0`. If you counted a page on purpose, count the
loaded rows instead:

```python
page = session.scalars(select(User).order_by(User.name).skip(20).limit(10))
len(page)
```
