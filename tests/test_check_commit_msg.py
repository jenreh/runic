"""Tests for the Conventional Commit check used by the hook and CI."""

from __future__ import annotations

import pytest

from scripts.check_commit_msg import problems_of


@pytest.mark.parametrize(
    "message",
    [
        "feat: add index",
        "fix(#3): resolve issue",
        "chore(deps): bump uv",
        "refactor(ogm)!: drop alias\n\nBREAKING CHANGE: alias() is gone",
        "Merge pull request #1 from x/y",
    ],
)
def test_accepts_valid_messages(message: str) -> None:
    assert problems_of(message) == []


@pytest.mark.parametrize(
    "message",
    ["doc: upgrade notes", "add index", "feat: x\n\nBreaking change: y"],
)
def test_rejects_invalid_messages(message: str) -> None:
    assert problems_of(message)
