"""Pure-unit tests for :mod:`runic.rag.graph.store` (no live backend).

These cover the dialect-independent logic added for robustness: the
missing-index classifier, the bolt-URI parser, the loud bootstrap error when no
migrate adapter can be built, and the re-raise-vs-degrade behaviour of
:meth:`GraphStore.vector_search` / :meth:`GraphStore.fulltext_search`. They use
a scripted fake driver, so no FalkorDB/Neo4j is required.
"""

from __future__ import annotations

import secrets
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from runic.migrate.adapters.falkordb import FalkorDBAdapter
from runic.ogm.core.descriptors import Field
from runic.ogm.core.models import Node
from runic.ogm.schema.index_manager import IndexSpec
from runic.rag.core.addresses import parse_bolt_uri
from runic.rag.core.config import RagSettings
from runic.rag.core.exceptions import ConfigError
from runic.rag.facade import GraphRAG
from runic.rag.graph.store import GraphStore, _is_index_missing


class _FakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = list(rows)


class _ScriptedDriver:
    """Raises *proc_error* on the KNN/fulltext proc; returns *brute_rows* otherwise."""

    def __init__(
        self, *, proc_error: Exception, brute_rows: list[tuple[Any, ...]] | None = None
    ) -> None:
        self._proc_error = proc_error
        self._brute_rows = brute_rows or []
        self.cyphers: list[str] = []

    def execute(self, cypher: str, params: dict[str, Any] | None = None) -> _FakeResult:
        self.cyphers.append(cypher)
        if "queryNodes" in cypher:  # the native vector/fulltext procedure
            raise self._proc_error
        return _FakeResult(self._brute_rows)


# ── _is_index_missing ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "message",
    [
        "There is no such index 'Entity_embedding'",
        "ERR Unable to locate vector index",
        "Unknown index name",
    ],
)
def test_is_index_missing_true_for_index_errors(message: str) -> None:
    assert _is_index_missing(Exception(message)) is True


@pytest.mark.parametrize(
    "message",
    [
        "Vector dimension mismatch, expected 16 but got 3",
        "Connection refused",
        "read timeout",
        "syntax error near 'CALL'",
        "some unrelated runtime failure",
    ],
)
def test_is_index_missing_false_for_hard_errors(message: str) -> None:
    assert _is_index_missing(Exception(message)) is False


# ── parse_bolt_uri ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("bolt://localhost:7687", ("localhost", 7687)),
        ("bolt://neo4j.example.com:7000", ("neo4j.example.com", 7000)),
        ("bolt://host", ("host", 7687)),
        ("neo4j://h:9999/db", ("h", 9999)),
        ("bolt://localhost:notaport", ("localhost", 7687)),
    ],
)
def testparse_bolt_uri(uri: str, expected: tuple[str, int]) -> None:
    assert parse_bolt_uri(uri) == expected


@pytest.mark.parametrize("backend", ["neo4j", "memgraph", "relatedb"])
@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        (None, "bolt://localhost:7687"),
        ("bolt://db.internal:7690", "bolt://db.internal:7690"),
        ("neo4j://db.internal:7690", "bolt://db.internal:7690"),
        ("bolt+s://db.internal:7690", "bolt+s://db.internal:7690"),
        ("neo4j+s://db.internal:7690", "bolt+s://db.internal:7690"),
        # The certificate is checked here too.
        ("bolt+ssc://db.internal:7690", "bolt+s://db.internal:7690"),
    ],
)
def test_the_address_decides_about_tls(
    backend: str, uri: str | None, expected: str
) -> None:
    assert _addresses(backend, uri) == [expected, expected]


@pytest.mark.parametrize(
    ("backend", "expected"),
    [
        ("neo4j", "bolt+s://db.internal:7690"),
        ("memgraph", "bolt://db.internal:7690"),
        ("relatedb", "bolt://db.internal:7690"),
    ],
)
def test_an_address_that_does_not_mention_tls_changes_nothing(
    backend: str, expected: str
) -> None:
    assert _addresses(backend, "db.internal:7690") == [expected, expected]


def _addresses(backend: str, uri: str | None) -> list[str]:
    """Return where the driver and the connection for the indexes go."""
    settings = RagSettings(
        database={"backend": backend, "uri": uri},
        llm={"api_key": "sk-test"},
        embedding={"api_key": "sk-test"},
    )
    with patch("neo4j.GraphDatabase.driver", return_value=MagicMock()) as bolt:
        GraphRAG._build_driver(settings)
        GraphStore(MagicMock(), settings)._build_adapter()
    return [call.args[0] for call in bolt.call_args_list]


# ── bootstrap_schema fails loudly without an adapter ──────────────────────────


