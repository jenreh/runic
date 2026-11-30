"""Unit tests for RelateDBAdapter."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock, patch

import pytest

from runic.migrate.adapters import GraphAdapter, create_adapter
from runic.migrate.adapters.relatedb import RelateDBAdapter
from runic.ogm.driver.bolt import BoltResult
from runic.ogm.driver.relatedb import RelateDBDialect
from runic.ogm.schema.index_manager import IndexSpec
from tests.runic.migrate.adapters.relatedb_fakes import (
    constraint_row,
    index_row,
    make_adapter,
    vector_config,
)


class TestConstruction:
    def test_registered_with_plaintext_defaults(self) -> None:
        with patch("neo4j.GraphDatabase.driver", return_value=MagicMock()) as bolt:
            adapter = create_adapter("relatedb", port=7689)

        assert isinstance(adapter, RelateDBAdapter)
        assert isinstance(adapter, GraphAdapter)
        assert adapter.name == "neo4j"
        assert isinstance(adapter._driver.dialect, RelateDBDialect)
        bolt.assert_called_once_with(
            "bolt://localhost:7689",
            auth=("relate", ""),
            liveness_check_timeout=240.0,
        )

    def test_fork_refuses_so_the_real_data_is_never_a_scratch_graph(self) -> None:
        adapter, driver = make_adapter()

        with pytest.raises(NotImplementedError, match="single namespace"):
            adapter.fork("neo4j__test")

        assert driver.statements == []


class TestDeleteGraph:
    def test_deletes_in_batches_until_empty(self) -> None:
        adapter, _ = make_adapter()
        counts = iter([10_000, 3, 0])
        adapter._driver = MagicMock()
        adapter._driver.execute.side_effect = lambda *_: BoltResult(
            [[next(counts)]], ["deleted"]
        )

        adapter.delete_graph()

        assert adapter._driver.execute.call_count == 3
        statement = adapter._driver.execute.call_args.args[0]
        assert "LIMIT 10000 DETACH DELETE n" in statement


class TestRangeIndex:
    def test_node(self) -> None:
        adapter, driver = make_adapter()

        adapter.create_range_index("User", "email")

        assert driver.statements == [
            "CREATE INDEX `User_email` IF NOT EXISTS FOR (n:`User`) ON (n.`email`)"
        ]

    def test_relationship_is_undirected_and_separately_named(self) -> None:
        adapter, driver = make_adapter()

        adapter.create_range_index("KNOWS", "since", rel=True)

        assert driver.statements == [
            "CREATE INDEX `KNOWS_since_rel` IF NOT EXISTS "
            "FOR ()-[n:`KNOWS`]-() ON (n.`since`)"
        ]

    def test_drop_uses_the_live_name(self) -> None:
        adapter, driver = make_adapter(
            [
                index_row("by_hand", "RANGE", ["User"], ["email"]),
                index_row("owned", "RANGE", ["User"], ["email"], owner="owned"),
                index_row("pair", "RANGE", ["User"], ["email", "id"]),
            ]
        )

        adapter.drop_range_index("User", "email")

        assert driver.statements == ["DROP INDEX `by_hand` IF EXISTS"]

    def test_drop_falls_back_to_the_runic_name(self) -> None:
        adapter, driver = make_adapter()

        adapter.drop_range_index("User", "email")

        assert driver.statements == ["DROP INDEX `User_email` IF EXISTS"]


class TestFulltextIndex:
    def test_node(self) -> None:
        adapter, driver = make_adapter()

        adapter.create_fulltext_index("Post", "title", "body")

        assert driver.statements == [
            "CREATE FULLTEXT INDEX `Post` IF NOT EXISTS "
            "FOR (n:`Post`) ON EACH [n.`title`, n.`body`]"
        ]

    def test_relationship(self) -> None:
        adapter, driver = make_adapter()

        adapter.create_fulltext_index("RATED", "note", rel=True)

        assert driver.statements == [
            "CREATE FULLTEXT INDEX `RATED_rel` IF NOT EXISTS "
            "FOR ()-[n:`RATED`]-() ON EACH [n.`note`]"
        ]

    def test_language_and_stopwords_warn(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        adapter, _ = make_adapter()

        with caplog.at_level(logging.WARNING):
            adapter.create_fulltext_index(
                "Post", "title", language="german", stopwords=["der"]
            )

        assert "ignored" in caplog.text

    def test_needs_a_property(self) -> None:
        adapter, _ = make_adapter()

        with pytest.raises(ValueError, match="property"):
            adapter.create_fulltext_index("Post")

    def test_drop_finds_the_index_of_that_entity(self) -> None:
        adapter, driver = make_adapter(
            [
                index_row("node_ft", "FULLTEXT", ["R"], ["note"]),
                index_row("rel_ft", "FULLTEXT", ["R"], ["note"], entity="RELATIONSHIP"),
            ]
        )

        adapter.drop_fulltext_index("R", "note", rel=True)

        assert driver.statements == ["DROP INDEX `rel_ft` IF EXISTS"]


class TestVectorIndex:
    def test_node_with_options_and_filter_properties(self) -> None:
        adapter, driver = make_adapter()

        adapter.create_vector_index(
            "Doc",
            "emb",
            8,
            "Cosine",
            m=32,
            ef_construction=300,
            filter_props=["lang", "year"],
        )

        assert driver.statements == [
            "CREATE VECTOR INDEX `Doc_emb` IF NOT EXISTS FOR (n:`Doc`) "
            "ON (n.`emb`) WITH [n.`lang`, n.`year`] OPTIONS {indexConfig: {"
            "`vector.dimensions`: 8, `vector.similarity_function`: 'cosine', "
            "`vector.hnsw.m`: 32, `vector.hnsw.ef_construction`: 300}}"
        ]

    def test_relationship(self) -> None:
        adapter, driver = make_adapter()

        adapter.create_vector_index("SIM", "emb", 3, "euclidean", rel=True)

        assert driver.statements[0].startswith(
            "CREATE VECTOR INDEX `SIM_emb_rel` IF NOT EXISTS "
            "FOR ()-[n:`SIM`]-() ON (n.`emb`) OPTIONS"
        )

    def test_dimension_zero_warns_and_skips(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        adapter, driver = make_adapter()

        with caplog.at_level(logging.WARNING):
            adapter.create_vector_index("Doc", "emb", 0, "cosine")

        assert driver.statements == []
        assert "dimension=0" in caplog.text

    @pytest.mark.parametrize(
        ("dimension", "similarity", "match"),
        [
            (4097, "cosine", "dimension"),
            (-1, "cosine", "dimension"),
            (3, "dot", "similarity"),
            (3, "cosine'}} //", "similarity"),
        ],
    )
    def test_invalid_arguments(
        self, dimension: int, similarity: str, match: str
    ) -> None:
        adapter, driver = make_adapter()

        with pytest.raises(ValueError, match=match):
            adapter.create_vector_index("Doc", "emb", dimension, similarity)

        assert driver.statements == []

    def test_drop_matches_the_first_property_only(self) -> None:
        adapter, driver = make_adapter(
            [
                index_row("other", "VECTOR", ["Doc"], ["x", "emb"]),
                index_row("mine", "VECTOR", ["Doc"], ["emb", "lang"]),
            ]
        )

        adapter.drop_vector_index("Doc", "emb")

        assert driver.statements == ["DROP INDEX `mine` IF EXISTS"]


class TestCreateConstraint:
    @pytest.mark.parametrize(
        ("args", "kwargs", "expected"),
        [
            (
                ("UNIQUE", "NODE", "User", ["email"]),
                {},
                "`User_email_unique` IF NOT EXISTS FOR (n:`User`) "
                "REQUIRE n.`email` IS UNIQUE",
            ),
            (
                ("UNIQUE", "NODE", "User", ["a", "b"]),
                {},
                "`User_a__b_unique` IF NOT EXISTS FOR (n:`User`) "
                "REQUIRE (n.`a`, n.`b`) IS UNIQUE",
            ),
            (
                ("MANDATORY", "RELATIONSHIP", "R", ["a"]),
                {},
                "`R_a_rel_exists` IF NOT EXISTS FOR ()-[n:`R`]-() "
                "REQUIRE n.`a` IS NOT NULL",
            ),
            (
                ("KEY", "NODE", "User", ["a", "b"]),
                {},
                "`User_a__b_key` IF NOT EXISTS FOR (n:`User`) "
                "REQUIRE (n.`a`, n.`b`) IS KEY",
            ),
            (
                ("TYPE", "NODE", "User", ["tags"]),
                {"property_type": "list<string not null> | string"},
                "`User_tags_type` IF NOT EXISTS FOR (n:`User`) "
                "REQUIRE n.`tags` IS :: STRING | LIST<STRING NOT NULL>",
            ),
        ],
    )
    def test_kinds(
        self,
        args: tuple[str, str, str, list[str]],
        kwargs: dict[str, str],
        expected: str,
    ) -> None:
        adapter, driver = make_adapter()

        adapter.create_constraint(*args, **kwargs)

        assert driver.statements == [f"CREATE CONSTRAINT {expected}"]

    @pytest.mark.parametrize(
        ("args", "kwargs", "match"),
        [
            (("EXISTS", "NODE", "U", ["a"]), {}, "kind"),
            (("UNIQUE", "EDGE", "U", ["a"]), {}, "entity"),
            (("UNIQUE", "NODE", "U", []), {}, "property"),
            (("TYPE", "NODE", "U", ["a"]), {}, "property_type"),
            (("TYPE", "NODE", "U", ["a", "b"]), {"property_type": "STRING"}, "one"),
            (("UNIQUE", "NODE", "U", ["a"]), {"property_type": "STRING"}, "TYPE"),
            (
                ("TYPE", "NODE", "U", ["a"]),
                {"property_type": "STRING} DETACH DELETE n //"},
                "property type",
            ),
        ],
    )
    def test_invalid_arguments(
        self,
        args: tuple[str, str, str, list[str]],
        kwargs: dict[str, str],
        match: str,
    ) -> None:
        adapter, driver = make_adapter()

        with pytest.raises(ValueError, match=match):
            adapter.create_constraint(*args, **kwargs)

        assert driver.statements == []


class TestDropConstraint:
    def test_uses_the_live_name_of_the_matching_constraint(self) -> None:
        adapter, driver = make_adapter(
            constraints=[
                constraint_row("u", "NODE_PROPERTY_UNIQUENESS", "User", ["a"]),
                constraint_row("k", "NODE_KEY", "User", ["a"]),
            ]
        )

        adapter.drop_constraint("KEY", "NODE", "User", ["a"])

        assert driver.statements == ["DROP CONSTRAINT `k` IF EXISTS"]

    def test_falls_back_to_the_runic_name(self) -> None:
        adapter, driver = make_adapter()

        adapter.drop_constraint("TYPE", "NODE", "User", ["a"])

        assert driver.statements == ["DROP CONSTRAINT `User_a_type` IF EXISTS"]


class TestGetExistingSpecs:
    def test_reads_relatedb_rows(self) -> None:
        adapter, _ = make_adapter(
            [
                index_row("lookup", "LOOKUP", None, None),
                index_row("r", "RANGE", ["User"], ["name"]),
                index_row("owned", "RANGE", ["User"], ["email"], owner="owned"),
                index_row("ft", "FULLTEXT", ["Post"], ["title", "body"]),
                index_row(
                    "v", "VECTOR", ["Doc"], ["emb", "lang"], config=vector_config()
                ),
                index_row("rel", "RANGE", ["R"], ["x"], entity="RELATIONSHIP"),
            ],
            [
                constraint_row("u", "NODE_PROPERTY_UNIQUENESS", "User", ["email"]),
                constraint_row("c", "NODE_PROPERTY_UNIQUENESS", "User", ["a", "b"]),
                constraint_row("m", "NODE_PROPERTY_EXISTENCE", "User", ["name"]),
            ],
        )

        assert adapter.get_existing_specs() == {
            IndexSpec("User", "name", "RANGE"),
            IndexSpec("Post", "title", "FULLTEXT"),
            IndexSpec("Post", "body", "FULLTEXT"),
            IndexSpec("Doc", "emb", "VECTOR"),
            IndexSpec("User", "email", "UNIQUE"),
        }

    def test_a_failing_show_is_not_an_empty_schema(self) -> None:
        adapter, _ = make_adapter()
        adapter._driver = MagicMock()
        adapter._driver.execute.side_effect = RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            adapter.get_existing_specs()
