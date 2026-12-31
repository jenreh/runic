"""A reranker that scores with a cross-encoder on the own machine."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from runic.rag.core.domain import ChunkHit, EntityHit, RetrievalContext
from runic.rag.retrieval.reranking import merge_relations

if TYPE_CHECKING:
    from collections.abc import Iterable

log = logging.getLogger(__name__)

__all__ = ["CrossEncoderReranker"]


class CrossEncoderReranker:
    """Cross-encoder reranker backed by sentence-transformers.

    It scores each ``(query, text)`` pair with a model, which is loaded on first use.
    Entities and chunks are scored independently by their text
    against the query, sorted by descending model score, then truncated to
    ``top_k``. Items are de-duplicated by ``canonical_key`` / ``id`` (best score
    wins). Relations are unioned, mirroring :class:`RRFReranker`.
    """

    def __init__(
        self, model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    ) -> None:
        self._model_name = model_name
        self._model: Any | None = None

    def _load_model(self) -> Any:
        """Return the cross-encoder, and load it on the first call."""
        if self._model is not None:
            return self._model
        # The import loads torch, which takes seconds.
        from sentence_transformers import CrossEncoder

        log.debug("Loading cross-encoder model %s", self._model_name)
        self._model = CrossEncoder(self._model_name)
        return self._model

    def rerank(
        self, query: str, contexts: list[RetrievalContext], *, top_k: int
    ) -> RetrievalContext:
        """Score and reorder entities/chunks across *contexts* with the model."""
        if not contexts:
            return RetrievalContext(query=query)

        model = self._load_model()
        entities = self._rerank_entities(model, query, contexts, top_k=top_k)
        chunks = self._rerank_chunks(model, query, contexts, top_k=top_k)
        relations = merge_relations(contexts)
        return RetrievalContext(
            query=query,
            entities=entities,
            chunks=chunks,
            relations=relations,
        )

    def _rerank_entities(
        self,
        model: Any,
        query: str,
        contexts: list[RetrievalContext],
        *,
        top_k: int,
    ) -> list[EntityHit]:
        """Score deduped entities by ``description`` against *query*."""
        unique = self._dedupe(
            (hit for context in contexts for hit in context.entities),
            key=lambda hit: hit.canonical_key,
        )
        if not unique:
            return []
        scores = model.predict([(query, hit.description) for hit in unique])
        rescored = [
            hit.model_copy(update={"score": float(score)})
            for hit, score in zip(unique, scores, strict=True)
        ]
        rescored.sort(key=lambda hit: (-hit.score, hit.canonical_key))
        return rescored[:top_k]

    def _rerank_chunks(
        self,
        model: Any,
        query: str,
        contexts: list[RetrievalContext],
        *,
        top_k: int,
    ) -> list[ChunkHit]:
        """Score deduped chunks by ``text`` against *query*."""
        unique = self._dedupe(
            (hit for context in contexts for hit in context.chunks),
            key=lambda hit: hit.id,
        )
        if not unique:
            return []
        scores = model.predict([(query, hit.text) for hit in unique])
        rescored = [
            hit.model_copy(update={"score": float(score)})
            for hit, score in zip(unique, scores, strict=True)
        ]
        rescored.sort(key=lambda hit: (-hit.score, hit.id))
        return rescored[:top_k]

    @staticmethod
    def _dedupe[H](items: Iterable[H], *, key: Any) -> list[H]:
        """First-seen de-duplication preserving order."""
        seen: set[str] = set()
        unique: list[H] = []
        for item in items:
            item_key = key(item)
            if item_key in seen:
                continue
            seen.add(item_key)
            unique.append(item)
        return unique
