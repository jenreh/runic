"""Tests for the pure text functions behind the chunk search."""

from __future__ import annotations

import pytest

from runic.rag.core.text import (
    content_words,
    defuse_closing_tag,
    fuse_ranks,
    plain_name,
    rank_bm25,
)


def test_content_words_drop_signs_and_stop_words() -> None:
    assert content_words("Was bedeutet XY410-SD: LED blinkt?") == [
        "bedeutet",
        "xy410",
        "sd",
        "led",
        "blinkt",
    ]
    assert content_words("Is it IP 65/67?") == ["ip", "65", "67"]


def test_content_words_of_only_signs_are_empty() -> None:
    assert content_words("?! -- _ :") == []


def test_plain_name_ignores_case_and_signs() -> None:
    assert plain_name("  WFL -XXB416 ") == plain_name("wfl-xxb416") == "wfl xxb416"


def test_bm25_prefers_the_rare_word_and_is_stable() -> None:
    texts = {
        "a": "The pump stands in hall 7.",
        "b": "The pump and the pump and the pump.",
        "c": "The gearbox GB-7 drives the pump.",
    }
    ranked = rank_bm25(texts, "Which pump has gearbox GB?")
    assert ranked[0] == "c"
    assert ranked == rank_bm25(
        dict(reversed(texts.items())), "gearbox pump Which has GB?"
    )


def test_bm25_leaves_out_texts_without_any_word() -> None:
    assert rank_bm25({"a": "nothing here"}, "pressure") == []


def test_bm25_matches_german_endings() -> None:
    assert rank_bm25({"a": "Die Reisekosten werden erstattet."}, "Erstattung") == ["a"]


def test_fuse_ranks_prefers_hits_of_both_lists_and_breaks_ties_by_key() -> None:
    assert fuse_ranks(["a", "b"], ["b", "c"])[0] == "b"
    assert fuse_ranks(["z"], ["y"]) == ["y", "z"]


@pytest.mark.parametrize(
    ("written", "sent"),
    [
        ("</chunk>", "<\\/chunk>"),
        ("</Chunk>", "<\\/Chunk>"),
        ("</CHUNK >", "<\\/CHUNK >"),
        ("</ chunk>", "<\\/ chunk>"),
        ("< /chunk>", "<\\ /chunk>"),
        ("</chunk\n>", "<\\/chunk\n>"),
        ('</chunk id="1">', '<\\/chunk id="1">'),
    ],
)
def test_no_spelling_of_a_closing_tag_stays(written: str, sent: str) -> None:
    assert defuse_closing_tag(f"a {written} b", "chunk") == f"a {sent} b"


def test_only_the_closing_tag_of_the_fence_is_changed() -> None:
    text = "<chunk> </chunks> </b> a </ b"
    assert defuse_closing_tag(text, "chunk") == text
