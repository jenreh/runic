"""The default detector: the Leiden algorithm of ``graspologic-native``."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any

from runic.rag.communities.domain import Cluster
from runic.rag.core.exceptions import ConfigError

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["LeidenDetector"]

_SEED = 42


class LeidenDetector:
    """Finds communities without a text model, the same ones for the same edges."""

    def detect(
        self, edges: Sequence[tuple[str, str, float]], *, max_size: int
    ) -> list[Cluster]:
        """Return the groups for *edges*, the highest level first."""
        ordered = sorted((*sorted((a, b)), weight) for a, b, weight in edges if a != b)
        if not ordered:
            return []
        return _clusters(_leiden()(ordered, max_cluster_size=max_size, seed=_SEED))


def _leiden() -> Any:
    try:
        from graspologic_native import hierarchical_leiden
    except ImportError as exc:
        raise ConfigError(
            "Communities need graspologic-native. Install runic-rag[communities]."
        ) from exc
    return hierarchical_leiden


def _clusters(rows: Sequence[Any]) -> list[Cluster]:
    """Turn the (node, cluster, parent) rows of the library into clusters.

    A part with all members of its parent says nothing new and is left out.
    """
    members: dict[int, set[str]] = defaultdict(set)
    levels: dict[int, int] = {}
    parents: dict[int, int | None] = {}
    for row in rows:
        members[row.cluster].add(row.node)
        levels[row.cluster] = row.level
        parents[row.cluster] = row.parent_cluster
    found: list[Cluster] = []
    position: dict[int, int] = {}
    ordered = sorted(members, key=lambda c: (levels[c], sorted(members[c])))
    for cluster in ordered:
        above = parents[cluster]
        parent = None if above is None else position.get(above)
        if parent is not None and set(found[parent].members) == members[cluster]:
            position[cluster] = parent
            continue
        position[cluster] = len(found)
        found.append(
            Cluster(
                members=tuple(sorted(members[cluster])),
                level=0 if parent is None else found[parent].level + 1,
                parent=parent,
            )
        )
    return found
