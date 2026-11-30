"""A recording stand-in for the Bolt driver behind ``RelateDBAdapter``."""

from __future__ import annotations

from typing import Any

from runic.migrate.adapters.relatedb import RelateDBAdapter
from runic.ogm.driver.bolt import BoltResult

INDEX_COLUMNS = (
    "name",
    "type",
    "entityType",
    "labelsOrTypes",
    "properties",
    "options",
    "owningConstraint",
    "state",
)
CONSTRAINT_COLUMNS = (
    "name",
    "type",
    "entityType",
    "labelsOrTypes",
    "properties",
    "propertyType",
    "classification",
)


def index_row(
    name: str,
    type_: str,
    labels: list[str] | None,
    properties: list[str] | None,
    *,
    entity: str = "NODE",
    config: dict[str, Any] | None = None,
    owner: str | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "type": type_,
        "entityType": entity,
        "labelsOrTypes": labels,
        "properties": properties,
        "options": {"indexConfig": config or {}},
        "owningConstraint": owner,
        "state": "ONLINE",
    }


def vector_config(dimension: int = 3, similarity: str = "COSINE") -> dict[str, Any]:
    return {
        "vector.dimensions": dimension,
        "vector.similarity_function": similarity,
        "vector.hnsw.m": 16,
        "vector.hnsw.ef_construction": 100,
        "vector.quantization.type": "BINARY",
    }


def constraint_row(
    name: str,
    type_: str,
    label: str,
    properties: list[str],
    *,
    entity: str = "NODE",
    property_type: str | None = None,
    classification: str = "independent",
) -> dict[str, Any]:
    return {
        "name": name,
        "type": type_,
        "entityType": entity,
        "labelsOrTypes": [label],
        "properties": properties,
        "propertyType": property_type,
        "classification": classification,
    }


class FakeDriver:
    """Answers the two ``SHOW`` statements and records everything executed."""

    def __init__(
        self,
        indexes: list[dict[str, Any]] | None = None,
        constraints: list[dict[str, Any]] | None = None,
    ) -> None:
        self.indexes = indexes or []
        self.constraints = constraints or []
        self.statements: list[str] = []

    def execute(self, cypher: str, params: dict[str, Any]) -> BoltResult:  # noqa: ARG002
        if cypher.startswith("SHOW INDEXES"):
            return _result(INDEX_COLUMNS, self.indexes)
        if cypher.startswith("SHOW CONSTRAINTS"):
            return _result(CONSTRAINT_COLUMNS, self.constraints)
        self.statements.append(cypher)
        return BoltResult([], [])


def _result(columns: tuple[str, ...], rows: list[dict[str, Any]]) -> BoltResult:
    return BoltResult([[row[c] for c in columns] for row in rows], list(columns))


def make_adapter(
    indexes: list[dict[str, Any]] | None = None,
    constraints: list[dict[str, Any]] | None = None,
) -> tuple[RelateDBAdapter, FakeDriver]:
    driver = FakeDriver(indexes, constraints)
    return RelateDBAdapter(driver, "neo4j"), driver  # ty: ignore[invalid-argument-type]
