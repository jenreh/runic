"""New schema options: property types, operations guard, autogen, introspection."""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import MagicMock

import pytest

from runic.migrate import autogen
from runic.migrate.introspect import (
    ConstraintSpec,
    IndexSpec,
    LiveSchema,
    SchemaSnapshot,
    full_downgrade_ops,
    full_upgrade_ops,
    render_manifest_code,
)
from runic.migrate.manifest import (
    FulltextIndex,
    KeyConstraint,
    MandatoryConstraint,
    RangeIndex,
    SchemaManifest,
    TypeConstraint,
    UniqueConstraint,
    VectorIndex,
)
from runic.migrate.operations import GraphOperations
from runic.migrate.property_types import normalize_property_type
from runic.migrate.script import render_op_body
from tests.runic.migrate.adapters.relatedb_fakes import (
    constraint_row,
    index_row,
    make_adapter,
    vector_config,
)

# ---------------------------------------------------------------------------
# Property types
# ---------------------------------------------------------------------------


class TestNormalizePropertyType:
    @pytest.mark.parametrize(
        ("given", "expected"),
        [
            ("string", "STRING"),
            ("BOOL", "BOOLEAN"),
            ("signed  integer", "INTEGER"),
            ("timestamp with time zone", "ZONED DATETIME"),
            ("time without time zone", "LOCAL TIME"),
            ("array<varchar not null>", "LIST<STRING NOT NULL>"),
            ("vector<float64>(3)", "VECTOR<FLOAT NOT NULL>(3)"),
            ("VECTOR<INTEGER8 NOT NULL>(2)", "VECTOR<INTEGER8 NOT NULL>(2)"),
            (
                "list<string not null>|string|string",
                "STRING | LIST<STRING NOT NULL>",
            ),
        ],
    )
    def test_canonical_form(self, given: str, expected: str) -> None:
        assert normalize_property_type(given) == expected

    def test_union_order_does_not_matter(self) -> None:
        assert normalize_property_type("FLOAT | INTEGER") == normalize_property_type(
            "INTEGER | FLOAT"
        )

    @pytest.mark.parametrize(
        "bad",
        [
            "",
            "ANY",
            "STRING NOT NULL",
            "LIST<STRING>",
            "LIST<LIST<STRING NOT NULL> NOT NULL>",
            "VECTOR<STRING>(3)",
            "VECTOR<FLOAT>",
            "STRING |",
            "STRING}; MATCH (n) DETACH DELETE n",
        ],
    )
    def test_anything_else_raises(self, bad: str) -> None:
        with pytest.raises(ValueError, match="property type"):
            normalize_property_type(bad)


# ---------------------------------------------------------------------------
# Operations guard
# ---------------------------------------------------------------------------

_NEW_OPTIONS: list[tuple[str, tuple[Any, ...], dict[str, Any], str]] = [
    ("create_fulltext_index", ("R", "p"), {"rel": True}, "rel=True"),
    ("drop_fulltext_index", ("R", "p"), {"rel": True}, "rel=True"),
    ("create_vector_index", ("R", "p", 3, "cosine"), {"rel": True}, "rel=True"),
    ("drop_vector_index", ("R", "p"), {"rel": True}, "rel=True"),
    (
        "create_vector_index",
        ("D", "p", 3, "cosine"),
        {"filter_props": ["a"]},
        "filter_props",
    ),
    ("create_constraint", ("KEY", "NODE", "U", ["a"]), {}, "KEY"),
    ("drop_constraint", ("KEY", "NODE", "U", ["a"]), {}, "KEY"),
    (
        "create_constraint",
        ("TYPE", "NODE", "U", ["a"]),
        {"property_type": "STRING"},
        "TYPE",
    ),
    (
        "create_constraint",
        ("UNIQUE", "NODE", "U", ["a"]),
        {"property_type": "STRING"},
        "property_type",
    ),
]


class TestOperationsGuard:
    @pytest.mark.parametrize(("method", "args", "kwargs", "named"), _NEW_OPTIONS)
    @pytest.mark.parametrize("preview", [False, True])
    def test_unsupported_option_is_refused_by_name(
        self,
        method: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        named: str,
        preview: bool,
    ) -> None:
        adapter = MagicMock(schema_features=frozenset())
        ops = GraphOperations(adapter, preview=preview)

        with pytest.raises(NotImplementedError, match=named):
            getattr(ops, method)(*args, **kwargs)

        assert not getattr(adapter, method).called

    def test_existing_calls_are_forwarded_unchanged(self) -> None:
        adapter = MagicMock(schema_features=frozenset())
        ops = GraphOperations(adapter)

        ops.create_fulltext_index("P", "t")
        ops.drop_vector_index("D", "e")
        ops.create_constraint("UNIQUE", "NODE", "U", ["a"])

        adapter.create_fulltext_index.assert_called_once_with(
            "P", "t", language=None, stopwords=None
        )
        adapter.drop_vector_index.assert_called_once_with("D", "e")
        adapter.create_constraint.assert_called_once_with("UNIQUE", "NODE", "U", ["a"])

    def test_relatedb_receives_the_new_options(self) -> None:
        adapter, driver = make_adapter()
        ops = GraphOperations(adapter)

        ops.create_vector_index("R", "e", 3, "cosine", rel=True, filter_props=["lang"])
        ops.create_constraint("TYPE", "NODE", "U", ["a"], property_type="STRING")

        assert "FOR ()-[n:`R`]-()" in driver.statements[0]
        assert "WITH [n.`lang`]" in driver.statements[0]
        assert driver.statements[1].endswith("IS :: STRING")


