"""Backend dialects for the runic.rag store.

Every backend-specific detail of the Graph-RAG layer lives here: the vector and
fulltext procedure strings, the literal that stores a vector, the score
normalisation, and the classification of "the index is missing" errors.  The
modules that read or write the graph (:mod:`runic.rag.store`,
:mod:`runic.rag.chunks`) share this table instead of branching on the backend.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from runic.cypher import escape_identifier, escape_string
from runic.rag.text import content_words

if TYPE_CHECKING:
    from collections.abc import Sequence

# ── Dialect strategy ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Dialect:
    """Backend-specific procedure templates, score normalisation, and writes.

    ``vector_proc`` / ``fulltext_proc`` are *callables* returning a Cypher
    string given the validated, whitelisted literals; the query vector / text is
    always bound as a ``$param`` to keep user input out of the query string.
    Either may be ``None``, in which case the store uses a portable pure-Python
    brute-force path instead (works on every backend). ``normalize`` maps a raw
    proc score into a similarity in ``[0, 1]``. ``vector_write`` returns the
    Cypher expression for *storing* a vector parameter (FalkorDB needs
    ``vecf32(...)``; every other backend stores the raw list).
    ``fulltext_query`` rewrites caller text into the backend's search syntax; an
    empty result means there is nothing to search for.
    """

    vector_proc: Any
    fulltext_proc: Any
    normalize: Any
    native_vector: bool
    vector_write: Any
    fulltext_query: Any = None


def _clamp01(score: Any) -> float:
    """Clamp a raw score into ``[0, 1]``."""
    return max(0.0, min(1.0, float(score)))


def _falkordb_normalize(score: Any) -> float:
    """FalkorDB returns cosine DISTANCE → similarity = (2 - distance) / 2."""
    return max(0.0, min(1.0, (2.0 - float(score)) / 2.0))


def _falkordb_vector_proc(label: str, prop: str, k: int) -> str:
    return (
        f"CALL db.idx.vector.queryNodes({escape_string(label)}, "
        f"{escape_string(prop)}, {k}, vecf32($q)) "
        "YIELD node, score"
    )


def _falkordb_fulltext_proc(label: str) -> str:
    # The hits come unsorted, and a caller's LIMIT must keep the best ones.
    return (
        f"CALL db.idx.fulltext.queryNodes({escape_string(label)}, $q) "
        "YIELD node, score WITH node, score ORDER BY score DESC"
    )


def _neo4j_vector_proc(label: str, prop: str, k: int) -> str:  # noqa: ARG001
    # Neo4j convention: a named index "{label}_{prop}"; k is a $param.
    return (
        f"CALL db.index.vector.queryNodes({escape_string(f'{label}_{prop}')}, "
        "$k, $q) YIELD node, score"
    )


def _neo4j_fulltext_proc(label: str) -> str:
    return (
        f"CALL db.index.fulltext.queryNodes({escape_string(label)}, $q) "
        "YIELD node, score"
    )


def _relatedb_vector_proc(label: str, prop: str, k: int) -> str:  # noqa: ARG001
    # The WITH keeps a caller's WHERE a post-filter: placed directly after
    # SEARCH it would filter inside the index search instead.
    return (
        f"MATCH (node:{escape_identifier(label)})\n"
        f"SEARCH node IN (VECTOR INDEX {escape_identifier(f'{label}_{prop}')} "
        "FOR $q LIMIT $k) SCORE AS score\n"
        "WITH node, score"
    )


def _relatedb_fulltext_proc(label: str) -> str:
    index = escape_identifier(label)
    return (
        f"MATCH (node:{index})\n"
        f"SEARCH node IN (FULLTEXT INDEX {index} FOR $q LIMIT $k) SCORE AS score\n"
        "WITH node, score ORDER BY score DESC"
    )


_FULLTEXT_OPERATORS = re.compile(r'[+\-!(){}\[\]^"~*?:\\/&|]')


def _plain_words(query: str) -> str:
    """Reduce *query* to words that the fulltext syntax cannot reject.

    Neo4j and RelateDB read ``PS-7?`` as a pattern and ``PS-7:`` as a field, so a
    whole question finds nothing.

    Operator characters become spaces, and lower-casing turns ``AND``, ``OR``
    and ``NOT`` into ordinary words; matching ignores case.
    """
    return " ".join(_FULLTEXT_OPERATORS.sub(" ", query).lower().split())


def _any_word(query: str) -> str:
    """Return a RediSearch query that matches any word of *query*.

    RediSearch wants all words in one text otherwise, so a whole question finds
    nothing, and a sign such as ``-`` or ``:`` changes the meaning of the query.
    """
    return "|".join(content_words(query))


# Brute-force backends (Memgraph/ArcadeDB/AGE): no native proc — the store uses
# standard-Cypher MATCH + Python cosine/token scoring, which works everywhere.
# Vectors are stored as raw lists (only FalkorDB wraps them in vecf32()).
_BRUTE_FORCE = _Dialect(
    vector_proc=None,
    fulltext_proc=None,
    normalize=_clamp01,
    native_vector=False,
    vector_write=lambda param: param,
)

_DIALECTS: dict[str, _Dialect] = {
    "falkordb": _Dialect(
        vector_proc=_falkordb_vector_proc,
        fulltext_proc=_falkordb_fulltext_proc,
        normalize=_falkordb_normalize,
        native_vector=True,
        vector_write=lambda param: f"vecf32({param})",
        fulltext_query=_any_word,
    ),
    # Neo4j: score is already cosine SIMILARITY in [0, 1]; raw-list vector write.
    "neo4j": _Dialect(
        vector_proc=_neo4j_vector_proc,
        fulltext_proc=_neo4j_fulltext_proc,
        normalize=_clamp01,
        native_vector=True,
        vector_write=lambda param: param,
        fulltext_query=_plain_words,
    ),
    # RelateDB: SEARCH clause; score is a similarity; raw-list vector write.
    "relatedb": _Dialect(
        vector_proc=_relatedb_vector_proc,
        fulltext_proc=_relatedb_fulltext_proc,
        normalize=_clamp01,
        native_vector=True,
        vector_write=lambda param: param,
        fulltext_query=_plain_words,
    ),
    # Memgraph, ArcadeDB, Apache AGE and both Neptune variants use the portable
    # brute-force path; their native vector/fulltext procs differ per engine and
    # are a future optimisation.  (Neptune Analytics keeps embeddings in a
    # separate per-graph vector index that property writes cannot populate, so
    # its native KNN cannot back the store's write model yet.)
    "memgraph": _BRUTE_FORCE,
    "arcadedb": _BRUTE_FORCE,
    "age": _BRUTE_FORCE,
    "neptune": _BRUTE_FORCE,
    "neptune_analytics": _BRUTE_FORCE,
}


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Return cosine similarity of two equal-length vectors, mapped to [0, 1]."""
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    sim = dot / (norm_a * norm_b)
    return max(0.0, min(1.0, (sim + 1.0) / 2.0))


