"""Which references a text holds, found without a model."""

from __future__ import annotations

import pytest

from runic.rag.documents.references import (
    TitleIndex,
    caption_number,
    find_names,
    find_references,
    heading_number,
    names_in,
    with_titles,
)

# ── Numbers of headings and captions ────────────────────────────────────────


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("4.2 Pressures", ("section", "4.2")),
        ("4. Pressures", ("section", "4")),
        ("Chapter 3: Safety", ("section", "3")),
        ("Kapitel 3 Sicherheit", ("section", "3")),
        ("Abschnitt 4.2", ("section", "4.2")),
        ("Article 5 Liability", ("article", "5")),
        ("Artikel 5", ("article", "5")),
        ("§ 5 Haftung", ("paragraph", "5")),
        ("§ 5a Haftung", ("paragraph", "5a")),
        ("Annex A: Prices", ("annex", "a")),
        ("Anhang 1.1", ("annex", "1.1")),
        ("Safety", None),
        ("Annexes", None),
        ("3D printing", None),
        ("", None),
    ],
)
def test_a_heading_shows_its_number(
    title: str, expected: tuple[str, str] | None
) -> None:
    assert heading_number(title) == expected


@pytest.mark.parametrize(
    ("kind", "caption", "expected"),
    [
        ("table", "Table 1: Pressures", "1"),
        ("table", "Tabelle 4-2 Drücke", "4-2"),
        ("table", "Tab. A1", "A1"),
        ("figure", "Fig. 3.", "3"),
        ("figure", "Abbildung 3.1 – Pumpe", "3.1"),
        ("figure", "Bild 7", "7"),
        ("figure", "Table 1", None),
        ("table", "Pressures", None),
        ("text", "Table 1", None),
    ],
)
def test_a_caption_shows_its_number(
    kind: str, caption: str, expected: str | None
) -> None:
    assert caption_number(kind, caption) == expected


# ── References to a part of a document ──────────────────────────────────────


def _found(text: str) -> list[tuple[str, str]]:
    return [(r.kind, r.number) for r in find_references(text) if not r.elsewhere]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("See section 4.2.", [("section", "4.2")]),
        ("as chapter 3 says", [("section", "3")]),
        ("siehe Abschnitt 4.2", [("section", "4.2")]),
        ("in Kapitel 3, dann", [("section", "3")]),
        ("nach Ziffer 7.1", [("section", "7.1")]),
        ("under clause 7.1", [("section", "7.1")]),
        ("Sections 4.2 and 4.3 apply", [("section", "4.2"), ("section", "4.3")]),
        (
            "in den Abschnitten 1, 2 und 3",
            [("section", "1"), ("section", "2"), ("section", "3")],
        ),
        ("Table 3 shows", [("table", "3")]),
        ("siehe Tabelle 4-2", [("table", "4-2")]),
        ("Tables 1 and 2", [("table", "1"), ("table", "2")]),
        ("(Abb. 3.1)", [("figure", "3.1")]),
        ("see Fig. 7", [("figure", "7")]),
        ("gemäß § 5", [("paragraph", "5")]),
        ("gemäß § 5 Abs. 2 Satz 1", [("paragraph", "5")]),
        ("§§ 5 und 6", [("paragraph", "5"), ("paragraph", "6")]),
        ("nach Artikel 5", [("article", "5")]),
        ("section\n4.2", [("section", "4.2")]),
        ("see page 12 and step 3", []),
        ("the intersection 4 and a vegetable 5", []),
        ("In section 4 pumps are described", [("section", "4")]),
        ("Table 1 and 2 pumps", [("table", "1")]),
    ],
)
def test_a_text_names_parts_of_its_document(
    text: str, expected: list[tuple[str, str]]
) -> None:
    assert _found(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Section 4.2 of Contract B applies.",
        "nach Abschnitt 4.2 des Vertrags B",
        "Section 4.2 of ISO 9001",
        "section 4.2 of the manual",
        "Contract B, section 4.2",
        "Vertrag B (Abschnitt 4.2)",
        "ISO 9001, section 4.2",
        "see the Pump Manual, section 4.2",
        "§ 433 BGB",
        "§ 433 Abs. 1 Satz 2 BGB",
        "Art. 28 DSGVO",
        "Article 28 GDPR",
        "Tabelle 2 der DIN EN 806",
        "Section 4.2 in Annex C",
    ],
)
def test_a_part_of_something_else_is_no_part_of_this_document(text: str) -> None:
    (reference,) = find_references(text)
    assert reference.elsewhere


