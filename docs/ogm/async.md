# Async Guide

`runic.ogm` ships an async-native session —
`AsyncSession` — that is a direct
parallel of `Session`. Use it wherever you
need `async`/`await` throughout your application stack.

::: danger

**Only FalkorDB and RelateDB have an async driver.** All other backends
(ArcadeDB, Neo4j, Memgraph, Apache AGE, Amazon Neptune) are sync-only. See the
[drivers](./drivers.md) page for the full feature matrix.

:::

---

## Opening an async session

`AsyncSession` accepts an
`AsyncGraphDriver`. For FalkorDB, build one from an
async FalkorDB graph handle:

```python
import asyncio
from falkordb.asyncio import FalkorDB
from runic.ogm import AsyncSession
from runic.ogm.driver.falkordb import AsyncFalkorDBDriver

async def main() -> None:
    db = FalkorDB(host="localhost", port=6379)
    graph = db.select_graph("myapp")
    driver = AsyncFalkorDBDriver(graph)

    async with AsyncSession(driver) as session:
        ...   # commit on success, rollback on exception

asyncio.run(main())
```

::: warning It must be `falkordb.asyncio`
`AsyncFalkorDBDriver` awaits `graph.query(...)`. A handle from the sync
`falkordb.FalkorDB` client returns a plain `QueryResult`, so every query fails
with `TypeError: 'QueryResult' object can't be awaited`.
:::

::: info

There is no `create_async_falkordb_driver` factory. Build the handle
directly and pass it to `AsyncFalkorDBDriver`.

:::

### RelateDB

`create_async_relatedb_driver()` builds the driver. Each statement commits on its
own, because `AsyncSession` has no transaction handling. Close the driver when
you are done with it:

```python
from runic.ogm import AsyncSession
from runic.ogm.driver.relatedb import create_async_relatedb_driver

async def main() -> None:
    driver = create_async_relatedb_driver(port=7687, password="token")
    async with AsyncSession(driver) as session:
        ...
    await driver.close()
```

---

## Which methods are coroutines

`add()`, `add_all()`, and `delete()` stage mutations in memory and are
**synchronous**. Every method that touches the database is a coroutine:

| Method | Type | Notes |
| --- | --- | --- |
| `add(entity)` | sync | Stages an insert; no I/O |
| `add_all([entities])` | sync | Stages a batch insert; no I/O |
| `delete(entity)` | sync | Stages a deletion; no I/O |
| `await session.commit()` | coroutine | Flush + clear tracking |
| `await session.flush()` | coroutine | Write pending changes; keep tracking |
| `await session.rollback()` | coroutine | Discard un-flushed pending/deleted sets |
| `await session.get(Cls, pk, fetch=[])` | coroutine | Identity-map check → graph query |
| `await session.scalars(stmt)` | coroutine | Execute statement; return `list[T]` |
| `await session.scalar(stmt)` | coroutine | Execute statement; return `T \| None` |
| `await session.count(stmt)` | coroutine | Execute statement; return `int` |
| `await session.all_rows(stmt)` | coroutine | Execute statement; return `list[dict]` |
| `await session.all_with_edges(stmt)` | coroutine | Execute statement; return `list[tuple]` |
| `await session.execute(cypher, params)` | coroutine | Raw Cypher |
| `await session.refresh(entity)` | coroutine | Re-query entity from graph |
| `await session.relate(src, rel, tgt)` | coroutine | Create an edge (MERGE semantics) |
| `await session.unrelate(src, rel, tgt)` | coroutine | Delete an edge |
| `await session.close()` | coroutine | Expunge all + release connection |

---

## No lazy loading

`AsyncSession` cannot perform lazy
loading — the `__get__` descriptor is synchronous and cannot `await` a
query. Accessing a relationship attribute that hasn't been loaded raises
`LazyLoadError`.

**Always** design every read to supply the data you need up front:

```python
async with AsyncSession(driver) as session:
    # BAD — accessing .articles will raise LazyLoadError
    user = await session.get(User, "alice")
    print(user.articles)       # LazyLoadError

    # GOOD — eager-fetch with fetch=
    user = await session.get(User, "alice", fetch=["articles"])
    for article in user.articles:    # already loaded
        print(article.title)

    # GOOD — traversal query for a collection
    from runic.ogm import select
    stmt = (
        select(User).where(User.id == "alice")
        .traverse(User.articles, to="a")
        .return_target("a")
    )
    articles = await session.scalars(stmt)
```

