"""Unit tests for RelateDBDialect, create_relatedb_driver and its Cypher."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from runic.ogm import alias, fulltext_search, param, score, select
from runic.ogm.core.metadata import metadata as _real_meta
from runic.ogm.core.types import Vector, VectorConverter
from runic.ogm.driver.bolt import BoltDriver
from runic.ogm.driver.factory import create_driver
from runic.ogm.driver.neo4j import Neo4jDialect
from runic.ogm.driver.relatedb import (
    _RELATEDB_DIALECT,
    RelateDBDialect,
    create_relatedb_driver,
)
from runic.ogm.mapper.mapper import Mapper
from runic.ogm.query.expressions import collect, count
from runic.ogm.query.specialised import VectorQueryBuilder
from tests.runic.ogm.catalog_models import Message

_real_meta.finalize()

_M = alias(Message, "m")


def _build(stmt: Any, dialect: Any) -> tuple[str, dict[str, Any]]:
    session = MagicMock()
    mapper = Mapper(_real_meta, dialect)
    session._mapper = mapper
    session.mapper = mapper
    with stmt._bound_to(session) as bound:
        return bound.build()


def _vector_stmt() -> VectorQueryBuilder[Any]:
    return VectorQueryBuilder(
        None,
        _M,
        field=Message.embedding,  # ty: ignore[invalid-argument-type]
        vector=param("v"),
        k=param("k"),
    )


# ---------------------------------------------------------------------------
# Dialect
# ---------------------------------------------------------------------------


class TestRelateDBDialect:
    def test_inherits_the_neo4j_dialect(self) -> None:
        assert isinstance(_RELATEDB_DIALECT, Neo4jDialect)

    def test_fulltext_uses_the_search_clause(self) -> None:
        assert _RELATEDB_DIALECT.fulltext_call("Post", "n", "q") == (
            "MATCH (n:`Post`)\n"
            "SEARCH n IN (FULLTEXT INDEX `Post` FOR $q LIMIT 2147483647) "
            "SCORE AS score"
        )

    def test_vector_uses_the_search_clause(self) -> None:
        call = _RELATEDB_DIALECT.vector_knn_call(
            "d", "Doc", "emb", "$__knn_k", "$__knn_vec"
        )

        assert call == (
            "MATCH (d:`Doc`)\n"
            "SEARCH d IN (VECTOR INDEX `Doc_emb` FOR $__knn_vec LIMIT $__knn_k) "
            "SCORE AS score"
        )

    def test_vector_knn_start_matches_vector_knn_call(self) -> None:
        start = _RELATEDB_DIALECT.vector_knn_start("d", "Doc:Other", "Doc", "emb")

        assert start == _RELATEDB_DIALECT.vector_knn_call(
            "d", "Doc", "emb", "$__knn_k", "$__knn_vec"
        )

    @pytest.mark.parametrize("bad", ["Doc`) DETACH DELETE n //", "a b", ""])
    def test_interpolated_identifiers_are_validated(self, bad: str) -> None:
        with pytest.raises(ValueError, match=r"identifier|label|property"):
            _RELATEDB_DIALECT.fulltext_call(bad, "n", "q")
        with pytest.raises(ValueError, match=r"identifier|label|property"):
            _RELATEDB_DIALECT.vector_knn_call("n", "Doc", bad, "$k", "$v")

    def test_score_stays_a_distance(self) -> None:
        assert _RELATEDB_DIALECT.vector_score_expr() == "(1.0 - score)"


# ---------------------------------------------------------------------------
# Compiled search statements
# ---------------------------------------------------------------------------


class TestRelateDBFulltextStatement:
    def test_orders_by_relevance_before_filtering(self) -> None:
        stmt = fulltext_search(_M, query=param("text")).where(
            Message.embedding_model == param("model")  # ty: ignore[invalid-argument-type]
        )

        cypher, _ = _build(stmt, _RELATEDB_DIALECT)

        assert cypher == (
            "MATCH (m:`Message`)\n"
            "SEARCH m IN (FULLTEXT INDEX `Message` FOR $text LIMIT 2147483647) "
            "SCORE AS score\n"
            "WITH m, score AS __score\n"
            "ORDER BY __score DESC\n"
            "WHERE m.`embedding_model` = $model\n"
            "RETURN m"
        )

    def test_a_caller_order_replaces_the_default(self) -> None:
        stmt = fulltext_search(_M, query=param("text")).order_by(score())

        cypher, _ = _build(stmt, _RELATEDB_DIALECT)

        assert "ORDER BY __score DESC" not in cypher
        assert cypher.endswith("ORDER BY __score ASC")

    def test_count_has_no_trailing_order(self) -> None:
        stmt = fulltext_search(_M, query=param("text")).project(count().as_("c"))

        cypher, _ = _build(stmt, _RELATEDB_DIALECT)

        assert cypher.endswith("RETURN count(*) AS `c`")

    def test_neo4j_statement_is_unchanged(self) -> None:
        cypher, _ = _build(fulltext_search(_M, query=param("text")), Neo4jDialect())

        assert cypher == (
            "CALL db.index.fulltext.queryNodes('Message', $text) "
            "YIELD node AS m, score\n"
            "WITH m, score AS __score\n"
            "RETURN m"
        )


class TestRelateDBVectorStatement:
    def test_orders_closest_first(self) -> None:
        cypher, _ = _build(_vector_stmt(), _RELATEDB_DIALECT)

        assert cypher == (
            "MATCH (m:`Message`)\n"
            "SEARCH m IN (VECTOR INDEX `Message_embedding` FOR $v LIMIT $k) "
            "SCORE AS score\n"
            "WITH m, (1.0 - score) AS __score\n"
            "RETURN m\n"
            "ORDER BY __score ASC"
        )

    @pytest.mark.parametrize(
        "projection",
        [count().as_("c"), collect(_M.id).as_("ids")],
    )
    def test_an_aggregate_orders_inside_the_with(self, projection: Any) -> None:
        stmt = _vector_stmt().project(projection)

        cypher, _ = _build(stmt, _RELATEDB_DIALECT)

        assert "WITH m, (1.0 - score) AS __score\nORDER BY __score ASC\n" in cypher
        assert cypher.count("ORDER BY") == 1

    def test_distinct_orders_inside_the_with(self) -> None:
        stmt = _vector_stmt().project(_M.id.as_("id")).distinct()

        cypher, _ = _build(stmt, _RELATEDB_DIALECT)

        assert cypher.endswith("RETURN DISTINCT m.`id` AS `id`")

    def test_a_property_named_count_is_not_an_aggregate(self) -> None:
        stmt = _vector_stmt().project(_M.id.as_("count"))

        cypher, _ = _build(stmt, _RELATEDB_DIALECT)

        assert cypher.endswith("ORDER BY __score ASC")

    def test_select_is_unaffected(self) -> None:
        cypher, _ = _build(select(_M), _RELATEDB_DIALECT)

        assert cypher == "MATCH (m:Message)\nRETURN m"


# ---------------------------------------------------------------------------
# Typed vectors read back as strings
# ---------------------------------------------------------------------------


class TestVectorStrings:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("vector([0.25, 1.0, 3.0], 3, FLOAT32)", [0.25, 1.0, 3.0]),
            ("vector([-1.5e-07, 0.0], 2, FLOAT)", [-1.5e-07, 0.0]),
            ("vector([1, 2], 2, INTEGER8)", [1, 2]),
        ],
    )
    def test_parses_relatedb_typed_vectors(
        self, raw: str, expected: list[float]
    ) -> None:
        result = VectorConverter().from_graph(raw)

        assert isinstance(result, Vector)
        assert result == expected

    @pytest.mark.parametrize(
        "raw",
        [
            "abc",
            "[1.0, 2.0]",
            "vector([1.0, 2.0], 3, FLOAT32)",
            "vector([x], 1, FLOAT32)",
        ],
    )
    def test_any_other_string_raises(self, raw: str) -> None:
        with pytest.raises(ValueError, match="vector"):
            VectorConverter().from_graph(raw)


# ---------------------------------------------------------------------------
# Driver factory
# ---------------------------------------------------------------------------


class TestCreateRelateDBDriver:
    def test_defaults(self) -> None:
        with patch("neo4j.GraphDatabase.driver", return_value=MagicMock()) as bolt:
            driver = create_relatedb_driver()

        assert isinstance(driver, BoltDriver)
        assert isinstance(driver.dialect, RelateDBDialect)
        assert driver.encrypted is False
        bolt.assert_called_once_with(
            "bolt://localhost:7687",
            auth=("relate", ""),
            liveness_check_timeout=240.0,
        )

    def test_session_targets_the_neo4j_namespace(self) -> None:
        neo4j_driver = MagicMock()
        with patch("neo4j.GraphDatabase.driver", return_value=neo4j_driver):
            driver = create_relatedb_driver()
        driver.execute("RETURN 1", {})

        neo4j_driver.session.assert_called_once_with(database="neo4j")

    def test_remote_plaintext_warns(self, caplog: pytest.LogCaptureFixture) -> None:
        with patch("neo4j.GraphDatabase.driver", return_value=MagicMock()):
            create_relatedb_driver(host="db.example.com", password="token")

        assert "not encrypted" in caplog.text
        assert "token" not in caplog.text

    def test_registered_in_the_factory(self) -> None:
        with patch("neo4j.GraphDatabase.driver", return_value=MagicMock()):
            driver = create_driver("relatedb", port=7689)

        assert isinstance(driver.dialect, RelateDBDialect)

    def test_neo4j_driver_gets_no_extra_options(self) -> None:
        with patch("neo4j.GraphDatabase.driver", return_value=MagicMock()) as bolt:
            create_driver(
                "neo4j",
                host="localhost",
                port=7687,
                database="neo4j",
                username="neo4j",
                password="",
                encrypted=False,
            )

        bolt.assert_called_once_with("bolt://localhost:7687", auth=("neo4j", ""))
