"""Read the address of a database server."""

from __future__ import annotations

__all__ = ["parse_bolt_uri", "uses_tls"]


def uses_tls(uri: str | None, *, unstated: bool = False) -> bool:
    """Return whether the address of a Bolt server asks for TLS.

    ``bolt://`` and ``neo4j://`` mean a connection without TLS, and no address means
    a local server. *unstated* is the answer for an address without a scheme.
    """
    scheme, found, _ = (uri or "bolt://").partition("://")
    return scheme.lower() not in {"bolt", "neo4j"} if found else unstated


def parse_bolt_uri(uri: str, *, default_port: int = 7687) -> tuple[str, int]:
    """Parse ``bolt://host:port`` into ``(host, port)``, by default on localhost."""
    rest = uri.split("://", 1)[-1]
    host = rest.split(":", 1)[0].split("/", 1)[0] or "localhost"
    port = default_port
    if ":" in rest:
        tail = rest.split(":", 1)[1].split("/", 1)[0]
        try:
            port = int(tail)
        except ValueError:
            port = default_port
    return host, port
