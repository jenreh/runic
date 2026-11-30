"""Unit tests for IndexManager dispatch and extract_declared_specs."""

from __future__ import annotations

import pytest

from runic.migrate.adapters.age import AGEAdapter
from runic.migrate.adapters.arcadedb import ArcadeDBAdapter
from runic.migrate.adapters.falkordb import FalkorDBAdapter, FalkorDBIndexAdapter
from runic.migrate.adapters.memgraph import MemgraphAdapter
from runic.migrate.adapters.neo4j import Neo4jAdapter
from runic.migrate.adapters.relatedb import RelateDBAdapter
from runic.migrate.schema import IndexManager
from runic.ogm.core.descriptors import Field, Relation
from runic.ogm.core.models import Edge, Node
from runic.ogm.schema.index_manager import IndexSpec, extract_declared_specs

# ---------------------------------------------------------------------------
# Test entities
# ---------------------------------------------------------------------------


class SchemaPersonNode(Node, labels=["SchemaPerson"]):
    id: str
    email: str = Field(index=True, unique=True)
    name: str
    bio: str = Field(index_type="FULLTEXT")
    age: int = Field(index=True)


class SchemaLocationNode(
    Node, labels=["SchemaLocation"], primary_label="SchemaLocation"
):
    id: str
    title: str = Field(index_type="FULLTEXT")
    latitude: float = Field(index=True)


class SchemaNodeNoIndexes(Node, labels=["SchemaNoIdx"]):
    id: str
    value: str


# ---------------------------------------------------------------------------
# _MockAdapter
# ---------------------------------------------------------------------------


class _MockAdapter:
    """Minimal IndexAdapter stub for unit testing IndexManager dispatch."""

    def __init__(self) -> None:
        from unittest.mock import MagicMock

        self.create_vertex_type = MagicMock()
        self.create_edge_type = MagicMock()
        self.create_range_index = MagicMock()
        self.drop_range_index = MagicMock()
        self.create_fulltext_index = MagicMock()
        self.drop_fulltext_index = MagicMock()
        self.create_vector_index = MagicMock()
        self.drop_vector_index = MagicMock()
        self.create_constraint = MagicMock()
        self.drop_constraint = MagicMock()
        self.fulltext_index_is_additive = False
        self._existing: set[IndexSpec] = set()

    def get_existing_specs(self) -> set[IndexSpec]:
        return self._existing


# ---------------------------------------------------------------------------
# extract_declared_specs — unit tests
# ---------------------------------------------------------------------------


def test_extract_range_index() -> None:
    class RangeNode(Node, labels=["RangeNode"]):
        id: str = Field()
        score: int = Field(index=True)

    specs = extract_declared_specs(RangeNode)
    assert IndexSpec(label="RangeNode", property="score", index_type="RANGE") in specs


def test_extract_unique_constraint() -> None:
    class UniqueNode(Node, labels=["UniqueNode"]):
        id: str = Field()
        code: str = Field(unique=True)

    specs = extract_declared_specs(UniqueNode)
    assert IndexSpec(label="UniqueNode", property="code", index_type="UNIQUE") in specs
    assert (
        IndexSpec(label="UniqueNode", property="code", index_type="RANGE") not in specs
    )


def test_extract_fulltext_index() -> None:
    class FTNode(Node, labels=["FTNode"]):
        id: str = Field()
        bio: str = Field(index_type="FULLTEXT")

    specs = extract_declared_specs(FTNode)
    assert IndexSpec(label="FTNode", property="bio", index_type="FULLTEXT") in specs


def test_extract_unique_does_not_add_range() -> None:
    class BothNode(Node, labels=["BothNode"]):
        id: str = Field()
        code: str = Field(unique=True, index=True)

    specs = extract_declared_specs(BothNode)
    assert IndexSpec(label="BothNode", property="code", index_type="UNIQUE") in specs
    assert IndexSpec(label="BothNode", property="code", index_type="RANGE") not in specs


def test_extract_unique_takes_priority_over_index_type() -> None:
    # A field declaring both unique and a fulltext index must emit only UNIQUE;
    # the documented priority is unique > index > index_type (B19 regression).
    class UniqueFulltextNode(Node, labels=["UniqueFulltextNode"]):
        id: str = Field()
        title: str = Field(unique=True, index_type="FULLTEXT")

    specs = extract_declared_specs(UniqueFulltextNode)
    assert (
        IndexSpec(label="UniqueFulltextNode", property="title", index_type="UNIQUE")
        in specs
    )
    assert (
        IndexSpec(label="UniqueFulltextNode", property="title", index_type="FULLTEXT")
        not in specs
    )


def test_extract_skips_relationship_fields() -> None:
    class RelEdge(Edge, type="REL_EDGE"):
        weight: float = Field()

    class RelNode(Node, labels=["RelNode"]):
        id: str = Field()
        friend: str = Relation(
            relationship="KNOWS", direction="OUTGOING", target="RelNode"
        )

    specs = extract_declared_specs(RelNode)
    prop_names = {s.property for s in specs}
    assert "friend" not in prop_names


