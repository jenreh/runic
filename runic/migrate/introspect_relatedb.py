"""Schema introspection for RelateDB, from its two ``SHOW`` statements."""

from __future__ import annotations

import logging
from typing import Any, Literal, Protocol

from runic.migrate.introspect import (
    ConstraintSpec,
    IndexSpec,
    LiveSchema,
    SchemaSnapshot,
)
from runic.migrate.manifest import (
    CONSTRAINT_KINDS,
    Constraint,
    FulltextIndex,
    RangeIndex,
    TypeConstraint,
    VectorIndex,
)

log = logging.getLogger(__name__)

_VERSION_LABEL = "_RunicMigrateVersion"
_DEFAULT_ANALYZER = "standard-no-stop-words"
_DEFAULT_QUANTIZATION = "BINARY"

CONSTRAINT_TYPES: dict[
    str,
    tuple[
        Literal["UNIQUE", "MANDATORY", "KEY", "TYPE"],
        Literal["NODE", "RELATIONSHIP"],
    ],
] = {
    "NODE_PROPERTY_UNIQUENESS": ("UNIQUE", "NODE"),
    "RELATIONSHIP_PROPERTY_UNIQUENESS": ("UNIQUE", "RELATIONSHIP"),
    "NODE_PROPERTY_EXISTENCE": ("MANDATORY", "NODE"),
    "RELATIONSHIP_PROPERTY_EXISTENCE": ("MANDATORY", "RELATIONSHIP"),
    "NODE_KEY": ("KEY", "NODE"),
    "RELATIONSHIP_KEY": ("KEY", "RELATIONSHIP"),
    "NODE_PROPERTY_TYPE": ("TYPE", "NODE"),
    "RELATIONSHIP_PROPERTY_TYPE": ("TYPE", "RELATIONSHIP"),
}


class _QueryRunner(Protocol):
    def run_ro_query(self, query: str) -> Any: ...


def show_indexes(adapter: _QueryRunner) -> list[dict[str, Any]]:
    """Return the live indexes as column-keyed rows."""
    return _rows(adapter, "SHOW INDEXES YIELD *")


def show_constraints(adapter: _QueryRunner) -> list[dict[str, Any]]:
    """Return the live constraints as column-keyed rows."""
    return _rows(adapter, "SHOW CONSTRAINTS YIELD *")


def _rows(adapter: _QueryRunner, query: str) -> list[dict[str, Any]]:
    result = adapter.run_ro_query(query)
    return [dict(zip(result.columns, row, strict=True)) for row in result.rows]


def introspect_schema(adapter: _QueryRunner) -> SchemaSnapshot:
    """Snapshot every index and constraint runic can recreate.

    Indexes owned by a constraint, the lookup indexes and the migration version
    label are left out.  Anything runic cannot represent is skipped with a
    warning naming it.
    """
    snapshot = SchemaSnapshot(
        indexes=_index_specs(show_indexes(adapter)),
        constraints=_constraint_specs(show_constraints(adapter)),
    )
    log.debug(
        "schema snapshot: %d indexes, %d constraints",
        len(snapshot.indexes),
        len(snapshot.constraints),
    )
    return snapshot


def _index_specs(rows: list[dict[str, Any]]) -> list[IndexSpec]:
    specs: list[IndexSpec] = []
    fulltext_targets: set[tuple[str, str]] = set()
    # An index under runic's own name wins where a label has several.
    for row in sorted(rows, key=lambda r: (_has_foreign_name(r), r["name"])):
        labels = row["labelsOrTypes"] or []
        if (
            row["type"] == "LOOKUP"
            or row["owningConstraint"] is not None
            or _VERSION_LABEL in labels
        ):
            continue
        reason = _unrepresentable(row, labels)
        if reason is None and row["type"] == "FULLTEXT":
            target = (row["entityType"], labels[0])
            if target in fulltext_targets:
                reason = "runic keeps one fulltext index per label"
            fulltext_targets.add(target)
        if reason is not None:
            log.warning("skipping index %r: %s", row["name"], reason)
            continue
        specs.append(
            IndexSpec(
                label=labels[0],
                properties=_indexed_properties(row),
                index_type=row["type"],
                entity_type=row["entityType"],
                options=_vector_options(row) if row["type"] == "VECTOR" else None,
                complete=True,
            )
        )
    return sorted(
        specs,
        key=lambda s: (s.index_type, s.entity_type, s.label, s.properties),
    )


def _has_foreign_name(row: dict[str, Any]) -> bool:
    labels = row["labelsOrTypes"] or [""]
    suffix = "_rel" if row["entityType"] == "RELATIONSHIP" else ""
    return row["name"] != f"{labels[0]}{suffix}"


