"""Lets a model describe the pictures of a document, within the limits of the settings.

A picture that cannot be described does not stop the ingestion.  Only its description is
missing then, and the report names it.
"""

from __future__ import annotations

import hashlib
import logging
from typing import TYPE_CHECKING

from runic.rag.core.concurrency import estimate_tokens, parallel_map
from runic.rag.core.domain import LeftOut
from runic.rag.core.exceptions import BudgetExceededError, ExtractionError
from runic.rag.documents.content import figure_name

if TYPE_CHECKING:
    from runic.rag.core.concurrency import BudgetGuard, ContentCache, RateLimiter
    from runic.rag.core.config import RagSettings
    from runic.rag.core.domain import Block, ParsedDocument
    from runic.rag.documents.ports import FigureDescriber

log = logging.getLogger(__name__)

__all__ = ["FigureDescriptions", "has_pictures"]

# About what a provider counts for one picture.
_PICTURE_TOKENS = 1_000


def has_pictures(document: ParsedDocument) -> bool:
    """Return whether *document* has a picture that nobody has described yet."""
    return any(map(_is_open, document.blocks))


class FigureDescriptions:
    """Asks the describer for every picture, and for equal ones only once."""

    def __init__(
        self,
        describer: FigureDescriber,
        *,
        settings: RagSettings,
        budget: BudgetGuard,
        rate_limiter: RateLimiter,
        cache: ContentCache,
    ) -> None:
        self._describer = describer
        self._settings = settings
        self._budget = budget
        self._rate_limiter = rate_limiter
        self._cache = cache

    def add_to(self, document: ParsedDocument) -> tuple[ParsedDocument, list[LeftOut]]:
        """Return *document* with descriptions, and the pictures that have none.

        An error that no other picture can avoid, e.g. a wrong key, is raised.
        """
        asked = {self._key(b): b for b in document.blocks if _is_open(b)}
        # Why no more calls are made, e.g. because the budget is used up.
        halted: list[str] = []

        def describe(item: tuple[str, Block]) -> str | LeftOut:
            try:
                return self._describe(*item, halted)
            except ExtractionError as exc:
                reason = str(exc)
            except BudgetExceededError as exc:
                reason = str(exc)
                halted.append(reason)
            except Exception as exc:
                halted.append(str(exc))
                raise
            return LeftOut(
                reason="picture that was not described",
                item=f"{figure_name(item[1])}: {reason}",
            )

        answers = parallel_map(
            describe, asked.items(), max_workers=self._settings.limits.concurrency
        )
        found = dict(zip(asked, answers, strict=True))
        left_out = [answer for answer in answers if isinstance(answer, LeftOut)]
        for missing in left_out:
            log.warning("%s: %s of %s", missing.reason, missing.item, document.source)
        blocks = [
            self._with(block, found[self._key(block)]) if _is_open(block) else block
            for block in document.blocks
        ]
        return document.model_copy(update={"blocks": blocks}), left_out

    def _with(self, block: Block, answer: str | LeftOut) -> Block:
        if isinstance(answer, LeftOut):
            return block
        return block.model_copy(
            update={"description": answer, "described_by": self._describer.model}
        )

    def _describe(self, key: str, block: Block, halted: list[str]) -> str:
        cached = self._cache.get(key)
        if cached is not None:
            return str(cached)
        self._check(halted)
        self._rate_limiter.acquire()
        # Another picture can have failed during the wait.
        self._check(halted)
        try:
            text = self._describer.describe(
                block.image or b"",
                block.image_type or "image/png",
                block.caption,
                block.headings,
            )
        except ExtractionError as exc:
            self._spend(exc.requests)
            raise
        self._spend(1, text)
        if not text.strip():
            raise ExtractionError("the model said nothing")
        self._cache.set(key, text)
        return text

    def _key(self, block: Block) -> str:
        """Name everything that the describer is shown, and the describer itself."""
        picture = hashlib.sha256(block.image or b"").hexdigest()
        place = [block.image_type or "", block.caption, *block.headings]
        return "\x1f".join(["figure", self._describer.fingerprint, picture, *place])

    def _check(self, halted: list[str]) -> None:
        if halted:
            raise BudgetExceededError(halted[0])
        self._budget.check()

    def _spend(self, requests: int, text: str = "") -> None:
        tokens = requests * _PICTURE_TOKENS + estimate_tokens(text)
        self._budget.spend(llm_calls=requests, tokens=tokens)


def _is_open(block: Block) -> bool:
    return bool(
        block.kind == "figure" and block.image and not block.description.strip()
    )