def test_extract_no_indexes_returns_empty_set() -> None:
    specs = extract_declared_specs(SchemaNodeNoIndexes)
    assert specs == set()


def test_extract_uses_primary_label() -> None:
    specs = extract_declared_specs(SchemaLocationNode)
    labels = {s.label for s in specs}
    assert labels == {"SchemaLocation"}


def test_extract_combined_indexes() -> None:
    specs = extract_declared_specs(SchemaPersonNode)
    assert IndexSpec("SchemaPerson", "email", "UNIQUE") in specs
    assert IndexSpec("SchemaPerson", "email", "RANGE") not in specs
    assert IndexSpec("SchemaPerson", "age", "RANGE") in specs
    assert IndexSpec("SchemaPerson", "bio", "FULLTEXT") in specs
    assert not any(s.property == "name" for s in specs)


def test_extract_inherits_parent_fields() -> None:
    class ParentNode(Node, labels=["ParentNode"]):
        id: str = Field()
        code: str = Field(unique=True)

    class ChildNode(
        ParentNode, labels=["ParentNode", "ChildNode"], primary_label="ParentNode"
    ):
        extra: str = Field(index=True)

    specs = extract_declared_specs(ChildNode)
    assert IndexSpec("ParentNode", "code", "UNIQUE") in specs
    assert IndexSpec("ParentNode", "extra", "RANGE") in specs


# ---------------------------------------------------------------------------
# IndexManager with generic IndexAdapter (non-FalkorDB path)
# ---------------------------------------------------------------------------


