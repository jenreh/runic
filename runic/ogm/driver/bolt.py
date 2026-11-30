"""BoltDriver for neo4j-compatible databases (ArcadeDB, Neo4j) via neo4j Python driver."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Mapping

    from runic.ogm.driver import GraphDialect

    # A (username, password) tuple, a prebuilt neo4j Auth token, or a neo4j
    # AuthManager (needed by backends with expiring tokens, e.g. Neptune IAM).
    BoltAuth = tuple[str, str] | Any

log = logging.getLogger(__name__)

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_CLEARTEXT_SCHEMES = frozenset({"bolt", "neo4j"})


def _warn_if_insecure(uri: str) -> None:
    """Warn when *uri* sends credentials in cleartext or skips cert checks.

    Loopback hosts are exempt from the cleartext warning (local development);
    ``+ssc`` (self-signed, no certificate verification) is always flagged.
    """
    parts = urlsplit(uri)
    if parts.scheme.endswith("+ssc"):
        log.warning(
            "Bolt URI %s://%s uses a scheme that skips TLS certificate "
            "verification; use +s with a trusted certificate in production.",
            parts.scheme,
            parts.netloc.rpartition("@")[2],
        )
    elif parts.scheme in _CLEARTEXT_SCHEMES and parts.hostname not in _LOOPBACK_HOSTS:
        log.warning(
            "Bolt connection to %s is not encrypted; credentials and data "
            "travel in cleartext. Enable TLS (encrypted=True) if the server "
            "supports it.",
            parts.hostname,
        )


def resolve_bolt_uri(uri: str, *, encrypted: bool) -> str:
    """Return *uri* with the scheme *encrypted* asks for, warning if insecure.

    The neo4j Python driver >= 5 has no ``encrypted=`` argument: TLS is
    controlled by the URI scheme alone.
    """
    if encrypted and uri.startswith("bolt://"):
        uri = uri.replace("bolt://", "bolt+s://", 1)
    elif not encrypted and uri.startswith(("bolt+s://", "bolt+ssc://")):
        uri = uri.replace("bolt+s://", "bolt://", 1).replace(
            "bolt+ssc://", "bolt://", 1
        )
    _warn_if_insecure(uri)
    return uri


class BoltNode:
    """Wraps a ``neo4j.Node`` to conform to ``GraphNode``."""

    __slots__ = ("_raw",)

    def __init__(self, raw: Any) -> None:
        self._raw = raw

    @property
    def element_id(self) -> Any:
        """Return the Bolt element id verbatim — never a value derived from it.

        Every Bolt backend mints this string differently (Neo4j
        ``"4:<db-uuid>:285"``, Memgraph ``"285"``, ArcadeDB ``"#1:0"``), and
        the integer ``id()`` a backend reports alongside it may use a different
        bit layout — on ArcadeDB the two differ by a shift width that is a
        *server* setting. So the id is carried opaquely and matched with
        ``elementId()``; see ``generated_id_where`` on each Bolt dialect.

        The neo4j driver's ``Node.id`` is deprecated and gone in its next
        major, so it is not read here.
        """
        return self._raw.element_id

    @property
    def labels(self) -> list[str]:
        return list(self._raw.labels)

    @property
    def properties(self) -> dict[str, Any]:
        return dict(self._raw)


class BoltEdge:
    """Wraps a ``neo4j.Relationship`` to conform to ``GraphEdge``."""

    __slots__ = ("_raw",)

    def __init__(self, raw: Any) -> None:
        self._raw = raw

    @property
    def type(self) -> str:
        return self._raw.type

    @property
    def properties(self) -> dict[str, Any]:
        return dict(self._raw)


class BoltResult:
    """Eagerly-collected Bolt query result conforming to ``GraphResult``."""

    __slots__ = ("_columns", "_rows")

    def __init__(self, rows: list[list[Any]], columns: list[str]) -> None:
        self._rows = rows
        self._columns = columns

    @property
    def rows(self) -> list[list[Any]]:
        return self._rows

    @property
    def columns(self) -> list[str]:
        return self._columns


class BoltDriver:
    """Sync Bolt driver for ArcadeDB, Neo4j, or any Bolt-compatible graph DB.

    Supports explicit ACID transactions via :class:`~runic.ogm.driver.TransactionalGraphDriver`.
    When no transaction is active, each ``execute()`` call opens its own Bolt
    session (auto-commit semantics).  Call ``begin()`` to start a transaction
    that spans multiple ``execute()`` calls, then ``commit()`` or ``rollback()``
    to end it.

    The OGM :class:`~runic.ogm.session.session.Session` drives this lifecycle
    automatically via lazy-begin: the first query inside a Session opens a
    transaction; ``Session.commit()`` / ``Session.rollback()`` close it.
    """

    def __init__(
        self,
        uri: str,
        auth: BoltAuth,
        database: str | None,
        dialect: GraphDialect,
        *,
        encrypted: bool = True,
        driver_config: Mapping[str, Any] | None = None,
    ) -> None:
        import neo4j

        uri = resolve_bolt_uri(uri, encrypted=encrypted)
        self._uri = uri
        self._auth = auth
        self._driver_config = dict(driver_config or {})
        self._neo4j_driver = neo4j.GraphDatabase.driver(
            uri, auth=auth, **self._driver_config
        )
        self._database = database
        self._dialect = dialect
        # Active transaction state (None when outside a transaction)
        self._bolt_session: Any = None
        self._tx: Any = None

    @property
    def uri(self) -> str:
        return self._uri

    @property
    def encrypted(self) -> bool:
        """Whether this connection uses TLS, derived from the URI scheme."""
        return self._uri.startswith(("bolt+s://", "bolt+ssc://"))

    @property
    def auth(self) -> BoltAuth:
        return self._auth

    @property
    def dialect(self) -> GraphDialect:
        return self._dialect

    # ------------------------------------------------------------------
    # Transaction support (TransactionalGraphDriver)
    # ------------------------------------------------------------------

    def begin(self) -> None:
        """Open a Bolt session and begin an explicit transaction.

        Raises ``RuntimeError`` if a transaction is already active.
        """
        if self._tx is not None:
            raise RuntimeError(
                "BoltDriver: transaction already active; "
                "call commit() or rollback() before beginning a new one."
            )
        session = self._neo4j_driver.session(database=self._database)
        try:
            self._tx = session.begin_transaction()
        except Exception:
            # begin_transaction() failed: close the session we just opened so it
            # is not leaked (commit()/rollback() short-circuit when _tx is None).
            session.close()
            raise
        self._bolt_session = session
        log.debug("BoltDriver: begun transaction")

    def commit(self) -> None:
        """Commit the active transaction and release the Bolt session.

        No-op when no transaction is active.
        """
        if self._tx is None:
            return
        try:
            self._tx.commit()
            log.debug("BoltDriver: transaction committed")
        finally:
            self._tx.close()
            self._tx = None
            if self._bolt_session is not None:
                self._bolt_session.close()
                self._bolt_session = None

    def rollback(self) -> None:
        """Roll back the active transaction and release the Bolt session.

        No-op when no transaction is active.
        """
        if self._tx is None:
            return
        try:
            self._tx.rollback()
            log.debug("BoltDriver: transaction rolled back")
        finally:
            self._tx.close()
            self._tx = None
            if self._bolt_session is not None:
                self._bolt_session.close()
                self._bolt_session = None

    # ------------------------------------------------------------------
    # Execute
    # ------------------------------------------------------------------

    def execute(self, cypher: str, params: dict[str, Any]) -> BoltResult:
        if self._tx is not None:
            # Within an explicit transaction — use the active tx.
            result = self._tx.run(cypher, params)
            columns = list(result.keys())
            rows = [list(record.values()) for record in result]
            log.debug("BoltDriver executed (tx); %d row(s)", len(rows))
            return BoltResult(rows, columns)

        # No active transaction — open a per-query auto-commit session.
        with self._neo4j_driver.session(database=self._database) as session:
            result = session.run(cypher, params)  # ty: ignore[invalid-argument-type]
            columns = list(result.keys())
            rows = [list(record.values()) for record in result]
        log.debug("BoltDriver executed (auto); %d row(s)", len(rows))
        return BoltResult(rows, columns)

    def close(self) -> None:
        self._neo4j_driver.close()

    @classmethod
    def from_params(
        cls,
        host: str,
        port: int,
        database: str,
        username: str,
        password: str,
        *,
        dialect: GraphDialect,
        encrypted: bool = True,
        driver_config: Mapping[str, Any] | None = None,
    ) -> BoltDriver:
        uri = f"bolt://{host}:{port}"
        return cls(
            uri,
            (username, password),
            database,
            dialect,
            encrypted=encrypted,
            driver_config=driver_config,
        )


class AsyncBoltDriver:
    """Async Bolt driver satisfying :class:`~runic.ogm.driver.AsyncGraphDriver`.

    Every :meth:`execute` opens its own Bolt session and auto-commits:
    :class:`~runic.ogm.session.async_session.AsyncSession` has no transaction
    handling, so statements of one session are not atomic together.
    """

    def __init__(
        self,
        uri: str,
        auth: BoltAuth,
        database: str | None,
        dialect: GraphDialect,
        *,
        encrypted: bool = True,
        driver_config: Mapping[str, Any] | None = None,
    ) -> None:
        import neo4j

        self._neo4j_driver = neo4j.AsyncGraphDatabase.driver(
            resolve_bolt_uri(uri, encrypted=encrypted),
            auth=auth,
            **dict(driver_config or {}),
        )
        self._database = database
        self._dialect = dialect

    @property
    def dialect(self) -> GraphDialect:
        return self._dialect

    async def execute(self, cypher: str, params: dict[str, Any]) -> BoltResult:
        async with self._neo4j_driver.session(database=self._database) as session:
            result = await session.run(cypher, params)  # ty: ignore[invalid-argument-type]
            columns = list(result.keys())
            rows = [list(record.values()) async for record in result]
        log.debug("AsyncBoltDriver executed; %d row(s)", len(rows))
        return BoltResult(rows, columns)

    async def close(self) -> None:
        await self._neo4j_driver.close()
