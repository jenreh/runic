"""The check for vectors of another embedding model (no database)."""

from __future__ import annotations

import logging

import pytest

from runic.rag.core.model_check import StoredModelCheck


class _Store:
    def __init__(self, *models: str) -> None:
        self.models = list(models)
        self.reads = 0

    def embedding_models(self) -> list[str]:
        self.reads += 1
        return self.models


def test_another_model_is_warned_about_once(caplog: pytest.LogCaptureFixture) -> None:
    store = _Store("old-model", "new-model")
    check = StoredModelCheck(store, "new-model")

    with caplog.at_level(logging.WARNING):
        check.run()
        check.run()

    assert store.reads == 1
    assert "old-model" in caplog.text


@pytest.mark.parametrize("store", [_Store(), _Store("new-model"), object()])
def test_a_fitting_or_unreadable_store_is_quiet(
    store: object, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        StoredModelCheck(store, "new-model").run()

    assert not caplog.text
