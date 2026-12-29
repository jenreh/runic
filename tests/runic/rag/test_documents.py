"""Unit tests for reading plain text."""

from __future__ import annotations

from pathlib import Path

import pytest

from runic.rag.adapters.documents import load_text, normalize_whitespace

# ── normalize_whitespace ─────────────────────────────────────────────────────


def test_normalize_collapses_horizontal_runs() -> None:
    assert normalize_whitespace("a    b\t\tc") == "a b c"


def test_normalize_strips_outer_whitespace() -> None:
    assert normalize_whitespace("  \n  hello  \n  ") == "hello"


def test_normalize_collapses_blank_line_runs() -> None:
    assert normalize_whitespace("a\n\n\n\nb") == "a\n\nb"


def test_normalize_strips_trailing_spaces_per_line() -> None:
    assert normalize_whitespace("a   \nb   ") == "a\nb"


def test_normalize_empty_string() -> None:
    assert normalize_whitespace("") == ""


# ── load_text ────────────────────────────────────────────────────────────────


def test_load_text_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "doc.txt"
    path.write_text("Hello    world\n\n\n\nNext   paragraph\n", encoding="utf-8")
    assert load_text(path) == "Hello world\n\nNext paragraph"


def test_load_text_accepts_str_path(tmp_path: Path) -> None:
    path = tmp_path / "doc.txt"
    path.write_text("just text", encoding="utf-8")
    assert load_text(str(path)) == "just text"


def test_load_text_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_text(tmp_path / "nope.txt")
