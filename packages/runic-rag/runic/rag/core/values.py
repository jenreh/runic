"""The entries of ``value_sources``: who states which value of a thing.

Each entry is ``[source, attribute, value]`` as JSON.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

__all__ = ["entry_start", "value_sources", "value_without"]


def value_sources(source: str, values: Mapping[str, Any]) -> list[str]:
    """Return the entries for *values*, which *source* states."""
    return [
        json.dumps([source, name, value], ensure_ascii=False)
        for name, value in values.items()
        if value is not None
    ]


def entry_start(source: str, *name: str) -> str:
    """Return how each entry of *source* begins, or only those for one attribute."""
    return json.dumps([source, *name], ensure_ascii=False)[:-1] + ","


def value_without(
    value: Any, name: str, entries: Sequence[str] | None, without: Collection[str]
) -> Any:
    """Return the value of the attribute *name* if the sources in *without* are gone.

    The stored *value* stays if another source states it, or if none of the *entries*
    does, e.g. because somebody set it by hand.  Otherwise the last value of another
    source takes its place.
    """
    stated = [
        (source, known)
        for source, attribute, known in map(json.loads, entries or [])
        if attribute == name
    ]
    others = [known for source, known in stated if source not in without]
    if value in others or value not in [known for _, known in stated]:
        return value
    return others[-1] if others else None
