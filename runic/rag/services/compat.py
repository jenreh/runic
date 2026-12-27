"""Check that the stored vectors fit the embedder."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

__all__ = ["StoredModelCheck"]


class StoredModelCheck:
    """Warn once if passages were embedded by another model.

    Vectors of different models cannot be compared, and nothing else fails when
    their dimensions happen to match.  A store without ``embedding_models`` is
    not checked.
    """

    def __init__(self, store: object, model: str) -> None:
        self._store = store
        self._model = model
        self._done = False

    def run(self) -> None:
        """Read the stored model names on the first call."""
        if self._done:
            return
        self._done = True
        read = getattr(self._store, "embedding_models", None)
        if read is None:
            return
        try:
            others = sorted(set(read()) - {self._model})
        except Exception:  # noqa: BLE001 - a check must not stop the pipeline
            log.debug("Could not read the stored embedding models", exc_info=True)
            return
        if others:
            log.warning(
                "Passages in this graph were embedded with %s, but the current "
                "model is %s. Search results will be wrong; ingest the documents "
                "into a new graph.",
                ", ".join(others),
                self._model,
            )
