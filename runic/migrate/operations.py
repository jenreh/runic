from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from runic.ogm.operations import DataOperations

if TYPE_CHECKING:
    from runic.migrate.adapters import GraphAdapter

log = logging.getLogger(__name__)


def _describe(options: dict[str, Any]) -> str:
    """Render the non-default *options* of a DDL call for the preview log."""
    return "".join(f" {name}={value}" for name, value in options.items())


class GraphOperations(DataOperations):
    """Migration-script API: data manipulation + DDL, both with preview mode.

    Extends :class:`~runic.ogm.operations.DataOperations` with DDL operations
    (indexes, constraints, snapshots) that delegate to the underlying adapter.

    Migration scripts receive this object as their ``ops`` argument::

        def upgrade(ops: GraphOperations) -> None:
            ops.create_range_index("Person", "email")
            ops.rename_property("Person", "fname", "first_name")
    """

    def __init__(self, adapter: GraphAdapter, preview: bool = False) -> None:
        super().__init__(adapter, preview=preview)
        self._adapter = adapter

    def _require_features(self, options: dict[str, str]) -> None:
        """Refuse an option the adapter cannot honour, in preview mode too.

        *options* maps an adapter ``schema_features`` name to the caller's
        spelling of what needs it.
        """
        supported = getattr(self._adapter, "schema_features", frozenset())
        for feature, option in options.items():
            if feature not in supported:
                msg = f"{type(self._adapter).__name__} does not support {option}."
                raise NotImplementedError(msg)

    def _guard(self, preview_msg: str) -> bool:
        if self._preview:
            self._log_preview(preview_msg)
            return True
        return False

    # ------------------------------------------------------------------
    # Schema DDL — range indexes
    # ------------------------------------------------------------------

    def create_range_index(self, label: str, prop: str, *, rel: bool = False) -> None:
        if self._guard(f"CREATE RANGE INDEX: {label}.{prop} rel={rel}"):
            return
        self._adapter.create_range_index(label, prop, rel=rel)

    def drop_range_index(self, label: str, prop: str, *, rel: bool = False) -> None:
        if self._guard(f"DROP RANGE INDEX: {label}.{prop} rel={rel}"):
            return
        self._adapter.drop_range_index(label, prop, rel=rel)

    # ------------------------------------------------------------------
    # Schema DDL — fulltext indexes
    # ------------------------------------------------------------------

    def create_fulltext_index(
        self,
        label: str,
        *props: str,
        language: str | None = None,
        stopwords: list[str] | None = None,
        rel: bool = False,
    ) -> None:
        extra: dict[str, Any] = {"rel": True} if rel else {}
        if rel:
            self._require_features(
                {"rel_fulltext_index": "create_fulltext_index(rel=True)"}
            )
        if self._guard(
            f"CREATE FULLTEXT INDEX: {label} {list(props)} "
            f"language={language} stopwords={stopwords}{_describe(extra)}"
        ):
            return
        self._adapter.create_fulltext_index(
            label, *props, language=language, stopwords=stopwords, **extra
        )

    def drop_fulltext_index(self, label: str, *props: str, rel: bool = False) -> None:
        extra: dict[str, Any] = {"rel": True} if rel else {}
        if rel:
            self._require_features(
                {"rel_fulltext_index": "drop_fulltext_index(rel=True)"}
            )
        if self._guard(f"DROP FULLTEXT INDEX: {label} {list(props)}{_describe(extra)}"):
            return
        self._adapter.drop_fulltext_index(label, *props, **extra)

    # ------------------------------------------------------------------
    # Schema DDL — vector indexes
    # ------------------------------------------------------------------

    def create_vector_index(
        self,
        label: str,
        prop: str,
        dimension: int,
        similarity: str,
        *,
        m: int = 16,
        ef_construction: int = 200,
        ef_runtime: int = 10,
        rel: bool = False,
        filter_props: list[str] | None = None,
    ) -> None:
        extra: dict[str, Any] = {}
        needed: dict[str, str] = {}
        if rel:
            extra["rel"] = True
            needed["rel_vector_index"] = "create_vector_index(rel=True)"
        if filter_props:
            extra["filter_props"] = filter_props
            needed["vector_filter_props"] = "create_vector_index(filter_props=...)"
        self._require_features(needed)
        if self._guard(
            f"CREATE VECTOR INDEX: {label}.{prop} dim={dimension} "
            f"sim={similarity}{_describe(extra)}"
        ):
            return
        self._adapter.create_vector_index(
            label,
            prop,
            dimension,
            similarity,
            m=m,
            ef_construction=ef_construction,
            ef_runtime=ef_runtime,
            **extra,
        )

    def drop_vector_index(self, label: str, prop: str, *, rel: bool = False) -> None:
        extra: dict[str, Any] = {"rel": True} if rel else {}
        if rel:
            self._require_features({"rel_vector_index": "drop_vector_index(rel=True)"})
        if self._guard(f"DROP VECTOR INDEX: {label}.{prop}{_describe(extra)}"):
            return
        self._adapter.drop_vector_index(label, prop, **extra)

    # ------------------------------------------------------------------
    # Schema DDL — constraints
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
        extra = self._constraint_options("create_constraint", kind, property_type)
        if self._guard(
            f"CREATE CONSTRAINT: {kind} {entity} {label} {props}{_describe(extra)}"
        ):
            return
        self._adapter.create_constraint(kind, entity, label, props, **extra)

    def drop_constraint(
        self,
        kind: str,
        entity: str,
        label: str,
        props: list[str],
        *,
        property_type: str | None = None,
    ) -> None:
        extra = self._constraint_options("drop_constraint", kind, property_type)
        if self._guard(
            f"DROP CONSTRAINT: {kind} {entity} {label} {props}{_describe(extra)}"
        ):
            return
        self._adapter.drop_constraint(kind, entity, label, props, **extra)

    def _constraint_options(
        self, method: str, kind: str, property_type: str | None
    ) -> dict[str, Any]:
        needed: dict[str, str] = {}
        extra: dict[str, Any] = {}
        if kind in ("KEY", "TYPE"):
            needed[f"constraint:{kind}"] = f"{method}(kind={kind!r})"
        if property_type is not None:
            extra["property_type"] = property_type
            needed["property_type"] = f"{method}(property_type=...)"
        self._require_features(needed)
        return extra

    # ------------------------------------------------------------------
    # Snapshot / restore
    # ------------------------------------------------------------------

    def snapshot(self, snap_name: str) -> None:
        if self._guard(f"SNAPSHOT: copy {self._adapter.name} → {snap_name}"):
            return
        self._adapter.snapshot(snap_name)

    def restore_snapshot(self, snap_name: str) -> None:
        if self._guard(f"RESTORE SNAPSHOT: {snap_name} → {self._adapter.name}"):
            return
        self._adapter.restore_snapshot(snap_name)