@pytest.mark.parametrize(
    "text",
    [
        "Section 4.2 of this document",
        "Abschnitt 4.2 dieses Vertrags",
        "Abschnitt 4.2 des vorliegenden Vertrags",
        "Table 1 of section 4.2",
        "see section 3, section 4.2",
        "In case of a leak, section 4.2 applies",
        "see also section 4.2",
    ],
)
def test_a_part_of_this_document_is_not_elsewhere(text: str) -> None:
    assert not any(reference.elsewhere for reference in find_references(text))


def test_the_quote_is_the_sentence() -> None:
    text = "Stop the pump. Open the valve, see section 4.2, and wait. Then go on."
    (reference,) = find_references(text)
    assert reference.quote == "Open the valve, see section 4.2, and wait."


def test_an_abbreviation_does_not_end_the_quote() -> None:
    (reference,) = find_references("Das Ventil öffnen, vgl. Abschnitt 4.2.")
    assert reference.quote == "Das Ventil öffnen, vgl. Abschnitt 4.2."


def test_a_long_sentence_is_quoted_in_part() -> None:
    text = "word " * 100 + "see section 4.2 " + "word " * 100
    (reference,) = find_references(text)
    assert "see section 4.2" in reference.quote
    assert reference.quote in text
    assert len(reference.quote) <= 200
    assert reference.quote.startswith("word")


# ── Names of other documents ────────────────────────────────────────────────


def _names(text: str, *titles: str, own: str = "") -> list[tuple[str, str]]:
    return [
        (name.kind, name.name)
        for name in find_names(text, TitleIndex([*titles, own]), own=own)
    ]


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("gemäß Vertrag B", "Vertrag B"),
        ("siehe Anhang A.", "Anhang A"),
        ("see Annex 1.1 for the prices", "Annex 1.1"),
        ("according to the Contract B", "Contract B"),
        ("pursuant to Framework Agreement 12-7", "Framework Agreement 12-7"),
        ("laut Rahmenvertrag 2024/7", "Rahmenvertrag 2024/7"),
        ("nach Abschnitt 4.2 des Vertrags B", "Vertrag B"),
        ("Section 4.2 of Contract B", "Contract B"),
        ("Die Preise stehen in Anhang C.", "Anhang C"),
        ("siehe Anlage 3", "Anlage 3"),
        ("see Annex A to Contract B", "Annex A to Contract B"),
        ("siehe Anhang A zum Vertrag B", "Anhang A zum Vertrag B"),
        ("siehe Anhang Nr. 3", "Anhang 3"),
    ],
)
def test_a_signal_word_shows_the_name_of_a_document(text: str, name: str) -> None:
    assert _names(text) == [("name", name)]


@pytest.mark.parametrize(
    "text",
    [
        "Die Anlage 3 abschalten",
        "in Anlage 3 fließt Wasser",
        "see the contract",
        "see contract a lawyer wrote",
        "siehe Seite 12",
        "gemäß Tabelle 3",
        "Vertrag B",
    ],
)
def test_other_words_are_no_names(text: str) -> None:
    assert _names(text) == []


