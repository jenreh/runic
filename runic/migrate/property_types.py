"""The property types a ``TYPE`` constraint accepts, and their canonical form.

A property type is interpolated into DDL, where no parameter can stand, so it is
parsed against an allow-list rather than escaped.  The canonical form follows
what the server reports back, which lets a manifest spelling (``bool``) compare
equal to the live one (``BOOLEAN``).
"""

from __future__ import annotations

import re

_SCALARS: dict[str, str] = {
    "BOOLEAN": "BOOLEAN",
    "BOOL": "BOOLEAN",
    "STRING": "STRING",
    "VARCHAR": "STRING",
    "INTEGER": "INTEGER",
    "INT": "INTEGER",
    "SIGNED INTEGER": "INTEGER",
    "FLOAT": "FLOAT",
    "DATE": "DATE",
    "LOCAL TIME": "LOCAL TIME",
    "TIME WITHOUT TIME ZONE": "LOCAL TIME",
    "ZONED TIME": "ZONED TIME",
    "TIME WITH TIME ZONE": "ZONED TIME",
    "LOCAL DATETIME": "LOCAL DATETIME",
    "TIMESTAMP WITHOUT TIME ZONE": "LOCAL DATETIME",
    "ZONED DATETIME": "ZONED DATETIME",
    "TIMESTAMP WITH TIME ZONE": "ZONED DATETIME",
    "DURATION": "DURATION",
    "POINT": "POINT",
    "UUID": "UUID",
}

_VECTOR_COORDINATES: dict[str, str] = {
    "FLOAT": "FLOAT",
    "FLOAT64": "FLOAT",
    "FLOAT32": "FLOAT32",
    "INTEGER": "INTEGER",
    "INTEGER64": "INTEGER",
    "INTEGER32": "INTEGER32",
    "INTEGER16": "INTEGER16",
    "INTEGER8": "INTEGER8",
}

_LIST_RE = re.compile(r"(?:LIST|ARRAY) ?< ?(?P<inner>[A-Z ]+?) NOT NULL ?>")
_VECTOR_RE = re.compile(
    r"VECTOR ?< ?(?P<coordinate>[A-Z0-9]+)(?: NOT NULL)? ?> ?\( ?(?P<dim>\d+) ?\)"
)


def normalize_property_type(property_type: str) -> str:
    """Return the canonical spelling of *property_type*, a type or a union.

    Raises
    ------
    ValueError
        When any part is not a type a property type constraint accepts.
    """
    members = {
        _normalize_member(" ".join(part.split()).upper())
        for part in property_type.split("|")
    }
    if None in members:
        msg = f"unsupported property type {property_type!r}"
        raise ValueError(msg)
    # Scalars before lists and vectors, as the server lists a union.
    ordered = sorted((m for m in members if m), key=lambda m: ("<" in m, m))
    return " | ".join(ordered)


def _normalize_member(member: str) -> str | None:
    if member in _SCALARS:
        return _SCALARS[member]
    if match := _LIST_RE.fullmatch(member):
        inner = _SCALARS.get(match["inner"].strip())
        return f"LIST<{inner} NOT NULL>" if inner else None
    if match := _VECTOR_RE.fullmatch(member):
        coordinate = _VECTOR_COORDINATES.get(match["coordinate"])
        if coordinate:
            return f"VECTOR<{coordinate} NOT NULL>({int(match['dim'])})"
    return None
