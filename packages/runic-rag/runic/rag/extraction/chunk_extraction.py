"""Reads the entities and relations of chunks with a model, several at once.

A chunk that fails does not stop the others.  If the budget or the quota of the
provider is used up, no more calls are made and the remaining chunks count as failed.
Finished chunks go into the cache at once, so the next try only reads the others.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from runic.rag.core.concurrency import estimate_tokens, parallel_map
from runic.rag.core.domain import Extraction, FailedChunk
from runic.rag.core.exceptions import BudgetExceededError, ExtractionError
from runic.rag.documents.content import section_path
from runic.rag.extraction.ports import SubjectExtractor

if TYPE_CHECKING:
    from collections.abc import Sequence

    from runic.rag.core.concurrency import BudgetGuard, ContentCache, RateLimiter
    from runic.rag.core.config import RagSettings
    from runic.rag.core.domain import Chunk, ExtractionStatus, Subject
    from runic.rag.extraction.ports import Extractor

log = logging.getLogger(__name__)

__all__ = ["ChunkExtraction", "ExtractedChunks"]


@dataclass(frozen=True)
class ExtractedChunks:
    """What was found in each chunk, and which chunks could not be read."""

    found: list[tuple[Chunk, Extraction]] = field(default_factory=list)
    failed: list[FailedChunk] = field(default_factory=list)
    # Why another try has no use now, e.g. because the quota is used up, or nothing.
    halted: str = ""

    def statuses(self) -> dict[str, ExtractionStatus]:
        """Return ``done`` or ``failed`` by the id of each chunk that was tried."""
        done: dict[str, ExtractionStatus] = {c.id: "done" for c, _ in self.found}
        return done | {c.chunk_id: "failed" for c in self.failed}


class ChunkExtraction:
    """Asks the extractor for every chunk, within the limits of the settings."""

    def __init__(
        self,
        extractor: Extractor,
        *,
        entity_types: Sequence[str],
        settings: RagSettings,
        budget: BudgetGuard,
        rate_limiter: RateLimiter,
        cache: ContentCache,
    ) -> None:
        self._extractor = extractor
        self._entity_types = list(entity_types)
        self._settings = settings
        self._budget = budget
        self._rate_limiter = rate_limiter
        self._cache = cache

    def rules(self) -> list[str]:
        """Return the model, its prompt and the types, which decide what is found."""
        return [getattr(self._extractor, "fingerprint", ""), *self._entity_types]

    def read(self, chunks: Sequence[Chunk], subject: Subject) -> ExtractedChunks:
        """Read *chunks* of a document about *subject*.

        An error that no other chunk can avoid, e.g. a wrong key, is raised.
        """
        # Why no more calls are made, e.g. because the budget is used up.
        halted: list[str] = []

        def read_one(chunk: Chunk) -> Extraction | FailedChunk:
            try:
                return self._read(chunk, subject, halted)
            except ExtractionError as exc:
                reason = str(exc)
            except BudgetExceededError as exc:
                reason = str(exc)
                halted.append(reason)
            except Exception as exc:
                halted.append(str(exc))
                raise
            return FailedChunk(chunk_id=chunk.id, source=chunk.source, reason=reason)

        results = parallel_map(
            read_one, chunks, max_workers=self._settings.limits.concurrency
        )
        pairs = list(zip(chunks, results, strict=True))
        failed = [result for result in results if isinstance(result, FailedChunk)]
        for chunk in failed:
            log.warning(
                "Chunk %s of %s was not read: %s",
                chunk.chunk_id,
                chunk.source,
                chunk.reason,
            )
        return ExtractedChunks(
            found=[(c, r) for c, r in pairs if isinstance(r, Extraction)],
            failed=failed,
            halted=halted[0] if halted else "",
        )

    def _read(self, chunk: Chunk, subject: Subject, halted: list[str]) -> Extraction:
        """Return what *chunk* says, from the cache if it is there.

        The key holds the fingerprint of the extractor and all that it is shown,
        so another model or another ontology never gets an old answer.
        """
        if not chunk.text.strip():
            # A picture without a caption.  The document itself says nothing here.
            return Extraction()
        extractor = self._extractor
        parts = ["extract", *self.rules(), chunk.text, section_path(chunk.headings)]
        if isinstance(extractor, SubjectExtractor):
            parts.append(subject.model_dump_json())
        key = "|".join(parts)
        cached = self._cache.get(key)
        if cached is not None:
            return Extraction.model_validate(cached)

        self._check(halted)
        self._rate_limiter.acquire()
        # Another chunk can have failed during the wait.
        self._check(halted)
        try:
            if isinstance(extractor, SubjectExtractor):
                found = extractor.extract_about(chunk, subject)
            else:
                found = extractor.extract(chunk, entity_types=self._entity_types)
        except ExtractionError as exc:
            self._spend(chunk, exc.requests)
            raise
        # An extractor that does not count its requests makes one for each reading.
        passes = 1 + max(0, self._settings.extractor.gleaning_passes or 0)
        self._spend(chunk, found.requests or getattr(extractor, "readings", passes))
        self._cache.set(key, found.model_dump(mode="json"))
        return found

    def _check(self, halted: list[str]) -> None:
        if halted:
            raise BudgetExceededError(halted[0])
        self._budget.check()

    def _spend(self, chunk: Chunk, requests: int) -> None:
        """Count *requests*. The tokens are an estimate from the text of the chunk."""
        tokens = requests * estimate_tokens(chunk.text)
        self._budget.spend(llm_calls=requests, tokens=tokens)
