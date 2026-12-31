"""Hybrid retrieval over the chunks themselves.

:class:`ChunkRetriever` searches the chunks by words and by meaning and
joins both rankings with Reciprocal Rank Fusion.  It needs no entity and no
language model, so it also finds the parts of a document from which nothing was
extracted.
"""

from __future__ import annotations

import logging
from collections import Counter
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from runic.rag.core.domain import RetrievalContext
from runic.rag.core.text import (
    content_words,
    fuse_ranks,
    plain_name,
    rank_bm25,
    rank_scores,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from runic.rag.core.config import RagSettings
    from runic.rag.core.domain import ChunkHit
    from runic.rag.core.ports import Embedder
    from runic.rag.retrieval.ports import ChunkStore

log = logging.getLogger(__name__)

__all__ = ["CHUNK_FILTERS", "ChunkRetriever"]

# How many chunks the words may select before BM25 sorts them, and how many
# hits of each ranking are joined.
_WORD_CANDIDATES = 200
_FUSED_CANDIDATES = 60
_KEPT_QUESTIONS = 32

CHUNK_FILTERS = frozenset({"source", "title", "kind", "language", "page"})
"""Fields of a chunk that every graph has and that a search can filter by."""


class ChunkRetriever:
    """Finds chunks by words and by meaning.

    Parameters
    ----------
    store:
        The chunk reads of the graph store.
    embedder:
        Embeds the question for the vector search.
    settings:
        ``chunks_per_document`` is the number of hits that every document gets
        first when the question names none of them.
    filters:
        Further chunk fields that ``only`` accepts, e.g. the metadata of an
        ontology file.
    """

    def __init__(
        self,
        store: ChunkStore,
        embedder: Embedder,
        settings: RagSettings,
        *,
        filters: Iterable[str] = (),
    ) -> None:
        self._store = store
        # A list searches each document with the same words.
        self._embed = lru_cache(maxsize=_KEPT_QUESTIONS)(embedder.embed)
        self._settings = settings
        self._filters = CHUNK_FILTERS | frozenset(filters)

    def retrieve(
        self,
        query: str,
        *,
        top_k: int,
        only: Mapping[str, Any] | None = None,
        without: Collection[str] = (),
    ) -> RetrievalContext:
        """Return the *top_k* chunks for *query*.

        *only* keeps chunks whose fields have these exact values, e.g.
        ``{"source": "manual.pdf"}``, and *without* names the sources of the documents
        to leave out.
        """
        self._check_filter(only)
        rankings = [
            self.by_words(query, only=only, without=without),
            self.by_meaning(query, only=only, without=without),
        ]
        scores = rank_scores(*rankings)
        ranked = self._store.get_chunks(fuse_ranks(*rankings))
        chosen = self._documents_first(query, ranked, top_k)[:top_k]
        # The order can differ from the plain score, so each hit gets a score
        # that fits its place.
        top = max(scores.values(), default=0.0)
        hits = [
            hit.model_copy(update={"score": top / place})
            for place, hit in enumerate(chosen, start=1)
        ]
        log.debug("ChunkRetriever: %d of %d chunks", len(hits), len(ranked))
        return RetrievalContext(query=query, chunks=hits)

    def by_words(
        self,
        query: str,
        *,
        only: Mapping[str, Any] | None = None,
        without: Collection[str] = (),
    ) -> list[str]:
        """Return chunk ids ranked by the words of *query*."""
        texts = self._store.chunks_by_words(
            content_words(query), k=_WORD_CANDIDATES, only=only, without=without
        )
        return rank_bm25(texts, query)[:_FUSED_CANDIDATES]

    def by_meaning(
        self,
        query: str,
        *,
        only: Mapping[str, Any] | None = None,
        without: Collection[str] = (),
    ) -> list[str]:
        """Return chunk ids ranked by the meaning of *query*."""
        return self._store.chunks_by_vector(
            self._embed(query), k=_FUSED_CANDIDATES, only=only, without=without
        )

    def _check_filter(self, only: Mapping[str, Any] | None) -> None:
        unknown = sorted(set(only or {}) - self._filters)
        if unknown:
            raise ValueError(
                f"No filter for {', '.join(unknown)}; "
                f"expected one of {', '.join(sorted(self._filters))}"
            )

    def _documents_first(
        self, query: str, ranked: list[ChunkHit], top_k: int
    ) -> list[ChunkHit]:
        """Give every document its best hits first, so that none is left out.

        A question that names a document is about that document.  With more
        documents than hits the quota would only replace good hits by weaker
        ones, so it is not used then.
        """
        quota = self._settings.retrieval.chunks_per_document
        if quota < 1 or len({hit.source for hit in ranked}) > top_k:
            return ranked
        asked = f" {plain_name(query)} "
        titles = (plain_name(title) for title in self._store.document_titles())
        if any(title and f" {title} " in asked for title in titles):
            return ranked
        seen: Counter[str] = Counter()
        first: list[ChunkHit] = []
        rest: list[ChunkHit] = []
        for hit in ranked:
            seen[hit.source] += 1
            (first if seen[hit.source] <= quota else rest).append(hit)
        return [*first, *rest]