def _node_props(raw: Any) -> dict[str, Any]:
    """Best-effort extraction of a node's property dict from a raw proc result."""
    props = getattr(raw, "properties", None)
    if isinstance(props, dict):
        return props
    if isinstance(raw, dict):
        return raw
    return {}


# Markers that mean "this is a hard error, NOT a missing index" — never degrade.
_HARD_ERROR_MARKERS = (
    "dimension mismatch",
    "connection",
    "timeout",
    "refused",
    "unreachable",
    "syntax",
)


# RelateDB's own report, which some releases prefix with "syntax error". Anchored
# to the start of the message so a query quoting these words does not match.
_RELATEDB_MISSING_INDEX = re.compile(
    r"(?:^|\{message: )(?:(?:syntax|semantic) error: )?indexdoesnotexist:"
)


def _is_index_missing(exc: Exception) -> bool:
    """True when *exc* signals an absent vector/fulltext index (safe to degrade).

    Conservative: a known hard error (dimension mismatch, connection failure,
    syntax error) is never treated as a missing index; only index-related
    failures degrade to the brute-force / empty path. Everything else re-raises.
    """
    text = str(exc).lower()
    if _RELATEDB_MISSING_INDEX.search(text):
        return True
    if any(marker in text for marker in _HARD_ERROR_MARKERS):
        return False
    return "index" in text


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
