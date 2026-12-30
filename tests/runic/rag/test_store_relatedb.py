"""Unit tests for the native RelateDB path of :mod:`runic.rag`."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from runic.migrate.adapters.relatedb import RelateDBAdapter
from runic.ogm.driver.relatedb import RelateDBDialect
from runic.rag.core.config import RagSettings
from runic.rag.facade import GraphRAG
from runic.rag.graph.store import GraphStore, _is_index_missing
from tests.runic.rag.settings_helpers import grouped


class _Result:
    def __init__(self, rows: list[list[Any]]) -> None:
        self.rows = rows


class _Driver:
    def __init__(
        self, rows: list[list[Any]] | None = None, error: Exception | None = None
    ) -> None:
        self._rows = rows or []
        self._error = error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def execute(self, cypher: str, params: dict[str, Any]) -> _Result:
        self.calls.append((cypher, params))
        if self._error is not None and "SEARCH" in cypher:
            raise self._error
        return _Result(self._rows)


def _settings(**overrides: Any) -> RagSettings:
    return RagSettings(
        **grouped(
            **{"backend": "relatedb", "embedding_dim": 3, "openai_api_key": "sk-test"}
            | overrides
        )
    )


class TestVectorSearch:
    def test_uses_the_search_clause_with_bound_values(self) -> None:
        driver = _Driver([["a", None, 0.4], ["b", None, 1.2]])
        store = GraphStore(driver, _settings())

        hits = store.vector_search(
            label="Entity", prop="embedding", query_vec=[1.0, 0.0, 0.0], k=2
        )

        cypher, params = driver.calls[0]
        assert cypher == (
            "MATCH (node:`Entity`)\n"
            "SEARCH node IN (VECTOR INDEX `Entity_embedding` FOR $q LIMIT $k) "
            "SCORE AS score\n"
            "WITH node, score "
            "RETURN node.canonical_key AS key, node.id AS cid, score AS score "
            "LIMIT 2"
        )
        assert params == {"q": [1.0, 0.0, 0.0], "k": 2}
        # Already a similarity: clamped, highest first.
        assert [(h.key, h.score) for h in hits] == [("b", 1.0), ("a", 0.4)]

    def test_type_filter_follows_the_with_and_overfetches(self) -> None:
        driver = _Driver()
        store = GraphStore(driver, _settings())

        store.vector_search(
            label="Entity",
            prop="embedding",
            query_vec=[1.0],
            k=2,
            type_filter="Person",
        )

        cypher, params = driver.calls[0]
        assert "WITH node, score WHERE node.type = $type_filter" in cypher
        assert params["k"] == 8

    def test_missing_index_degrades_to_brute_force(self) -> None:
        driver = _Driver(
            error=RuntimeError(
                "{neo4j_code: Neo.ClientError.Statement.SemanticError} "
                "{message: IndexDoesNotExist: Entity_embedding}"
            )
        )
        store = GraphStore(driver, _settings())

        assert (
            store.vector_search(label="Entity", prop="embedding", query_vec=[1.0], k=2)
            == []
        )
        assert "SEARCH" not in driver.calls[-1][0]


class TestFulltextSearch:
    def test_ranks_by_score_with_a_bound_limit(self) -> None:
        driver = _Driver([["a", 2.0]])
        store = GraphStore(driver, _settings())

        hits = store.fulltext_search(label="Entity", prop="name", query="acme", k=4)

        cypher, params = driver.calls[0]
        assert cypher == (
            "MATCH (node:`Entity`)\n"
            "SEARCH node IN (FULLTEXT INDEX `Entity` FOR $q LIMIT $k) "
            "SCORE AS score\n"
            "WITH node, score ORDER BY score DESC "
            "RETURN node.`canonical_key` AS key, score AS score LIMIT 4"
        )
        assert params == {"q": "acme", "k": 4}
        assert [h.key for h in hits] == ["a"]

    @pytest.mark.parametrize(
        ("raw", "sent"),
        [
            ('Who founded "Acme Corp"?', "who founded acme corp"),
            ("(graph) [db] {x} +a -b !c", "graph db x a b c"),
            ("title:graph^2 grap~ gr*p a/b \\ && ||", "title graph 2 grap gr p a b"),
            ("Acme AND OR NOT", "acme and or not"),
            ("Müller हिन्दी", "müller हिन्दी"),
        ],
    )
    def test_operators_are_neutralised(self, raw: str, sent: str) -> None:
        driver = _Driver()
        store = GraphStore(driver, _settings())

        store.fulltext_search(label="Entity", prop="name", query=raw, k=4)

        assert driver.calls[0][1]["q"] == sent

    @pytest.mark.parametrize("raw", ["", "   ", '?!()"'])
    def test_a_query_with_no_words_is_not_sent(self, raw: str) -> None:
        driver = _Driver()
        store = GraphStore(driver, _settings())

        assert store.fulltext_search(label="Entity", prop="name", query=raw, k=4) == []
        assert driver.calls == []

    def test_neo4j_gets_plain_words_too(self) -> None:
        driver = _Driver()
        store = GraphStore(driver, _settings(backend="neo4j"))

        store.fulltext_search(label="Entity", prop="name", query="a AND (b)", k=4)

        assert driver.calls[0][1] == {"q": "a and b"}


class TestIndexMissing:
    @pytest.mark.parametrize(
        "message",
        [
            "IndexDoesNotExist: nope",
            "syntax error: IndexDoesNotExist: nope",
            "{neo4j_code: x} {message: syntax error: IndexDoesNotExist: nope}",
        ],
    )
    def test_relatedb_missing_index(self, message: str) -> None:
        assert _is_index_missing(Exception(message)) is True

    def test_a_syntax_error_quoting_the_words_stays_hard(self) -> None:
        message = (
            "{message: syntax error: Invalid fulltext query 'IndexDoesNotExist: x'}"
        )

        assert _is_index_missing(Exception(message)) is False


class TestConstruction:
    @pytest.mark.parametrize(
        ("uri", "expected"),
        [
            (None, "bolt://localhost:7687"),
            ("bolt://relate.internal:7690", "bolt://relate.internal:7690"),
            ("bolt+s://relate.internal:7690", "bolt+s://relate.internal:7690"),
        ],
    )
    def test_facade_builds_the_driver(self, uri: str | None, expected: str) -> None:
        settings = _settings(relatedb_uri=uri, relatedb_password="token")

        with patch("neo4j.GraphDatabase.driver", return_value=MagicMock()) as bolt:
            driver = GraphRAG._build_driver(settings)

        assert isinstance(driver.dialect, RelateDBDialect)
        assert bolt.call_args.args == (expected,)
        assert bolt.call_args.kwargs["auth"] == ("relate", "token")

    def test_store_builds_the_adapter(self) -> None:
        store = GraphStore(_Driver(), _settings())

        with patch("neo4j.GraphDatabase.driver", return_value=MagicMock()):
            adapter = store._build_adapter()

        assert isinstance(adapter, RelateDBAdapter)
        assert adapter.name == "neo4j"

    def test_vectors_are_written_as_plain_lists(self) -> None:
        store = GraphStore(_Driver(), _settings())

        assert store._dialect is not None
        assert store._dialect.native_vector
        assert store._dialect.vector_write("$vec") == "$vec"
