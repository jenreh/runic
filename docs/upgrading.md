---
title: Upgrading to runic 0.8.0
description: Breaking changes in runic 0.8.0 for ArcadeDB and FalkorDB users, and how to migrate stored GeoLocation data.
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
