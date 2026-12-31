"""Tests for finding the words of the text that a model quoted almost exactly."""

from __future__ import annotations

import pytest

from runic.rag.extraction.quotes import find_quote

TEXT = (
    "4 Setup > 4.2 Valves\n"
    "Close the inlet valve, if the pump is running, before you open the housing. "
    "The seal must not be greased. Use keinen Reiniger. "
    "The test pressure of the housing is 16 bar. Pumps need an effective filter."
)


@pytest.mark.parametrize(
    ("quote", "found"),
    [
        # Case, signs and spaces do not count, and the quote stays as it is.
        ("THE SEAL must not be greased", "THE SEAL must not be greased"),
        ("", ""),
        # The model copies the label that stands before the headings.
        ("Section: 4 Setup > 4.2 Valves", "4 Setup > 4.2 Valves"),
        # Left out words come back, because the stored quote is one unbroken piece.
        (
            "Close the inlet valve... before you open the housing",
            "Close the inlet valve, if the pump is running, before you open the housing",
        ),
        ("The seal […] greased", "The seal must not be greased"),
        # Spelling
        ("Close the inlett valve", "Close the inlet valve"),
        ("The test presure of the housings", "The test pressure of the housing"),
    ],
)
def test_the_words_of_the_text_are_found(quote: str, found: str) -> None:
    assert find_quote(quote, TEXT) == found


@pytest.mark.parametrize(
    "quote",
    [
        "The pump stands in hall 7",
        # One part is invented, or the parts stand in another order.
        "Close the inlet valve... and call the service",
        "before you open the housing... Close the inlet valve",
        # A left out or changed word can turn the meaning around.
        "The seal must be greased",
        "The seal must now be greased",
        "Use einen Reiniger",
        "The test pressure of the housing is 18 bar",
        "Pumps need an ineffective filter",
        "...",
        "Section:",
    ],
)
def test_a_quote_that_says_something_else_is_not_found(quote: str) -> None:
    assert find_quote(quote, TEXT) is None


def test_parts_far_from_each_other_are_not_one_quote() -> None:
    text = "The pump starts. " + "Another sentence follows here. " * 30 + "It stops."
    assert find_quote("The pump starts... It stops.", text) is None


def test_letters_that_fold_into_two_keep_their_place() -> None:
    text = "Straße: eﬀective ﬁlters. The end."
    assert find_quote("Strasse... The end", text) == "Straße: eﬀective ﬁlters. The end"
