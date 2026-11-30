"""Counting and aggregating statements keep out-of-scope names out of ORDER BY."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from runic.ogm import alias, fulltext_search, param, score, select
from runic.ogm.core.metadata import metadata as _real_meta
from runic.ogm.driver.arcadedb import ArcadeDBDialect
from runic.ogm.driver.falkordb import FalkorDBDialect
from runic.ogm.driver.memgraph import MemgraphDialect
from runic.ogm.driver.neo4j import Neo4jDialect
from runic.ogm.driver.neptune_analytics import NeptuneAnalyticsDialect
from runic.ogm.driver.relatedb import RelateDBDialect
from runic.ogm.mapper.mapper import Mapper
from runic.ogm.query.expressions import collect, count
from runic.ogm.query.specialised import AsyncQueryBuilder, VectorQueryBuilder
from runic.ogm.session.async_session import AsyncSession
from tests.runic.ogm.catalog_models import Message

_real_meta.finalize()

_M = alias(Message, "m")

_DIALECTS = [
    ArcadeDBDialect,
    FalkorDBDialect,
    MemgraphDialect,
    Neo4jDialect,
    NeptuneAnalyticsDialect,
    RelateDBDialect,
]


def _session(dialect: Any) -> Any:
    session = MagicMock()
    mapper = Mapper(_real_meta, dialect)
    session._mapper = mapper
    session.mapper = mapper
    session.execute.return_value = MagicMock(rows=[[3]])
    return session


def _build(stmt: Any, dialect: Any) -> str:
    with stmt._bound_to(_session(dialect)) as bound:
        return bound.build()[0]


def _vector_stmt() -> VectorQueryBuilder[Any]:
    return VectorQueryBuilder(
        None,
        _M,
        field=Message.embedding,  # ty: ignore[invalid-argument-type]
        vector=param("v"),
        k=param("k"),
    )


def _counted(stmt: Any, dialect: Any, params: dict[str, Any]) -> str:
    session = _session(dialect)
    with stmt._bound_to(session) as bound:
        assert bound.count(params) == 3
    return session.execute.call_args.args[0]


# ---------------------------------------------------------------------------
# Vector search: __score leaves scope when rows are folded
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("dialect_cls", _DIALECTS)
class TestVectorSearchFoldingRows:
    @pytest.mark.parametrize(
        "projection",
        [count().as_("c"), collect(_M.id).as_("ids")],
        ids=["count", "collect"],
    )
    def test_an_aggregate_orders_inside_the_with(
        self, dialect_cls: type, projection: Any
    ) -> None:
        cypher = _build(_vector_stmt().project(projection), dialect_cls())

        assert " AS __score\nORDER BY __score ASC\nRETURN " in cypher
        assert cypher.count("ORDER BY") == 1

    def test_distinct_orders_inside_the_with(self, dialect_cls: type) -> None:
        stmt = _vector_stmt().project(_M.id.as_("id")).distinct()

        cypher = _build(stmt, dialect_cls())

        assert " AS __score\nORDER BY __score ASC\nRETURN DISTINCT " in cypher
        assert cypher.count("ORDER BY") == 1

    @pytest.mark.parametrize("distinct", [True, False])
    def test_a_returned_score_stays_orderable(
        self, dialect_cls: type, distinct: bool
    ) -> None:
        projection: list[Any] = [score().as_("d")]
        projection.append(_M.id.as_("id") if distinct else count().as_("c"))
        stmt = _vector_stmt().project(*projection)
        if distinct:
            stmt.distinct()

        cypher = _build(stmt, dialect_cls())

        assert cypher.endswith("\nORDER BY __score ASC")
        assert cypher.count("ORDER BY") == 1

    def test_a_score_inside_an_aggregate_is_not_returned(
        self, dialect_cls: type
    ) -> None:
        stmt = _vector_stmt().project(collect(score()).as_("scores"))

        cypher = _build(stmt, dialect_cls())

        assert " AS __score\nORDER BY __score ASC\nRETURN " in cypher
        assert cypher.count("ORDER BY") == 1

    def test_plain_rows_keep_the_trailing_order(self, dialect_cls: type) -> None:
        cypher = _build(_vector_stmt(), dialect_cls())

        assert cypher.endswith("RETURN m\nORDER BY __score ASC")


# ---------------------------------------------------------------------------
# count() ignores ordering and paging
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("dialect_cls", _DIALECTS)
class TestCountDropsOrderingAndPaging:
    @pytest.mark.parametrize(
        "make",
        [
            lambda: select(_M).order_by(_M.id),
            _vector_stmt,
            lambda: _vector_stmt().order_by(_M.id),
        ],
        ids=["select", "vector", "vector-ordered"],
    )
    def test_no_ordering_or_paging_follows_the_count(
        self, dialect_cls: type, make: Any
    ) -> None:
        stmt = make().skip(param("skip")).limit(param("limit"))

        cypher = _counted(stmt, dialect_cls(), {"v": [0.1], "k": 3})

        tail = cypher[cypher.index("RETURN ") :]
        assert tail == "RETURN count(*) AS `_count`"

    def test_the_statement_is_unchanged_afterwards(self, dialect_cls: type) -> None:
        stmt = _vector_stmt().order_by(_M.id).skip(1).limit(2)
        before = _build(stmt, dialect_cls())

        _counted(stmt, dialect_cls(), {"v": [0.1], "k": 3})

        assert _build(stmt, dialect_cls()) == before


def test_fulltext_count_ignores_a_score_order() -> None:
    stmt = fulltext_search(_M, query=param("text")).order_by(score())

    cypher = _counted(stmt, Neo4jDialect(), {"text": "x"})

    assert cypher.endswith("RETURN count(*) AS `_count`")


@pytest.mark.parametrize("through_builder", [True, False])
async def test_async_count_ignores_ordering_and_paging(
    through_builder: bool,
) -> None:
    driver = MagicMock()
    driver.dialect = Neo4jDialect()
    driver.execute = AsyncMock(return_value=MagicMock(rows=[[3]]))
    session = AsyncSession(driver)

    if through_builder:
        builder: AsyncQueryBuilder[Any] = AsyncQueryBuilder(session, _M)
        builder.order_by(_M.id).skip(1)
        assert await builder.count() == 3
    else:
        assert await session.count(select(_M).order_by(_M.id).skip(1)) == 3

    cypher = driver.execute.await_args_list[-1].args[0]
    assert cypher.endswith("RETURN count(*) AS `_count`")