# ---------------------------------------------------------------------------
# Autogenerate
# ---------------------------------------------------------------------------


def _live(**kwargs: Any) -> LiveSchema:
    empty: dict[str, Any] = {
        "range_indexes": [],
        "fulltext_indexes": [],
        "vector_indexes": [],
        "constraints": [],
    }
    return LiveSchema(**{**empty, **kwargs})


class TestAutogen:
    def test_new_options_are_rendered(self) -> None:
        manifest = SchemaManifest(
            fulltext_indexes=[FulltextIndex("R", ["note"], rel=True)],
            vector_indexes=[
                VectorIndex("D", "e", 3, "cosine", filter_props=["lang"], rel=True)
            ],
            constraints=[
                KeyConstraint("NODE", "U", ["a", "b"]),
                TypeConstraint("NODE", "U", ["c"], "STRING"),
            ],
        )

        calls = [op.op_call for op in autogen.diff_schema(manifest, _live())]

        assert calls == [
            "op.create_fulltext_index('R', 'note', rel=True)",
            "op.create_vector_index('D', 'e', 3, 'cosine', m=16, "
            "ef_construction=200, ef_runtime=10, rel=True, filter_props=['lang'])",
            "op.create_constraint('KEY', 'NODE', 'U', ['a', 'b'])",
            "op.create_constraint('TYPE', 'NODE', 'U', ['c'], property_type='STRING')",
        ]

    def test_node_and_relationship_indexes_differ(self) -> None:
        manifest = SchemaManifest(fulltext_indexes=[FulltextIndex("R", ["n"])])
        live = _live(fulltext_indexes=[FulltextIndex("R", ["n"], rel=True)])

        actions = [op.action for op in autogen.diff_schema(manifest, live)]

        assert actions == ["drop", "create"]

    def test_changed_filter_props_recreate_the_index(self) -> None:
        manifest = SchemaManifest(
            vector_indexes=[VectorIndex("D", "e", 3, "cosine", filter_props=["a"])]
        )
        live = _live(vector_indexes=[VectorIndex("D", "e", 3, "cosine")])

        actions = [op.action for op in autogen.diff_schema(manifest, live)]

        assert actions == ["drop", "create"]

    def test_equivalent_type_spellings_do_not_differ(self) -> None:
        manifest = SchemaManifest(
            constraints=[TypeConstraint("NODE", "U", ["a"], "int | bool")]
        )
        live = _live(
            constraints=[
                TypeConstraint("NODE", "U", ["a"], "BOOLEAN | INTEGER"),
            ]
        )

        assert autogen.diff_schema(manifest, live) == []

    def test_constraint_kinds_are_distinct(self) -> None:
        manifest = SchemaManifest(constraints=[KeyConstraint("NODE", "U", ["a"])])
        live = _live(constraints=[MandatoryConstraint("NODE", "U", ["a"])])

        calls = [op.op_call for op in autogen.diff_schema(manifest, live)]

        assert calls == [
            "op.drop_constraint('MANDATORY', 'NODE', 'U', ['a'])",
            "op.create_constraint('KEY', 'NODE', 'U', ['a'])",
        ]

    def test_existing_output_is_unchanged(self) -> None:
        manifest = SchemaManifest(
            range_indexes=[RangeIndex("U", "a")],
            fulltext_indexes=[FulltextIndex("P", ["t"])],
            vector_indexes=[VectorIndex("D", "e", 3, "cosine")],
            constraints=[UniqueConstraint("NODE", "U", ["a"])],
        )

        calls = [op.op_call for op in autogen.diff_schema(manifest, _live())]

        assert calls == [
            "op.create_range_index('U', 'a')",
            "op.create_fulltext_index('P', 't')",
            "op.create_vector_index('D', 'e', 3, 'cosine', m=16, "
            "ef_construction=200, ef_runtime=10)",
            "op.create_constraint('UNIQUE', 'NODE', 'U', ['a'])",
        ]


# ---------------------------------------------------------------------------
# Introspection
# ---------------------------------------------------------------------------


