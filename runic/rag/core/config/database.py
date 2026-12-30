"""Settings of the graph database: one generic shape for every backend."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import SecretStr

from runic.rag.core.addresses import parse_bolt_uri, uses_tls
from runic.rag.core.config._base import SettingsSection, reveal_secret, section_config
from runic.rag.core.exceptions import ConfigError

__all__ = ["DatabaseSettings"]

type Backend = Literal[
    "falkordb",
    "neo4j",
    "memgraph",
    "arcadedb",
    "age",
    "neptune",
    "neptune_analytics",
    "relatedb",
]

# What an unset field means for a backend.
_DEFAULTS: dict[str, dict[str, Any]] = {
    "falkordb": {"port": 6379, "graph": "runic_rag"},
    "neo4j": {"port": 7687, "database": "neo4j"},
    "memgraph": {"port": 7687, "database": "memgraph"},
    "relatedb": {"port": 7687, "database": "neo4j", "username": "relate"},
    "arcadedb": {"port": 2424, "database": "runic_rag", "username": "root"},
    "age": {
        "port": 5432,
        "database": "postgres",
        "graph": "runic_rag",
        "username": "postgres",
    },
    "neptune": {"port": 8182, "graph": "runic_rag"},
    "neptune_analytics": {},
}


# A connection to these hosts never leaves the computer, so it needs no TLS.
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# How an address asks for TLS.
_TLS_ADDRESS = re.compile(
    r"(?:(?:bolt|neo4j)\+s(?:sc)?|rediss|falkors|https)://"
    r"|.*[?&]sslmode=(?:require|verify-)",
    re.IGNORECASE,
)


class DatabaseSettings(SettingsSection):
    """The graph database (``RUNIC_RAG_DATABASE__*``).

    ``backend`` chooses the database, and a field that is not set takes the default of
    that backend. Give the address as ``uri`` (``bolt+s://host:port`` decides about
    TLS) or as ``host`` and ``port``, where Neo4j uses TLS if the host is another
    computer. FalkorDB, ArcadeDB and AGE refuse an address that asks for TLS, because
    these settings cannot ensure it. ``database`` is the database of the server, and
    ``graph`` the graph in it, for Neptune Analytics the graph id. ``region`` and
    ``use_iam_auth`` are for Neptune.

    :meth:`connection` returns the arguments for
    :func:`runic.ogm.driver.factory.create_driver`.
    """

    model_config = section_config("DATABASE")

    # FalkorDB, Neo4j and RelateDB use native vector/fulltext search;
    # Memgraph/ArcadeDB/AGE/Neptune use the portable brute-force path.
    backend: Backend = "falkordb"
    uri: str | None = None
    host: str | None = None
    port: int | None = None
    database: str | None = None
    graph: str | None = None
    username: str | None = None
    password: SecretStr | None = None
    region: str | None = None
    use_iam_auth: bool = True

    def value(self, name: str) -> Any:
        """Return the field *name*, or the default of the backend."""
        given = getattr(self, name)
        return _DEFAULTS[self.backend].get(name) if given is None else given

    def address(self) -> tuple[str, int]:
        """Return host and port; ``uri`` wins."""
        if self.uri:
            return parse_bolt_uri(self.uri, default_port=self.value("port"))
        return self.host or "localhost", self.value("port")

    def connection(self) -> dict[str, Any]:
        """Return the driver arguments of the backend."""
        if self.backend == "neptune_analytics":
            return {"graph_id": self.graph or "", "region": self.region}
        host, port = self.address()
        if self.backend == "neptune":
            return {
                "endpoint": "" if host == "localhost" else host,
                "port": port,
                "use_iam_auth": self.use_iam_auth,
                "region": self.region,
            }
        address = {"host": host, "port": port}
        if self.backend in {"falkordb", "arcadedb", "age"}:
            self._refuse_tls()
        if self.backend == "falkordb":
            return {**address, "graph": self.value("graph"), **self._given_login()}
        login = {
            "database": self.value("database"),
            "username": self.value("username") or "",
            "password": reveal_secret(self.password),
        }
        if self.backend == "arcadedb":
            return {**address, **login}
        if self.backend == "age":
            return {**address, **login, "graph": self.value("graph")}
        return {**address, **login, "encrypted": self._is_encrypted(host)}

    def _refuse_tls(self) -> None:
        """Raise an error if the address asks for TLS, which the driver does not get.

        Otherwise the password could go through the network as plain text.
        """
        if self.uri and _TLS_ADDRESS.match(self.uri):
            raise ConfigError(
                "database.uri asks for TLS, but these settings cannot ensure it for "
                f"{self.backend}. Create the driver yourself and pass it to "
                "GraphRAG.with_defaults(), or give an address without TLS if you trust "
                "the network."
            )

    def _is_encrypted(self, host: str) -> bool:
        """Return whether a Bolt server is reached with TLS.

        Neo4j uses it unless the address says otherwise or the server is local.
        """
        is_neo4j = self.backend == "neo4j"
        if self.uri:
            return uses_tls(self.uri, unstated=is_neo4j)
        return is_neo4j and host.lower() not in _LOCAL_HOSTS

    def _given_login(self) -> dict[str, str]:
        """Return the username and the password, each only if it is set."""
        login = {"username": self.username, "password": reveal_secret(self.password)}
        return {name: value for name, value in login.items() if value}
