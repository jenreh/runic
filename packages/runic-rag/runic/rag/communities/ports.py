"""What the communities need."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from runic.rag.communities.domain import (
        Cluster,
        CommunityFacts,
        CommunitySummary,
        GraphRelation,
        GraphThing,
        StoredCommunity,
    )
    from runic.rag.core.domain import ChunkHit, CommunityHit, StoredDocument

__all__ = ["CommunityDetector", "CommunityStore", "CommunitySummarizer"]


@runtime_checkable
class CommunityDetector(Protocol):
    """Finds groups of things with many relations among each other."""

    def detect(
        self, edges: Sequence[tuple[str, str, float]], *, max_size: int
    ) -> list[Cluster]:
        """Return the groups for the weighted *edges*, with their levels.

        A group of more than *max_size* things is split, if it can be.  The same
        edges must give the same groups.
        """
        ...


@runtime_checkable
class CommunitySummarizer(Protocol):
    """Writes the title and the summary of a community.

    ``fingerprint`` changes if the same facts would get another answer.
    """

    fingerprint: str

    def summarize(self, facts: CommunityFacts) -> CommunitySummary:
        """Return the title and the summary for *facts*."""
        ...


@runtime_checkable
class CommunityStore(Protocol):
    """The reads and writes of communities (see :mod:`runic.rag.graph.communities`)."""

    def documents(self) -> list[StoredDocument]:
        """Return every document with what decides whether it is valid."""
        ...

    def community_things(self, without: Collection[str]) -> list[GraphThing]:
        """Return the things that another document than those *without* mentions."""
        ...

    def community_relations(self, without: Collection[str]) -> list[GraphRelation]:
        """Return the relations that another document than those *without* states."""
        ...

    def failed_chunks(self) -> int:
        """Return how many chunks have no things, because the model failed."""
        ...

    def replace_communities(self, communities: Sequence[StoredCommunity]) -> bool:
        """Store *communities* and then delete all others, in this order.

        Returns False if some of *communities* were deleted before all were stored,
        or use a document that is gone.  The others then stay.
        """
        ...

    def forget_removed_documents(self) -> None:
        """Delete each community that uses a document or a chunk that is gone.

        It is called after a removal is committed.
        """
        ...

    def stored_communities(self) -> list[tuple[CommunityHit, list[float], list[str]]]:
        """Return each visible community with its embedding and its chunk ids."""
        ...

    def mark_communities_outdated(self) -> None:
        """Say that the graph has changed since the last build."""
        ...

    def get_chunks(self, ids: Sequence[str]) -> list[ChunkHit]:
        """Read chunks by id, in the order of *ids*."""
        ...
