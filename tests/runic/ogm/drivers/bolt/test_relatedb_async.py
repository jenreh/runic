"""Unit tests for the async Bolt driver and AsyncSession search builders."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from runic.ogm.core.metadata import metadata as _real_meta
from runic.ogm.driver.bolt import AsyncBoltDriver
from runic.ogm.driver.relatedb import RelateDBDialect, create_async_relatedb_driver
from runic.ogm.query.specialised import FulltextQueryBuilder, VectorQueryBuilder
from runic.ogm.session.async_session import AsyncSession
from tests.runic.ogm.catalog_models import Message

_real_meta.finalize()


class _Result:
    """Stand-in for ``neo4j.AsyncResult``: sync ``keys()``, async iteration."""

    def __init__(self, columns: list[str], rows: list[list[Any]]) -> None:
        self._columns = columns
        self._rows = rows
        self.consumed = False

    def keys(self) -> list[str]:
        return self._columns

    async def __aiter__(self) -> AsyncIterator[Any]:
        for row in self._rows:
            record = MagicMock()
            record.values.return_value = row
            yield record
        self.consumed = True


def _neo4j_driver(result: _Result) -> MagicMock:
    session = MagicMock()
    session.run = AsyncMock(return_value=result)
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    driver = MagicMock()
    driver.session.return_value = session
    driver.close = AsyncMock()
    return driver


def _async_driver(result: _Result) -> tuple[AsyncBoltDriver, MagicMock]:
    neo4j_driver = _neo4j_driver(result)
    with patch("neo4j.AsyncGraphDatabase.driver", return_value=neo4j_driver):
        driver = create_async_relatedb_driver()
    return driver, neo4j_driver


class TestCreateAsyncRelateDBDriver:
    def test_defaults(self) -> None:
        with patch("neo4j.AsyncGraphDatabase.driver") as bolt:
            driver = create_async_relatedb_driver()

        assert isinstance(driver, AsyncBoltDriver)
        assert isinstance(driver.dialect, RelateDBDialect)
        bolt.assert_called_once_with(
            "bolt://localhost:7687",
            auth=("relate", ""),
            liveness_check_timeout=240.0,
        )

    def test_encrypted_switches_the_scheme(self) -> None:
        with patch("neo4j.AsyncGraphDatabase.driver") as bolt:
            create_async_relatedb_driver(host="db.example.com", encrypted=True)

        assert bolt.call_args.args == ("bolt+s://db.example.com:7687",)


class TestAsyncBoltDriver:
    async def test_execute_consumes_the_result(self) -> None:
        result = _Result(["a", "b"], [[1, 2], [3, 4]])
        driver, neo4j_driver = _async_driver(result)

        out = await driver.execute("RETURN $x", {"x": 1})

        assert out.columns == ["a", "b"]
        assert out.rows == [[1, 2], [3, 4]]
        assert result.consumed
        neo4j_driver.session.assert_called_once_with(database="neo4j")
        session = neo4j_driver.session.return_value
        session.run.assert_awaited_once_with("RETURN $x", {"x": 1})
        session.__aexit__.assert_awaited_once()

    async def test_close_closes_the_neo4j_driver(self) -> None:
        driver, neo4j_driver = _async_driver(_Result([], []))

        await driver.close()

        neo4j_driver.close.assert_awaited_once()


class TestAsyncSessionSearch:
    @pytest.mark.parametrize(
        ("method", "kwargs", "base"),
        [
            ("fulltext_search", {"query": "graph"}, FulltextQueryBuilder),
            (
                "vector_search",
                {"field": Message.embedding, "vector": [0.1], "k": 3},
                VectorQueryBuilder,
            ),
        ],
    )
    async def test_terminals_are_awaitable(
        self, method: str, kwargs: dict[str, Any], base: type
    ) -> None:
        driver, neo4j_driver = _async_driver(_Result(["c"], [[7]]))
        session = AsyncSession(driver)
        builder = getattr(session, method)(Message, **kwargs)

        assert isinstance(builder, base)
        assert await builder.count() == 7
        statement = neo4j_driver.session.return_value.run.await_args.args[0]
        assert "SEARCH n IN (" in statement