class TestIndexManagerWithGenericAdapter:
    def _make_manager(self) -> tuple[IndexManager, _MockAdapter]:
        adapter = _MockAdapter()
        manager = IndexManager(adapter)
        return manager, adapter

    def test_auto_detection_wraps_falkordb_handle(self) -> None:
        from unittest.mock import MagicMock

        from runic.migrate.adapters.falkordb import FalkorDBIndexAdapter

        fake_graph = MagicMock()
        fake_graph.create_node_range_index = MagicMock()
        manager = IndexManager(fake_graph)
        assert isinstance(manager._adapter, FalkorDBIndexAdapter)  # noqa: SLF001

    def test_generic_adapter_not_wrapped(self) -> None:
        adapter = _MockAdapter()
        manager = IndexManager(adapter)
        assert manager._adapter is adapter  # noqa: SLF001

    def test_create_range_index_dispatched(self) -> None:
        class RangeEntity(Node, labels=["RangeEnt"]):
            id: str = Field()
            score: int = Field(index=True)

        manager, adapter = self._make_manager()
        manager.create_indexes(RangeEntity)
        adapter.create_range_index.assert_called_once_with("RangeEnt", "score")

    def test_create_unique_dispatched(self) -> None:
        class UniqueEntity(Node, labels=["UniqueEnt"]):
            id: str = Field()
            code: str = Field(unique=True)

        manager, adapter = self._make_manager()
        manager.create_indexes(UniqueEntity)
        adapter.create_constraint.assert_called_once_with(
            "UNIQUE", "NODE", "UniqueEnt", ["code"]
        )

    def test_fulltext_batched_by_label(self) -> None:
        class FTEntity(Node, labels=["FTEnt"]):
            id: str = Field()
            title: str = Field(index_type="FULLTEXT")
            body: str = Field(index_type="FULLTEXT")

        manager, adapter = self._make_manager()
        manager.create_indexes(FTEntity)
        assert adapter.create_fulltext_index.call_count == 1
        call_args = adapter.create_fulltext_index.call_args
        assert call_args[0][0] == "FTEnt"
        props_passed = set(call_args[0][1:])
        assert props_passed == {"title", "body"}

    def test_fulltext_skipped_when_already_existing(self) -> None:
        class FTEntity2(Node, labels=["FTEnt2"]):
            id: str = Field()
            bio: str = Field(index_type="FULLTEXT")

        manager, adapter = self._make_manager()
        adapter._existing = {IndexSpec("FTEnt2", "bio", "FULLTEXT")}
        manager.create_indexes(FTEntity2)
        adapter.create_fulltext_index.assert_not_called()

    def test_fulltext_additive_adapter_gets_only_missing_props(self) -> None:
        class FTAdditive(Node, labels=["FTAdditive"]):
            id: str = Field()
            title: str = Field(index_type="FULLTEXT")
            body: str = Field(index_type="FULLTEXT")

        manager, adapter = self._make_manager()
        adapter.fulltext_index_is_additive = True
        adapter._existing = {IndexSpec("FTAdditive", "title", "FULLTEXT")}
        manager.create_indexes(FTAdditive)
        adapter.create_fulltext_index.assert_called_once_with("FTAdditive", "body")

    def test_fulltext_whole_index_adapter_gets_every_prop(self) -> None:
        class FTWhole(Node, labels=["FTWhole"]):
            id: str = Field()
            title: str = Field(index_type="FULLTEXT")
            body: str = Field(index_type="FULLTEXT")

        manager, adapter = self._make_manager()
        adapter._existing = {IndexSpec("FTWhole", "title", "FULLTEXT")}
        manager.create_indexes(FTWhole)
        adapter.create_fulltext_index.assert_called_once_with(
            "FTWhole", "body", "title"
        )

    @pytest.mark.parametrize(
        ("adapter_cls", "additive"),
        [
            (FalkorDBAdapter, True),
            (FalkorDBIndexAdapter, True),
            (Neo4jAdapter, False),
            (MemgraphAdapter, False),
            (ArcadeDBAdapter, False),
            (RelateDBAdapter, False),
            (AGEAdapter, False),
        ],
    )
    def test_only_falkordb_extends_a_fulltext_index(
        self, adapter_cls: type, additive: bool
    ) -> None:
        assert getattr(adapter_cls, "fulltext_index_is_additive", False) is additive

    def test_range_skipped_when_already_existing(self) -> None:
        class RangeExist(Node, labels=["RangeExist"]):
            id: str = Field()
            val: int = Field(index=True)

        manager, adapter = self._make_manager()
        adapter._existing = {IndexSpec("RangeExist", "val", "RANGE")}
        manager.create_indexes(RangeExist)
        adapter.create_range_index.assert_not_called()

    def test_no_indexes_is_noop(self) -> None:
        class NoIdxEnt(Node, labels=["NoIdxEnt"]):
            id: str = Field()
            value: str = Field()

        manager, adapter = self._make_manager()
        manager.create_indexes(NoIdxEnt)
        adapter.create_range_index.assert_not_called()
        adapter.create_fulltext_index.assert_not_called()
        adapter.create_constraint.assert_not_called()

    def test_create_spec_range(self) -> None:
        manager, adapter = self._make_manager()
        manager.create_spec(IndexSpec("Foo", "bar", "RANGE"))
        adapter.create_range_index.assert_called_once_with("Foo", "bar")

    def test_create_spec_unique(self) -> None:
        manager, adapter = self._make_manager()
        manager.create_spec(IndexSpec("Foo", "bar", "UNIQUE"))
        adapter.create_constraint.assert_called_once_with(
            "UNIQUE", "NODE", "Foo", ["bar"]
        )

    def test_create_spec_vector(self) -> None:
        manager, adapter = self._make_manager()
        manager.create_spec(IndexSpec("Foo", "vec", "VECTOR"))
        adapter.create_vector_index.assert_called_once_with("Foo", "vec", 0, "cosine")

    def test_drop_spec_range(self) -> None:
        manager, adapter = self._make_manager()
        manager.drop_spec(IndexSpec("Foo", "bar", "RANGE"))
        adapter.drop_range_index.assert_called_once_with("Foo", "bar")

    def test_drop_spec_unique(self) -> None:
        manager, adapter = self._make_manager()
        manager.drop_spec(IndexSpec("Foo", "bar", "UNIQUE"))
        adapter.drop_constraint.assert_called_once_with(
            "UNIQUE", "NODE", "Foo", ["bar"]
        )

    def test_ensure_indexes_delegates_to_create_indexes(self) -> None:
        class EnsureEnt(Node, labels=["EnsureEnt"]):
            id: str = Field()
            tag: str = Field(index=True)

        manager, adapter = self._make_manager()
        manager.ensure_indexes(EnsureEnt)
        adapter.create_range_index.assert_called_once_with("EnsureEnt", "tag")

    def test_create_indexes_calls_create_vertex_type_for_node(self) -> None:
        class VertexNode(Node, labels=["VertexNode"]):
            id: str = Field()
            score: int = Field(index=True)

        manager, adapter = self._make_manager()
        manager.create_indexes(VertexNode)
        adapter.create_vertex_type.assert_called_once_with("VertexNode")

    def test_create_indexes_calls_create_edge_type_for_edge(self) -> None:
        class KnowsEdge(Edge, type="KNOWS"):
            weight: float = Field()

        manager, adapter = self._make_manager()
        manager.create_indexes(KnowsEdge)
        adapter.create_edge_type.assert_called_once_with("KNOWS")

    def test_vertex_type_called_before_index_ddl(self) -> None:
        from unittest.mock import MagicMock

        class OrderedNode(Node, labels=["OrderedNode"]):
            id: str = Field()
            val: int = Field(index=True)

        parent = MagicMock()
        adapter = _MockAdapter()
        parent.attach_mock(adapter.create_vertex_type, "create_vertex_type")
        parent.attach_mock(adapter.create_range_index, "create_range_index")

        manager = IndexManager(adapter)
        manager.create_indexes(OrderedNode)

        calls = [c[0] for c in parent.mock_calls]
        assert calls.index("create_vertex_type") < calls.index("create_range_index")