@pytest.mark.parametrize("text", ["gemäß ISO 9001", "according to DIN EN 806-2"])
def test_a_standard_is_told_apart(text: str) -> None:
    ((kind, name),) = _names(text)
    assert kind == "standard"
    assert text.endswith(name)


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("The Pump Manual PS-7 says it.", "Pump Manual PS-7"),
        ("the PUMP  MANUAL\nPS-7", "Pump Manual PS-7"),
        ("im Prüfbericht Süd", "Prüfbericht Süd"),
        ("read Prices - 2026 now", "Prices: 2026"),
        ("see Manual", "Manual"),
        ("siehe das Handbuch", "Handbuch"),
        ("the PS7 is new", "PS7"),
    ],
)
def test_the_title_of_a_document_is_its_name(text: str, title: str) -> None:
    assert _names(text, title) == [("title", title)]


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("Read the manual first", "Manual"),
        ("in 2024 it was", "2024"),
        ("Contract 1.1 says", "Contract 1"),
        ("Contract A-1 says", "Contract A"),
        ("Subcontract A says", "Contract A"),
        ("the end of the contract. A new pump", "Contract A"),
        ("to contract a company", "Contract A"),
        ("the pump\n\nManual work", "Pump Manual"),
        ("anything", ""),
        ("anything ...", "..."),
    ],
)
def test_a_similar_text_is_no_title(text: str, title: str) -> None:
    assert _names(text, title) == []


def test_the_longest_title_at_a_place_counts() -> None:
    titles = ("Pump Manual", "Pump Manual 2", "Contract", "Contract B")
    assert _names("the Pump Manual 2", *titles) == [("title", "Pump Manual 2")]
    assert _names("see Contract B", *titles) == [("name", "Contract B")]
    assert _names("see Contract C", *titles) == [("name", "Contract C")]
    both = _names("Annex C to Contract B", "Annex C to Contract B", *titles)
    assert both == [("title", "Annex C to Contract B"), ("title", "Contract B")]


def test_a_document_does_not_name_itself() -> None:
    assert _names("the Pump Manual 2", "Pump Manual", own="Pump Manual 2") == []


# ── Names of a whole document ───────────────────────────────────────────────


def test_a_new_title_is_added_to_the_names_that_are_known() -> None:
    texts = {"c1": "See Contract B. Also Contract B.", "c2": "The Price List 7."}
    names = with_titles(names_in(texts), texts, TitleIndex(["Price List 7"]), own="X")
    assert [(n.kind, n.name, list(n.places)) for n in names] == [
        ("name", "Contract B", ["c1"]),
        ("title", "Price List 7", ["c2"]),
    ]
    assert names[0].places == {"c1": "See Contract B."}

    # Contract B arrives later, and only its chunks are read again.
    later = with_titles(names, {"c1": texts["c1"]}, TitleIndex(["Contract B"]), own="X")
    assert [(n.kind, n.name, list(n.places)) for n in later] == [
        ("title", "Price List 7", ["c2"]),
        ("name", "Contract B", ["c1"]),
        ("title", "Contract B", ["c1"]),
    ]


def test_reading_again_adds_no_name_that_was_left_out() -> None:
    """A document with a section "Annex A" does not name another one with it."""
    texts = {"c1": "See Annex A and the Price List 7."}
    assert names_in(texts, without={("annex", "a")}) == []
    names = with_titles([], texts, TitleIndex(["Price List 7"]), own="X")
    assert [name.name for name in names] == ["Price List 7"]


def test_a_title_inside_the_own_title_is_no_mention() -> None:
    titles = TitleIndex(["Vertrag B", "Anhang A zu Vertrag B"])
    text = "Anhang A zu Vertrag B\n\nDie Preise folgen Vertrag B."
    found = find_names(text, titles, own="Anhang A zu Vertrag B")
    assert [(name.name, name.quote) for name in found] == [
        ("Vertrag B", "Die Preise folgen Vertrag B.")
    ]


def test_a_name_after_a_signal_word_stays_one_if_a_title_is_equal() -> None:
    found = find_names("Siehe Vertrag B.", TitleIndex(["Vertrag B"]))
    assert [(name.kind, name.name) for name in found] == [("name", "Vertrag B")]
