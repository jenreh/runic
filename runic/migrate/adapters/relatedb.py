"""RelateDB migration adapter (Bolt protocol, ``neo4j`` Python driver)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from runic.cypher import escape_identifier
from runic.migrate.adapters.neo4j import Neo4jAdapter
from runic.migrate.introspect import LiveSchema, SchemaSnapshot
from runic.migrate.introspect_relatedb import (
    CONSTRAINT_TYPES,
    introspect_schema,
    read_live_schema,
    show_constraints,
    show_indexes,
)
from runic.migrate.property_types import normalize_property_type
from runic.ogm.driver.relatedb import create_relatedb_driver
from runic.ogm.schema.index_manager import IndexSpec

log = logging.getLogger(__name__)

_MAX_DIMENSION = 4096
_SIMILARITIES = ("cosine", "euclidean")
# One statement deleting everything slows down superlinearly with graph size and
# has to fit RelateDB's commit limit.
_DELETE_BATCH = 10_000
_ENTITIES = ("NODE", "RELATIONSHIP")
_CONSTRAINT_SUFFIX = {
    "UNIQUE": "unique",
    "MANDATORY": "exists",
    "KEY": "key",
    "TYPE": "type",
}


class RelateDBAdapter(Neo4jAdapter):
    """Migration adapter for RelateDB.

    Index names follow the Neo4j convention that
    :class:`~runic.ogm.driver.relatedb.RelateDBDialect` searches by:

    - **Fulltext** = ``{label}``; **Vector** = ``{label}_{prop}``
    - **Range** = ``{label}_{prop}``
    - **Constraints** = ``{label}_{props}_{unique|exists|key|type}``, composite
      properties joined with ``__``

    Relationship indexes and constraints carry an extra ``_rel`` so that a
    relationship type and a node label of the same name cannot collide.

    Dropping looks the live name up first, so an index or constraint created by
    hand under another name is dropped too.

    RelateDB serves one namespace, so :meth:`fork` raises: there is nowhere to
    run ``runic test`` apart from the real data.
    """

    _backend_name = "RelateDB"

    schema_features = frozenset(
        {
            "constraint:KEY",
            "constraint:TYPE",
            "property_type",
            "rel_fulltext_index",
            "rel_vector_index",
            "vector_filter_props",
        }
    )

    @classmethod
    def from_params(  # ty: ignore[incompatible-method-override]
        cls,
        database: str = "neo4j",
        *,
        host: str = "localhost",
        port: int = 7687,
        username: str = "relate",
        password: str = "",  # noqa: S107
        encrypted: bool = False,
    ) -> RelateDBAdapter:
        driver = create_relatedb_driver(
            host, port, username, password, database, encrypted=encrypted
        )
        return cls(driver, database)

    def fork(self, graph_name: str) -> RelateDBAdapter:
        msg = (
            f"RelateDB serves a single namespace, so no separate graph "
            f"{graph_name!r} can be created. Test migrations against a second, "
            "disposable RelateDB server instead."
        )
        raise NotImplementedError(msg)

    def delete_graph(self) -> None:
        log.warning(
            "RelateDB delete_graph: dropping all nodes and relationships in %r",
            self.name,
        )
        statement = (
            f"MATCH (n) WITH n LIMIT {_DELETE_BATCH} DETACH DELETE n "
            "RETURN count(*) AS deleted"
        )
        while True:
            result = self.run_query(statement)
            if not result.rows or not result.rows[0][0]:
                return

    # ------------------------------------------------------------------
    # DDL — indexes
    # ------------------------------------------------------------------

    def create_range_index(self, label: str, prop: str, *, rel: bool = False) -> None:
        self._execute_ddl(
            f"CREATE INDEX {_index_name(rel, label, prop)} IF NOT EXISTS "
            f"FOR {_pattern(label, rel)} ON ({_ref(prop)})"
        )

    def drop_range_index(self, label: str, prop: str, *, rel: bool = False) -> None:
        self._drop_index(
            "RANGE",
            label,
            rel,
            lambda props: props == [prop],
            _index_name(rel, label, prop),
        )

    def create_fulltext_index(
        self,
        label: str,
        *props: str,
        language: str | None = None,
        stopwords: list[str] | None = None,
        rel: bool = False,
    ) -> None:
        if not props:
            msg = f"a fulltext index on {label!r} needs at least one property"
            raise ValueError(msg)
        if language or stopwords:
            log.warning(
                "RelateDB fulltext index on %s: language and stopwords are ignored",
                label,
            )
        refs = ", ".join(_ref(p) for p in props)
        self._execute_ddl(
            f"CREATE FULLTEXT INDEX {_index_name(rel, label)} IF NOT EXISTS "
            f"FOR {_pattern(label, rel)} ON EACH [{refs}]"
        )

    def drop_fulltext_index(self, label: str, *props: str, rel: bool = False) -> None:
        self._drop_index(
            "FULLTEXT",
            label,
            rel,
            lambda live: not props or set(live) == set(props),
            _index_name(rel, label),
        )

    def create_vector_index(
        self,
        label: str,
        prop: str,
        dimension: int,
        similarity: str,
        *,
        m: int = 16,
        ef_construction: int = 200,
        ef_runtime: int = 10,  # noqa: ARG002
        rel: bool = False,
        filter_props: list[str] | None = None,
    ) -> None:
        if dimension == 0:
            log.warning(
                "RelateDB create_vector_index: dimension=0 for %s.%s — "
                "pre-create the index with the correct dimension via Cypher DDL.",
                label,
                prop,
            )
            return
        if not 0 < dimension <= _MAX_DIMENSION:
            msg = f"vector dimension must be 1 to {_MAX_DIMENSION}, got {dimension}"
            raise ValueError(msg)
        if similarity.lower() not in _SIMILARITIES:
            msg = (
                f"vector similarity must be one of {_SIMILARITIES}, got {similarity!r}"
            )
            raise ValueError(msg)
        filters = ""
        if filter_props:
            filters = f"WITH [{', '.join(_ref(p) for p in filter_props)}] "
        self._execute_ddl(
            f"CREATE VECTOR INDEX {_index_name(rel, label, prop)} IF NOT EXISTS "
            f"FOR {_pattern(label, rel)} ON ({_ref(prop)}) {filters}"
            "OPTIONS {indexConfig: {"
            f"`vector.dimensions`: {int(dimension)}, "
            f"`vector.similarity_function`: '{similarity.lower()}', "
            f"`vector.hnsw.m`: {int(m)}, "
            f"`vector.hnsw.ef_construction`: {int(ef_construction)}}}}}"
        )

    def drop_vector_index(self, label: str, prop: str, *, rel: bool = False) -> None:
        # Properties after the first are filter properties.
        self._drop_index(
            "VECTOR",
            label,
            rel,
            lambda props: props[:1] == [prop],
            _index_name(rel, label, prop),
        )

    def _drop_index(
        self,
        index_type: str,
        label: str,
        rel: bool,
        matches: Callable[[list[str]], bool],
        fallback: str,
    ) -> None:
        names = [
            escape_identifier(row["name"])
            for row in show_indexes(self)
            if row["type"] == index_type
            and row["entityType"] == _entity(rel)
            and row["labelsOrTypes"] == [label]
            and row["owningConstraint"] is None
            and matches(row["properties"])
        ]
        for name in names or [fallback]:
            self._execute_ddl(f"DROP INDEX {name} IF EXISTS")

    # ------------------------------------------------------------------
    # DDL — constraints
    # ------------------------------------------------------------------

    def create_constraint(
        self,
        kind: str,
        entity: str,
        label: str,
        props: list[str],
        *,
        property_type: str | None = None,
    ) -> None:
        _check_constraint(kind, entity, label, props)
        if kind == "TYPE":
            if property_type is None:
                msg = "a TYPE constraint needs property_type"
                raise ValueError(msg)
            requirement = f"IS :: {normalize_property_type(property_type)}"
        elif property_type is not None:
            msg = f"property_type applies to TYPE constraints only, not {kind}"
            raise ValueError(msg)
        else:
            requirement = {
                "UNIQUE": "IS UNIQUE",
                "MANDATORY": "IS NOT NULL",
                "KEY": "IS KEY",
            }[kind]
        target = ", ".join(_ref(p) for p in props)
        if len(props) > 1:
            target = f"({target})"
        rel = entity == "RELATIONSHIP"
        self._execute_ddl(
            f"CREATE CONSTRAINT {_constraint_name(kind, rel, label, props)} "
            f"IF NOT EXISTS FOR {_pattern(label, rel)} "
            f"REQUIRE {target} {requirement}"
        )

    def drop_constraint(
        self,
        kind: str,
        entity: str,
        label: str,
        props: list[str],
        *,
        property_type: str | None = None,  # noqa: ARG002
    ) -> None:
        _check_constraint(kind, entity, label, props)
        names = [
            escape_identifier(row["name"])
            for row in show_constraints(self)
            if CONSTRAINT_TYPES.get(row["type"]) == (kind, entity)
            and row["labelsOrTypes"] == [label]
            and row["properties"] == list(props)
            and row["classification"] != "dependent"
        ]
        fallback = _constraint_name(kind, entity == "RELATIONSHIP", label, props)
        for name in names or [fallback]:
            self._execute_ddl(f"DROP CONSTRAINT {name} IF EXISTS")

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    def read_live_schema(self) -> LiveSchema:
        return read_live_schema(self)

    def introspect_schema(self) -> SchemaSnapshot:
        return introspect_schema(self)

    def get_existing_specs(self) -> set[IndexSpec]:
        # Errors propagate: empty specs would read as "every index is missing".
        specs: set[IndexSpec] = set()
        for row in show_indexes(self):
            if (
                row["state"] != "ONLINE"
                or row["entityType"] != "NODE"
                or row["type"] not in ("RANGE", "FULLTEXT", "VECTOR")
                or row["owningConstraint"] is not None
                or not row["labelsOrTypes"]
            ):
                continue
            props = row["properties"]
            if row["type"] == "VECTOR":
                props = props[:1]
            specs.update(
                IndexSpec(row["labelsOrTypes"][0], prop, row["type"]) for prop in props
            )
        for row in show_constraints(self):
            # A composite constraint does not make any one property unique.
            if (
                row["type"] == "NODE_PROPERTY_UNIQUENESS"
                and len(row["properties"]) == 1
            ):
                specs.add(
                    IndexSpec(row["labelsOrTypes"][0], row["properties"][0], "UNIQUE")
                )
        return specs


def _entity(rel: bool) -> str:
    return "RELATIONSHIP" if rel else "NODE"


def _pattern(label: str, rel: bool) -> str:
    name = escape_identifier(label)
    return f"()-[n:{name}]-()" if rel else f"(n:{name})"


def _ref(prop: str) -> str:
    return f"n.{escape_identifier(prop)}"


def _index_name(rel: bool, *parts: str) -> str:
    return escape_identifier("_".join([*parts, "rel"] if rel else parts))


def _constraint_name(kind: str, rel: bool, label: str, props: list[str]) -> str:
    parts = [label, "__".join(props), *(["rel"] if rel else [])]
    return escape_identifier("_".join([*parts, _CONSTRAINT_SUFFIX[kind]]))


def _check_constraint(kind: str, entity: str, label: str, props: list[Any]) -> None:
    if kind not in _CONSTRAINT_SUFFIX:
        msg = f"constraint kind must be one of {tuple(_CONSTRAINT_SUFFIX)}: {kind!r}"
        raise ValueError(msg)
    if entity not in _ENTITIES:
        msg = f"constraint entity must be one of {_ENTITIES}: {entity!r}"
        raise ValueError(msg)
    if not props:
        msg = f"a constraint on {label!r} needs at least one property"
        raise ValueError(msg)
    if kind == "TYPE" and len(props) != 1:
        msg = "a TYPE constraint covers exactly one property"
        raise ValueError(msg)