def _full_adapter() -> Any:
    adapter, _ = make_adapter(
        [
            index_row("lookup", "LOOKUP", None, None),
            index_row("U_name", "RANGE", ["U"], ["name"]),
            index_row("owned", "RANGE", ["U"], ["email"], owner="owned"),
            index_row("pair", "RANGE", ["U"], ["a", "b"]),
            index_row("R_x", "RANGE", ["R"], ["x"], entity="RELATIONSHIP"),
            index_row("R_rel", "FULLTEXT", ["R"], ["note"], entity="RELATIONSHIP"),
            index_row("multi", "FULLTEXT", ["A", "B"], ["t"]),
            index_row("D_e", "VECTOR", ["D"], ["e", "lang"], config=vector_config()),
            index_row("nodim", "VECTOR", ["N"], ["e"], config={}),
            index_row("text", "TEXT", ["D"], ["t"]),
            index_row("point", "POINT", ["D"], ["p"]),
            index_row("v", "RANGE", ["_RunicMigrateVersion"], ["singleton"]),
        ],
        [
            constraint_row("u", "NODE_PROPERTY_UNIQUENESS", "U", ["email"]),
            constraint_row(
                "m",
                "RELATIONSHIP_PROPERTY_EXISTENCE",
                "R",
                ["x"],
                entity="RELATIONSHIP",
            ),
            constraint_row("k", "NODE_KEY", "U", ["a", "b"]),
            constraint_row(
                "t", "NODE_PROPERTY_TYPE", "U", ["c"], property_type="STRING"
            ),
            constraint_row(
                "graph_type",
                "NODE_PROPERTY_EXISTENCE",
                "G",
                ["x"],
                classification="dependent",
            ),
            constraint_row("new", "NODE_LABEL_EXISTENCE", "U", []),
        ],
    )
    return adapter


class TestRelateDBIntrospection:
    def test_live_schema(self) -> None:
        live = _full_adapter().read_live_schema()

        assert live.range_indexes == [
            RangeIndex("U", "name"),
            RangeIndex("R", "x", rel=True),
        ]
        assert live.fulltext_indexes == [FulltextIndex("R", ["note"], rel=True)]
        assert live.vector_indexes == [
            VectorIndex(
                "D",
                "e",
                3,
                "cosine",
                m=16,
                ef_construction=100,
                filter_props=["lang"],
            )
        ]
        assert live.constraints == [
            KeyConstraint("NODE", "U", ["a", "b"]),
            MandatoryConstraint("RELATIONSHIP", "R", ["x"]),
            TypeConstraint("NODE", "U", ["c"], "STRING"),
            UniqueConstraint("NODE", "U", ["email"]),
        ]

    def test_warns_about_what_it_cannot_represent(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING):
            _full_adapter().introspect_schema()

        for name in ("pair", "multi", "nodim", "text", "point", "graph_type", "new"):
            assert f"'{name}'" in caplog.text

    def test_baseline_ops_recreate_every_option(self) -> None:
        snapshot = _full_adapter().introspect_schema()

        up = render_op_body(full_upgrade_ops(snapshot))
        down = render_op_body(full_downgrade_ops(snapshot))

        assert "# op." not in up + down
        assert (
            "op.create_vector_index('D', 'e', dimension=3, similarity='cosine', "
            "m=16, ef_construction=100, filter_props=['lang'])"
        ) in up
        assert "op.create_fulltext_index('R', 'note', rel=True)" in up
        assert (
            "op.create_constraint('TYPE', 'NODE', 'U', ['c'], property_type='STRING')"
        ) in up
        assert "op.drop_fulltext_index('R', 'note', rel=True)" in down
        assert "op.drop_vector_index('D', 'e')" in down

    def test_rendered_manifest_matches_the_live_schema(self) -> None:
        adapter = _full_adapter()
        namespace: dict[str, Any] = {}

        exec(  # noqa: S102
            render_manifest_code(adapter.introspect_schema()), namespace
        )

        manifest = namespace["target_manifest"]
        assert autogen.diff_schema(manifest, adapter.read_live_schema()) == []


class TestSnapshotsWithoutCompleteOptions:
    """FalkorDB-style specs keep their previous rendering."""

    def test_relationship_flags_and_comment_are_unchanged(self) -> None:
        snapshot = SchemaSnapshot(
            indexes=[
                IndexSpec("R", ["t"], "FULLTEXT", "RELATIONSHIP"),
                IndexSpec(
                    "R",
                    ["e"],
                    "VECTOR",
                    "RELATIONSHIP",
                    {"dimension": 3, "M": 32},
                ),
            ],
            constraints=[ConstraintSpec("UNIQUE", "U", ["a"], "NODE")],
        )

        up = render_op_body(full_upgrade_ops(snapshot))

        assert "op.create_fulltext_index('R', 't')" in up
        assert (
            "# op.create_vector_index('R', 'e', dimension=3, similarity='cosine')"
            "  # verify options manually"
        ) in up
        assert "rel=True" not in render_manifest_code(snapshot)