def test_bootstrap_raises_configerror_without_adapter(
    rag_settings: RagSettings,
) -> None:
    # backend is falkordb but the driver exposes no falkordb_connection(), so no
    # migrate adapter can be built — must raise, never silently skip.
    driver = _ScriptedDriver(proc_error=RuntimeError("unused"))
    store = GraphStore(driver, rag_settings)
    with pytest.raises(ConfigError, match="bootstrap schema"):
        store.bootstrap_schema()


# ── bootstrap_schema: fulltext properties ─────────────────────────────────────


class _Article(Node, labels=["RagArticle"], primary_label="RagArticle"):
    id: str = Field(primary_key=True)
    title: str = Field(index_type="FULLTEXT")


class _ArticleWithBody(Node, labels=["RagArticle"], primary_label="RagArticle"):
    """The same label after the model gained a second searchable field."""

    id: str = Field(primary_key=True)
    title: str = Field(index_type="FULLTEXT")
    body: str = Field(index_type="FULLTEXT")


def _fulltext_adapter(*, additive: bool, indexed: set[str]) -> MagicMock:
    adapter = MagicMock()
    adapter.fulltext_index_is_additive = additive
    adapter.get_existing_specs.return_value = {
        IndexSpec("RagArticle", prop, "FULLTEXT") for prop in indexed
    }
    return adapter


@pytest.mark.parametrize(
    ("additive", "indexed", "expected"),
    [
        (True, set(), ["body", "title"]),
        (True, {"title"}, ["body"]),
        (True, {"title", "body"}, None),
        (False, {"title"}, ["body", "title"]),
    ],
)
def test_bootstrap_fulltext_properties(
    rag_settings: RagSettings,
    additive: bool,
    indexed: set[str],
    expected: list[str] | None,
) -> None:
    adapter = _fulltext_adapter(additive=additive, indexed=indexed)
    driver = _ScriptedDriver(proc_error=RuntimeError("unused"))
    store = GraphStore(driver, rag_settings, [_ArticleWithBody], adapter=adapter)

    store.bootstrap_schema()

    if expected is None:
        adapter.create_fulltext_index.assert_not_called()
    else:
        adapter.create_fulltext_index.assert_called_once_with("RagArticle", *expected)


@pytest.mark.integration
def test_bootstrap_indexes_a_new_fulltext_property_on_falkordb(
    rag_settings: RagSettings, falkordb_server: Any
) -> None:
    graph = falkordb_server.select_graph(f"test_rag_ft_{secrets.token_hex(6)}")
    adapter = FalkorDBAdapter(falkordb_server, graph)
    driver = _ScriptedDriver(proc_error=RuntimeError("unused"))
    try:
        GraphStore(driver, rag_settings, [_Article], adapter=adapter).bootstrap_schema()

        GraphStore(
            driver, rag_settings, [_ArticleWithBody], adapter=adapter
        ).bootstrap_schema()

        assert {
            IndexSpec("RagArticle", "title", "FULLTEXT"),
            IndexSpec("RagArticle", "body", "FULLTEXT"),
        } <= adapter.get_existing_specs()
    finally:
        graph.delete()


# ── vector_search: re-raise hard errors, degrade only on missing index ────────


def test_vector_search_reraises_hard_error(rag_settings: RagSettings) -> None:
    driver = _ScriptedDriver(
        proc_error=RuntimeError("Vector dimension mismatch, expected 16 but got 3"),
    )
    store = GraphStore(driver, rag_settings)
    with pytest.raises(RuntimeError, match="dimension mismatch"):
        store.vector_search(label="Entity", prop="embedding", query_vec=[1.0], k=5)


def test_vector_search_degrades_to_brute_force_on_missing_index(
    rag_settings: RagSettings,
) -> None:
    driver = _ScriptedDriver(
        proc_error=RuntimeError("There is no such index 'Entity_embedding'"),
        brute_rows=[("person:alice", [1.0, 0.0]), ("person:bob", [0.0, 1.0])],
    )
    store = GraphStore(driver, rag_settings)
    hits = store.vector_search(
        label="Entity", prop="embedding", query_vec=[1.0, 0.0], k=5
    )
    keys = {hit.key for hit in hits}
    assert keys == {"person:alice", "person:bob"}
    # The closest vector ranks first.
    assert hits[0].key == "person:alice"


# ── fulltext_search: re-raise hard errors, empty only on missing index ────────


def test_fulltext_search_reraises_hard_error(rag_settings: RagSettings) -> None:
    driver = _ScriptedDriver(proc_error=RuntimeError("Connection refused"))
    store = GraphStore(driver, rag_settings)
    with pytest.raises(RuntimeError, match="Connection refused"):
        store.fulltext_search(label="Entity", prop="name", query="alice", k=5)


def test_fulltext_search_empty_on_missing_index(rag_settings: RagSettings) -> None:
    driver = _ScriptedDriver(proc_error=RuntimeError("no such index 'Entity'"))
    store = GraphStore(driver, rag_settings)
    assert store.fulltext_search(label="Entity", prop="name", query="x", k=5) == []
