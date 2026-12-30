"""FalkorDB driver, dialect, and result wrappers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from runic.cypher import UNIVERSAL_RESERVED_VARIABLES, property_ref
from runic.ogm.driver import CypherFeature, yield_as

if TYPE_CHECKING:
    from runic.ogm.core.descriptors import FieldInfo


class FalkorDBNode:
    """Wraps a ``falkordb.Node`` to conform to ``GraphNode``."""

    __slots__ = ("_raw",)

    def __init__(self, raw: Any) -> None:
        self._raw = raw

    @property
    def element_id(self) -> Any:
        return self._raw.id

    @property
    def labels(self) -> list[str]:
        return list(self._raw.labels)

    @property
    def properties(self) -> dict[str, Any]:
        return self._raw.properties


class FalkorDBEdge:
    """Wraps a ``falkordb.Edge`` to conform to ``GraphEdge``."""

    __slots__ = ("_raw",)

    def __init__(self, raw: Any) -> None:
        self._raw = raw

    @property
    def type(self) -> str:
        return self._raw.type

    @property
    def properties(self) -> dict[str, Any]:
        return self._raw.properties


class FalkorDBResult:
    """Wraps a ``falkordb.QueryResult`` to conform to ``GraphResult``."""

    __slots__ = ("_raw",)

    def __init__(self, raw: Any) -> None:
        self._raw = raw

    @property
    def rows(self) -> list[list[Any]]:
        return self._raw.result_set

    @property
    def columns(self) -> list[str]:
        header = getattr(self._raw, "header", None) or []
        cols: list[str] = []
        for col in header:
            if isinstance(col, (list, tuple)) and len(col) >= 2:
                cols.append(str(col[1]))
            else:
                cols.append(str(col))
        return cols


class FalkorDBDialect:
    """Strategy implementation for FalkorDB-specific Cypher generation."""

    reserved_variable_names: frozenset[str] = UNIVERSAL_RESERVED_VARIABLES | {
        "case",
        "distinct",
        "not",
    }
    """The boolean literals, plus the keywords newer engines cannot parse.

    Older engines accept ``case``, ``distinct`` and ``not``; they are refused for
    every version so that a query stays valid across an upgrade.
    """

    unsupported_features: frozenset[str] = frozenset({CypherFeature.UNDIRECTED_MERGE})

    # FalkorDB only supports directed edges; undirected MERGE/CREATE is rejected.
    supports_undirected_merge: bool = False

    def generated_id_where(self, alias: str, param: str) -> str:
        return f"WHERE id({alias}) = toInteger(${param})"

    def generated_ids_where(
        self, alias: str, pks: list[Any]
    ) -> tuple[str, dict[str, Any]]:
        """Cast the batch the same way :meth:`generated_id_where` casts one id.

        ``id()`` yields an integer, so a primary key that arrives as a string
        matches nothing rather than raising — silently returning an empty
        result. The single-id form guards against that with ``toInteger()``;
        without this override the batch form would inherit the uncast default
        and the two would disagree on the same input.
        """
        return f"id({alias}) IN [x IN $__pks | toInteger(x)]", {"__pks": pks}

    def cypher_fn_for_field(self, fi: FieldInfo) -> str | None:
        if fi.field.converter is not None:
            fn = getattr(fi.field.converter, "cypher_fn", None)
            if fn:
                return fn
        if fi.field.interned:
            return "intern"
        return None

    def fulltext_call(self, label: str, alias: str, query_param: str) -> str:
        return (
            f"CALL db.idx.fulltext.queryNodes('{label}', ${query_param}) "
            f"YIELD {yield_as('node', alias)}, score"
        )

    def vector_knn_start(
        self,
        alias: str,
        labels_str: str,
        type_name: str,  # noqa: ARG002
        field_name: str,  # noqa: ARG002
    ) -> str:
        return f"MATCH ({alias}:{labels_str})"

    def vector_knn_score_expr(self, alias: str, field_name: str) -> str:
        ref = property_ref(alias, field_name)
        return f"vecf32({ref}) <-> vecf32($__knn_vec) AS __score"

    def vector_knn_call(
        self, alias: str, label: str, field_name: str, k_ref: str, vec_ref: str
    ) -> str:
        # The index procedure, not a scan: FalkorDB rejects the `<->` operator
        # this dialect used to emit, so every vector_search() was unusable.
        return (
            f"CALL db.idx.vector.queryNodes("
            f"'{label}', '{field_name}', {k_ref}, vecf32({vec_ref})) "
            f"YIELD {yield_as('node', alias)}, score"
        )

    def vector_score_expr(self) -> str:
        # FalkorDB yields a cosine distance already: lower is closer.
        return "score"

    def fulltext_yields_score(self) -> bool:
        return True

    def wrap_node(self, raw: Any) -> FalkorDBNode:
        return FalkorDBNode(raw)

    def wrap_edge(self, raw: Any) -> FalkorDBEdge:
        return FalkorDBEdge(raw)


_DIALECT = FalkorDBDialect()


class FalkorDBDriver:
    """Sync driver wrapping a FalkorDB graph handle."""

    def __init__(self, graph: Any, db: Any = None) -> None:
        self._graph = graph
        self._db = db

    def falkordb_connection(self) -> tuple[Any, Any]:
        """Return (db, graph) for use by the FalkorDB migration adapter."""
        db = self._db if self._db is not None else self._graph.connection
        return db, self._graph

    @property
    def dialect(self) -> FalkorDBDialect:
        return _DIALECT

    def execute(self, cypher: str, params: dict[str, Any]) -> FalkorDBResult:
        return FalkorDBResult(self._graph.query(cypher, params))

    def close(self) -> None:
        pass


class AsyncFalkorDBDriver:
    """Async driver wrapping an async FalkorDB graph handle."""

    def __init__(self, graph: Any) -> None:
        self._graph = graph

    @property
    def dialect(self) -> FalkorDBDialect:
        return _DIALECT

    async def execute(self, cypher: str, params: dict[str, Any]) -> FalkorDBResult:
        return FalkorDBResult(await self._graph.query(cypher, params))

    async def close(self) -> None:
        pass


def create_falkordb_driver(
    host: str,
    port: int,
    graph: str,
    *,
    username: str | None = None,
    password: str | None = None,
) -> FalkorDBDriver:
    """Create a :class:`FalkorDBDriver` from connection parameters.

    Parameters
    ----------
    host:
        FalkorDB host name or IP address.
    port:
        FalkorDB port (default Redis port is 6379).
    graph:
        Name of the graph to select.
    username, password:
        The login, for a server that asks for one.
    """
    from falkordb import FalkorDB

    login = {"username": username, "password": password}
    given = {name: value for name, value in login.items() if value}
    db = FalkorDB(host=host, port=port, **given)
    return FalkorDBDriver(db.select_graph(graph), db)