def _unrepresentable(row: dict[str, Any], labels: list[str]) -> str | None:
    """Say why runic cannot recreate the index in *row*, or ``None`` if it can."""
    config = (row["options"] or {}).get("indexConfig", {})
    if row["type"] not in ("RANGE", "FULLTEXT", "VECTOR"):
        return f"{row['type']} indexes are not supported"
    if len(labels) != 1:
        return f"it covers several labels {labels}"
    if row["type"] == "RANGE" and len(row["properties"]) != 1:
        return "composite range indexes are not supported"
    if row["type"] == "VECTOR" and not config.get("vector.dimensions"):
        return "it declares no dimension"
    analyzer = config.get("fulltext.analyzer", _DEFAULT_ANALYZER)
    quantization = config.get("vector.quantization.type", _DEFAULT_QUANTIZATION)
    if analyzer != _DEFAULT_ANALYZER or quantization != _DEFAULT_QUANTIZATION:
        log.warning(
            "index %r: analyzer and quantization settings are not preserved",
            row["name"],
        )
    return None


def _indexed_properties(row: dict[str, Any]) -> list[str]:
    properties = list(row["properties"])
    # A vector index lists its filter properties after the indexed one.
    return properties[:1] if row["type"] == "VECTOR" else properties


def _vector_options(row: dict[str, Any]) -> dict[str, Any]:
    config = row["options"]["indexConfig"]
    options: dict[str, Any] = {
        "dimension": int(config["vector.dimensions"]),
        "similarityFunction": str(
            config.get("vector.similarity_function", "cosine")
        ).lower(),
        "filterProperties": list(row["properties"][1:]),
    }
    if "vector.hnsw.m" in config:
        options["M"] = int(config["vector.hnsw.m"])
    if "vector.hnsw.ef_construction" in config:
        options["efConstruction"] = int(config["vector.hnsw.ef_construction"])
    return options


def _constraint_specs(rows: list[dict[str, Any]]) -> list[ConstraintSpec]:
    specs: list[ConstraintSpec] = []
    for row in sorted(rows, key=lambda r: r["name"]):
        labels = row["labelsOrTypes"] or []
        if _VERSION_LABEL in labels:
            continue
        if row["classification"] == "dependent":
            log.warning(
                "skipping constraint %r: it belongs to a graph type", row["name"]
            )
            continue
        known = CONSTRAINT_TYPES.get(row["type"])
        if known is None or len(labels) != 1:
            log.warning(
                "skipping constraint %r: %s is not supported", row["name"], row["type"]
            )
            continue
        kind, entity = known
        specs.append(
            ConstraintSpec(
                kind=kind,
                label=labels[0],
                properties=list(row["properties"]),
                entity_type=entity,
                property_type=row["propertyType"] if kind == "TYPE" else None,
            )
        )
    return sorted(specs, key=lambda s: (s.kind, s.entity_type, s.label, s.properties))


def read_live_schema(adapter: _QueryRunner) -> LiveSchema:
    """Return the live schema in manifest terms, for autogenerate and check."""
    snapshot = introspect_schema(adapter)
    live = LiveSchema(
        range_indexes=[], fulltext_indexes=[], vector_indexes=[], constraints=[]
    )
    for spec in snapshot.indexes:
        rel = spec.entity_type == "RELATIONSHIP"
        if spec.index_type == "RANGE":
            live.range_indexes.append(
                RangeIndex(label=spec.label, prop=spec.properties[0], rel=rel)
            )
        elif spec.index_type == "FULLTEXT":
            live.fulltext_indexes.append(
                FulltextIndex(label=spec.label, props=spec.properties, rel=rel)
            )
        else:
            options = spec.options or {}
            live.vector_indexes.append(
                VectorIndex(
                    label=spec.label,
                    prop=spec.properties[0],
                    dimension=options["dimension"],
                    similarity=options["similarityFunction"],
                    m=options.get("M", 16),
                    ef_construction=options.get("efConstruction", 200),
                    rel=rel,
                    filter_props=options["filterProperties"],
                )
            )
    live.constraints.extend(_manifest_constraint(spec) for spec in snapshot.constraints)
    return live


def _manifest_constraint(spec: ConstraintSpec) -> Constraint:
    if spec.kind == "TYPE":
        return TypeConstraint(
            spec.entity_type, spec.label, spec.properties, spec.property_type or ""
        )
    cls = CONSTRAINT_KINDS[spec.kind]
    return cls(spec.entity_type, spec.label, spec.properties)  # ty: ignore[missing-argument]
