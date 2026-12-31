"""Finds the communities for a question about a whole collection."""

from __future__ import annotations

import logging
from itertools import chain, zip_longest
from typing import TYPE_CHECKING

from runic.rag.core.domain import RetrievalContext
from runic.rag.core.text import fuse_ranks, rank_bm25
from runic.rag.core.vectors import cosine_score

if TYPE_CHECKING:
    from runic.rag.communities.ports import CommunityStore
    from runic.rag.core.config import RagSettings
    from runic.rag.core.ports import Embedder
    from runic.rag.versions.scope import Scope

log = logging.getLogger(__name__)

__all__ = ["CommunitySearch"]


class CommunitySearch:
    """Searches the summaries by meaning and by words.

    All summaries are compared in Python, because there are few of them and then
    every backend ranks them alike.
    """

    def __init__(
        self, store: CommunityStore, embedder: Embedder, settings: RagSettings
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._settings = settings

    def retrieve(self, question: str, scope: Scope) -> RetrievalContext:
        """Return the best communities and some chunks that support them.

        A community that uses a document which the question leaves out is left out.
        """
        found = {
            hit.id: (hit, vector, chunks)
            for hit, vector, chunks in self._store.stored_communities()
            if scope.without.isdisjoint(hit.sources)
        }
        if not found:
            return RetrievalContext(query=question)
        query = self._embedder.embed(question)
        by_meaning = sorted(
            found, key=lambda key: (-cosine_score(query, found[key][1]), key)
        )
        by_words = rank_bm25(
            {key: f"{hit.title}\n{hit.summary}" for key, (hit, _, _) in found.items()},
            question,
        )
        limit = self._settings.retrieval.top_communities
        best = [found[key] for key in fuse_ranks(by_meaning, by_words)[:limit]]
        if any(hit.outdated for hit, _, _ in best):
            log.warning(
                "The communities are older than the newest documents; build them again"
            )
        turns = chain.from_iterable(zip_longest(*(chunks for _, _, chunks in best)))
        ids = [key for key in dict.fromkeys(turns) if key is not None]
        chunks = self._store.get_chunks(ids[: self._settings.retrieval.top_chunks])
        return RetrievalContext(
            query=question,
            communities=[hit for hit, _, _ in best],
            chunks=[c for c in chunks if c.source not in scope.without],
        )