---

## Async CRUD

```python
from runic.ogm import AsyncSession, select
from runic.ogm.driver.falkordb import AsyncFalkorDBDriver

async with AsyncSession(driver) as session:
    # Create
    session.add(User(id="alice", name="Alice", email="alice@example.com"))
    await session.commit()

    # Read — always use fetch= for related data
    user = await session.get(User, "alice", fetch=["articles"])

    # Update
    user.name = "Alice Smith"
    await session.commit()

    # Delete
    session.delete(user)
    await session.commit()
```

---

## Async querying

Composable statements work identically in async — only the execution step is
awaited:

```python
from runic.ogm import select

stmt = (
    select(Article)
    .where(Article.published == True)
    .order_by(Article.published_at, desc=True)
    .limit(20)
)

articles = await session.scalars(stmt)
total    = await session.count(stmt)
```

For projections and aggregations, use `all_rows()` instead of `scalars()`:

```python
from runic.ogm import count

stmt = (
    select(User)
    .project(User.city, count("*").as_("total"))
)
rows = await session.all_rows(stmt)
# RETURN n.city AS city, count(*) AS total
# [{"city": "Berlin", "total": 3}, ...]
```

---

## Async repositories

`AsyncRepository` wraps an
`AsyncSession`:

```python
from runic.ogm import AsyncRepository

async with AsyncSession(driver) as session:
    repo = AsyncRepository(session, User)
    users = await repo.find_all(skip=0, limit=20)
    count = await repo.count()
    exists = await repo.exists("alice")
```

Subclass for domain queries:

```python
class UserRepository(AsyncRepository[User]):
    async def active_in_region(self, region: str) -> list[User]:
        return await (
            self.query()
            .where((User.active == True) & (User.region == region))
            .order_by(User.name)
            .all()
        )
```

---

## Connection management (async)

`AsyncConnectionManager` holds an async FalkorDB client plus a graph name and
hands out drivers for it, so the client is created once and reused across
sessions:

```python
from falkordb.asyncio import FalkorDB

from runic.ogm import AsyncConnectionManager, AsyncSession

db = FalkorDB(host="localhost", port=6379)
manager = AsyncConnectionManager(db, "myapp")

driver = manager.acquire()          # sync; returns an AsyncFalkorDBDriver
try:
    async with AsyncSession(driver) as session:
        ...
finally:
    await manager.release(driver)
```

Create the manager once at application startup; share it across request
handlers rather than creating a new driver per request.

---

## Testing async code

Async tests need an *awaitable* graph handle, so the embedded `redislite`
backend used for [sync tests](./testing.md) does not apply here — its handle is
synchronous. Point `pytest-asyncio` at a real FalkorDB server instead:

```python
# conftest.py
import pytest
import pytest_asyncio
from falkordb.asyncio import FalkorDB
from runic.ogm.driver.falkordb import AsyncFalkorDBDriver

@pytest_asyncio.fixture
async def async_driver():
    db = FalkorDB(host="localhost", port=6379)
    graph = db.select_graph("test_async")
    driver = AsyncFalkorDBDriver(graph)
    yield driver
    await graph.delete()

# test_myfeature.py
import pytest

@pytest.mark.asyncio
async def test_create_user(async_driver):
    from runic.ogm import AsyncSession
    async with AsyncSession(async_driver) as session:
        session.add(User(id="u1", name="Alice", email="a@example.com"))
        await session.commit()
        user = await session.get(User, "u1")
        assert user is not None
```

::: info See also

[testing](./testing.md) — embedded FalkorDB setup for sync tests; gotchas around
unique graph names.

:::

---

## Summary of async gotchas

- **Lazy loading raises** `LazyLoadError` — always
  use `fetch=[]` or a traversal query.
- **Detached entity access** also raises `DetachedEntityError`
  after the session closes. Load related data *before* closing.
- `add()` / `add_all()` / `delete()` are sync — call them without
  `await`.
- All query builder methods called via `session.query()` return async
  builders — `await qb.all()`.
- `session.fulltext_search()` and `session.vector_search()` return async
  builders too (`AsyncFulltextQueryBuilder`, `AsyncVectorQueryBuilder`).

::: info See also

[session](./session.md) — full sync session reference and API summary

:::
