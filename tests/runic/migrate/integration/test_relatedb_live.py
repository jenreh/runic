"""Migration behaviour that only a running RelateDB can confirm.

Start the server and select the backend with::

    docker compose -f docker-compose.test.yml up -d --wait relatedb
    RUNIC_TEST_BACKENDS=relatedb task test
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from runic.migrate import autogen
from runic.migrate.adapters.relatedb import RelateDBAdapter
from runic.migrate.cli import app
from runic.migrate.context import Runic
from runic.migrate.introspect import render_manifest_code
from runic.migrate.operations import GraphOperations
from tests._backends import enabled_backends, make_driver
from tests.runic.migrate.cli._helpers import runner, write_rev

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        "relatedb" not in enabled_backends(), reason="relatedb is not enabled"
    ),
]


@pytest.fixture
def adapter() -> Iterator[RelateDBAdapter]:
    driver, cleanup = make_driver("relatedb", "neo4j")
    yield RelateDBAdapter(driver, "neo4j")
    cleanup()


def _declare_everything(op: GraphOperations) -> None:
    op.create_range_index("User", "name")
    op.create_range_index("KNOWS", "since", rel=True)
    op.create_fulltext_index("Post", "title", "body")
    op.create_fulltext_index("RATED", "note", rel=True)
    op.create_vector_index("Doc", "emb", 3, "cosine", filter_props=["lang"])
    op.create_vector_index("SIM", "emb", 3, "euclidean", rel=True)
    op.create_constraint("UNIQUE", "NODE", "User", ["email"])
    op.create_constraint("UNIQUE", "NODE", "User", ["a", "b"])
    op.create_constraint("UNIQUE", "RELATIONSHIP", "KNOWS", ["uid"])
    op.create_constraint("MANDATORY", "NODE", "User", ["x", "y"])
    op.create_constraint("MANDATORY", "RELATIONSHIP", "KNOWS", ["since"])
    op.create_constraint("KEY", "NODE", "Org", ["a", "b"])
    op.create_constraint("KEY", "RELATIONSHIP", "OWNS", ["id"])
    for label, prop, property_type in (
        ("User", "age", "int"),
        ("User", "tags", "list<string not null> | string"),
        ("Doc", "v", "vector<float32>(3)"),
        ("Doc", "at", "timestamp with time zone"),
    ):
        op.create_constraint("TYPE", "NODE", label, [prop], property_type=property_type)
    op.create_constraint("TYPE", "RELATIONSHIP", "KNOWS", ["w"], property_type="float")


def _manifest(adapter: RelateDBAdapter) -> Any:
    namespace: dict[str, Any] = {}
    exec(render_manifest_code(adapter.introspect_schema()), namespace)  # noqa: S102
    return namespace["target_manifest"]


def test_baseline_round_trip_leaves_no_diff(
    adapter: RelateDBAdapter, tmp_path: Path
) -> None:
    _declare_everything(GraphOperations(adapter))
    manifest = _manifest(adapter)
    assert len(manifest.constraints) == 12
    script_location = tmp_path / "runic"
    runner.invoke(app, ["init", str(script_location)])
    Runic(adapter, script_location).baseline("base")

    make_driver("relatedb", "neo4j")  # a factory call empties the server
    assert adapter.introspect_schema().constraints == []
    context = Runic(adapter, script_location)
    context.upgrade(target="head")

    assert autogen.diff_schema(manifest, adapter.read_live_schema()) == []
    assert context.current() is not None

    context.downgrade(target="base")
    live = adapter.read_live_schema()
    assert not any(
        (
            live.range_indexes,
            live.fulltext_indexes,
            live.vector_indexes,
            live.constraints,
        )
    )


def test_autogenerate_drops_an_index_created_by_hand(
    adapter: RelateDBAdapter,
) -> None:
    adapter.run_query("CREATE FULLTEXT INDEX handmade FOR (n:Post) ON EACH [n.t]")
    ops = autogen.diff_schema(
        _manifest(adapter).__class__(), adapter.read_live_schema()
    )

    for op in ops:
        exec(op.op_call, {"op": GraphOperations(adapter)})  # noqa: S102

    assert adapter.read_live_schema().fulltext_indexes == []


def test_runic_test_is_refused_with_the_data_intact(
    adapter: RelateDBAdapter, tmp_path: Path
) -> None:
    adapter.run_query("CREATE (:Keep {id: 1})")
    script_location = tmp_path / "runic"
    runner.invoke(app, ["init", str(script_location)])
    write_rev(script_location / "versions", "aaa111aaa111")

    with (
        patch("runic.migrate.cli._exec_env"),
        patch("runic.migrate.context.get", return_value=MagicMock(adapter=adapter)),
    ):
        result = runner.invoke(
            app,
            ["test", "aaa111aaa111", "--config", str(script_location / "env.py")],
        )

    assert result.exit_code == 1
    assert "single namespace" in result.output
    assert adapter.run_ro_query("MATCH (n:Keep) RETURN count(n)").rows == [[1]]


def test_delete_graph_empties_more_than_one_batch(adapter: RelateDBAdapter) -> None:
    adapter.run_query("UNWIND range(1, 12000) AS i CREATE (:Big {i: i})")

    adapter.delete_graph()

    assert adapter.run_ro_query("MATCH (n) RETURN count(n)").rows == [[0]]
