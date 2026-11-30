"""RelateDB dialect and driver factory.

RelateDB (https://relatedb.ai) is served over the Bolt protocol by
``relate serve --bolt PORT`` and accessed with the ``neo4j`` Python driver.  It
follows Neo4j closely, so the dialect extends :class:`Neo4jDialect`; search is
the difference, expressed with the ``SEARCH`` clause instead of the deprecated
``db.index.*.queryNodes`` procedures.

Both fulltext and vector indexes must be **pre-created** with Cypher DDL before
use — pass a ``RelateDBAdapter`` to ``runic.migrate.IndexManager`` to create
them.

Naming contract used by this dialect (the same as Neo4j's):

- **Fulltext**: index named ``{label}``.
- **Vector KNN**: index named ``{EntityClass}_{field}``.

The vector score RelateDB yields is a *similarity* (1.0 = identical); it is
mapped to ``(1.0 - score) AS __score`` so that lower means closer, as on every
other backend.
"""

from __future__ import annotations

from runic.cypher import (
    UNIVERSAL_RESERVED_VARIABLES,
    escape_identifier,
    validate_identifier,
)
from runic.ogm.driver.bolt import AsyncBoltDriver, BoltDriver
from runic.ogm.driver.neo4j import Neo4jDialect

# SEARCH demands a LIMIT, and a fulltext search has no width of its own: this
# one is large enough to mean "every match" (RelateDB rejects INT64 maximum).
_FULLTEXT_LIMIT = 2_147_483_647

# RelateDB closes a Bolt connection idle for 300 s, so the pool tests one that
# has been idle for less than that before handing it out.
RELATEDB_DRIVER_CONFIG = {"liveness_check_timeout": 240.0}


class RelateDBDialect(Neo4jDialect):
    """Strategy for RelateDB-specific Cypher generation.

    Differences from :class:`~runic.ogm.driver.neo4j.Neo4jDialect`:

    - Fulltext and vector search open with ``MATCH`` + ``SEARCH``.
    - The clause promises no order, so fulltext ranking is requested explicitly
      (:attr:`orders_fulltext_in_with`).  A caller's ``where()`` follows the
      ``WITH`` and therefore filters *after* the search window, as on every
      other backend.
    - Fulltext query text uses RelateDB's syntax: ``AND``/``OR``/``NOT``,
      ``field:term``, wildcards, fuzzy terms and boosts.  Phrases, grouping and
      the ``+ - !`` modifiers are rejected by the server.
    """

    orders_fulltext_in_with: bool = True

    reserved_variable_names: frozenset[str] = UNIVERSAL_RESERVED_VARIABLES | {
        "all",
        "distinct",
        "not",
    }

    def fulltext_call(self, label: str, alias: str, query_param: str) -> str:
        index = escape_identifier(validate_identifier(label, "label"))
        return (
            f"MATCH ({alias}:{index})\n"
            f"SEARCH {alias} IN (FULLTEXT INDEX {index} FOR ${query_param} "
            f"LIMIT {_FULLTEXT_LIMIT}) SCORE AS score"
        )

    def vector_knn_start(
        self,
        alias: str,
        labels_str: str,  # noqa: ARG002
        type_name: str,
        field_name: str,
    ) -> str:
        return self.vector_knn_call(
            alias, type_name, field_name, "$__knn_k", "$__knn_vec"
        )

    def vector_knn_call(
        self, alias: str, label: str, field_name: str, k_ref: str, vec_ref: str
    ) -> str:
        validate_identifier(label, "label")
        validate_identifier(field_name, "property")
        index = escape_identifier(f"{label}_{field_name}")
        return (
            f"MATCH ({alias}:{escape_identifier(label)})\n"
            f"SEARCH {alias} IN (VECTOR INDEX {index} FOR {vec_ref} "
            f"LIMIT {k_ref}) SCORE AS score"
        )


_RELATEDB_DIALECT = RelateDBDialect()


def create_relatedb_driver(
    host: str = "localhost",
    port: int = 7687,
    username: str = "relate",
    password: str = "",  # noqa: S107
    database: str = "neo4j",
    *,
    encrypted: bool = False,
) -> BoltDriver:
    """Create a :class:`~runic.ogm.driver.bolt.BoltDriver` configured for RelateDB.

    Parameters
    ----------
    host:
        Host running ``relate serve``.
    port:
        The port given to ``--bolt``.
    username:
        User of the server's single credential (default ``"relate"``).
    password:
        The credential's password or generated token.  Ignored by a server
        started with ``--auth none``.
    database:
        RelateDB serves one namespace, ``"neo4j"``.
    encrypted:
        ``False`` by default: ``relate serve`` has no TLS.  Pass ``True`` only
        when a TLS-terminating proxy sits in front of it.
    """
    return BoltDriver.from_params(
        host=host,
        port=port,
        database=database,
        username=username,
        password=password,
        dialect=_RELATEDB_DIALECT,
        encrypted=encrypted,
        driver_config=RELATEDB_DRIVER_CONFIG,
    )


def create_async_relatedb_driver(
    host: str = "localhost",
    port: int = 7687,
    username: str = "relate",
    password: str = "",  # noqa: S107
    database: str = "neo4j",
    *,
    encrypted: bool = False,
) -> AsyncBoltDriver:
    """Create the async counterpart of :func:`create_relatedb_driver`.

    The parameters are the same.  Use it with
    :class:`~runic.ogm.session.async_session.AsyncSession`; each statement
    auto-commits.
    """
    return AsyncBoltDriver(
        f"bolt://{host}:{port}",
        (username, password),
        database,
        _RELATEDB_DIALECT,
        encrypted=encrypted,
        driver_config=RELATEDB_DRIVER_CONFIG,
    )
