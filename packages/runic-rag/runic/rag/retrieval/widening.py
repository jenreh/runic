"""Shows the best hits of a question together with the text around them.

A hit can bring its neighbours, the targets of its references, its section, its chapter
and its whole document.  The most important chunks come first, until the text has as many
characters as the settings allow.  A chunk is never cut.
"""

from __future__ import annotations

from itertools import batched
from typing import TYPE_CHECKING, get_args

from runic.rag.core.domain import Widen
from runic.rag.core.exceptions import ConfigError
from runic.rag.retrieval.ports import ReferenceStore

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from runic.rag.core.config import RetrievalSettings
    from runic.rag.core.domain import ChunkHit
    from runic.rag.retrieval.ports import ChunkStore

__all__ = ["checked_step", "with_context"]

_STEPS: tuple[Widen, ...] = get_args(Widen.__value__)
# How many chunks are read at once, so that a long document is not read as a whole.
_BATCH = 50


def checked_step(widen: str) -> Widen:
    """Return *widen*, or raise a :class:`ValueError` if there is no such step."""
    for step in _STEPS:
        if step == widen:
            return step
    raise ValueError(f"Unknown step {widen!r}; expected one of {', '.join(_STEPS)}")


def with_context(
    store: ChunkStore,
    hits: Sequence[ChunkHit],
    settings: RetrievalSettings,
    widen: Widen,
    without: Collection[str] = (),
) -> list[ChunkHit]:
    """Return *hits* with the chunks around the best ones, in reading order.

    Each step up to *widen* adds what is closest to a hit first.  A chunk stands once, in
    the group of the first hit that has it.  No reference leads to a document in
    *without*.
    """
    shown = _Shown(store, settings.context_max_chars)
    if not shown.add(hits):
        return shown.in_groups(hits, {}, {})
    best = [hit.id for hit in hits[: max(0, settings.context_hits)]]
    around = store.chunks_around(
        best,
        before=settings.context_before,
        after=settings.context_after,
        page=settings.context_page,
        section=settings.context_section,
    )
    referenced: Mapping[str, list[str]] = {}
    if settings.context_references:
        if not isinstance(store, ReferenceStore):
            raise ConfigError(
                "This store does not support the setting context_references."
            )
        referenced = store.referenced_chunks(best, without=without)

    has_room = all(shown.read(_closest_first(key, around.get(key, []))) for key in best)
    has_room = has_room and all(shown.read(referenced.get(key, ())) for key in best)
    for step in _STEPS[1 : _STEPS.index(widen) + 1]:
        if not has_room or not best:
            break
        wider = store.chunks_around(best, **{step: True})
        has_room = all(
            shown.read(_closest_first(key, wider.get(key, []))) for key in best
        )
        around = {key: [*around.get(key, ()), *wider.get(key, ())] for key in best}
    return shown.in_groups(hits, around, referenced)


def _closest_first(hit: str, around: Sequence[str]) -> list[str]:
    """Sort the chunks *around* a hit, which are in reading order, by their distance."""
    if hit not in around:
        return []
    here = around.index(hit)
    places = sorted(range(len(around)), key=lambda n: (abs(n - here), -n))
    return [around[n] for n in places]


class _Shown:
    """The chunks that the model gets, up to a number of characters."""

    def __init__(self, store: ChunkStore, limit: int) -> None:
        self._store = store
        self._limit = limit
        self._length = 0
        self._chunks: dict[str, ChunkHit] = {}

    def add(self, chunks: Iterable[ChunkHit]) -> bool:
        """Add *chunks* up to the first one that is too long; return whether all fit.

        The very first one always fits, because an answer needs a text.
        """
        for chunk in chunks:
            if chunk.id in self._chunks:
                continue
            length = self._length + len(chunk.text)
            if self._chunks and 0 < self._limit < length:
                return False
            self._length = length
            self._chunks[chunk.id] = chunk
        return True

    def read(self, ids: Iterable[str]) -> bool:
        """Read the chunks *ids* and add them; return whether all fit."""
        new = [key for key in ids if key not in self._chunks]
        return all(
            self.add(self._store.get_chunks(list(some)))
            for some in batched(new, _BATCH, strict=False)
        )

    def in_groups(
        self,
        hits: Iterable[ChunkHit],
        around: Mapping[str, Iterable[str]],
        referenced: Mapping[str, Iterable[str]],
    ) -> list[ChunkHit]:
        """Return each chunk once: the group of each hit, and then what it refers to."""
        in_a_group = {key for ids in around.values() for key in ids}
        found: dict[str, ChunkHit] = {}
        for hit in hits:
            group = self._known({hit.id, *around.get(hit.id, ())})
            group.sort(key=lambda chunk: (chunk.seq, chunk.id))
            others = self._known(
                key for key in referenced.get(hit.id, ()) if key not in in_a_group
            )
            for chunk in [*group, *others]:
                scored = chunk.model_copy(update={"score": hit.score})
                found.setdefault(chunk.id, scored)
        return list(found.values())

    def _known(self, ids: Iterable[str]) -> list[ChunkHit]:
        return [self._chunks[key] for key in dict.fromkeys(ids) if key in self._chunks]
