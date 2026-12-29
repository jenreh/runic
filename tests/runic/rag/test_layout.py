"""Rules that turn the layout of any reader into blocks. They need no library."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from runic.rag.domain import DocumentLayout, LayoutItem, ParsedDocument
from runic.rag.layout import parsed_document


def _parsed(*items: LayoutItem, source: str = "manual.pdf") -> ParsedDocument:
    return parsed_document(DocumentLayout(items=list(items)), source=source)


def _heading(text: str, level: int | None = None, page: int | None = 1) -> LayoutItem:
    return LayoutItem(role="heading", text=text, level=level, page=page)


def _text(text: str, page: int | None = 1) -> LayoutItem:
    return LayoutItem(role="paragraph", text=text, page=page)


def _paths(document: ParsedDocument) -> list[tuple[str, ...]]:
    return [block.headings for block in document.blocks]


# ── The neutral types ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "bbox", [(0.1, 0.2, 1.2, 0.4), (-0.1, 0.2, 0.3, 0.4), (72.0, 90.0, 300.0, 110.0)]
)
def test_a_position_is_given_as_shares_of_the_page(bbox: tuple[float, ...]) -> None:
    with pytest.raises(ValidationError):
        LayoutItem(role="paragraph", text="x", bbox=bbox)


def test_a_layout_with_a_picture_survives_the_cache() -> None:
    layout = DocumentLayout(
        items=[LayoutItem(role="figure", image=b"\x89PNG\xff", image_type="image/png")]
    )
    assert DocumentLayout.model_validate_json(layout.model_dump_json()) == layout


# ── Sections ─────────────────────────────────────────────────────────────────


def test_a_block_holds_the_text_of_one_section_with_its_heading() -> None:
    document = _parsed(
        LayoutItem(role="title", text="Pump"),
        _text("Intro.", page=None),
        _heading("Safety", 1, page=None),
        _text("Switch it off.", page=None),
        _text("Wait.", page=None),
        _heading("Fuse", 2, page=None),
        _text("Remove it.", page=None),
        _heading("Data", 1, page=None),
    )
    assert [(b.text, b.headings) for b in document.blocks] == [
        ("Pump\n\nIntro.", ("Pump",)),
        ("Safety\n\nSwitch it off.\n\nWait.", ("Pump", "Safety")),
        ("Fuse\n\nRemove it.", ("Pump", "Safety", "Fuse")),
        ("Data", ("Pump", "Data")),
    ]


def test_a_new_page_begins_a_new_block_in_the_same_section() -> None:
    document = _parsed(_heading("Safety", 1), _text("One."), _text("Two.", page=2))
    assert [(b.text, b.page, b.headings) for b in document.blocks] == [
        ("Safety\n\nOne.", 1, ("Safety",)),
        ("Two.", 2, ("Safety",)),
    ]


def test_the_items_of_a_list_stay_together() -> None:
    document = _parsed(
        _text("Tools:"),
        LayoutItem(role="list", text="- key", page=1),
        LayoutItem(role="list", text="  - size 8", page=1),
        _text("Begin."),
    )
    assert document.blocks[0].text == "Tools:\n\n- key\n  - size 8\n\nBegin."


# ── The title ────────────────────────────────────────────────────────────────


def test_the_first_title_names_the_document() -> None:
    items = [LayoutItem(role="title", text=name) for name in ("One", "Two")]
    assert _parsed(*items).title == "One"
    layout = DocumentLayout(items=items)
    assert parsed_document(layout, source="a.md", title="Mine").title == "Mine"


def test_the_file_names_a_document_without_a_title() -> None:
    assert _parsed(_text("x"), source="docs/pump.pdf").title == "pump"


def test_language_and_media_type_are_kept() -> None:
    layout = DocumentLayout(items=[_text("x")], language="de", media_type="text/html")
    document = parsed_document(layout, source="a.html")
    assert (document.language, document.media_type) == ("de", "text/html")


# ── What is not text of the document ─────────────────────────────────────────


def test_running_heads_and_page_numbers_are_left_out() -> None:
    document = _parsed(
        LayoutItem(role="page_header", text="Pump PS-7", page=1),
        _text("Text."),
        LayoutItem(role="page_footer", text="12", page=1),
    )
    assert [b.text for b in document.blocks] == ["Text."]


@pytest.mark.parametrize("sign", ["\t", " ........ ", " . . . . . . "])
def test_a_table_of_contents_is_left_out(sign: str) -> None:
    document = _parsed(
        _text(f"1 Safety{sign}3\n2 Technical data{sign}12"),
        LayoutItem(role="page_footer", text="ii", page=1),
        LayoutItem(role="list", text=f"Notes that no reader found{sign}14", page=2),
        _heading("1 Safety", 1, page=3),
        _heading("Technical  Data", 1, page=12),
    )
    assert [b.text for b in document.blocks] == ["1 Safety", "Technical Data"]


@pytest.mark.parametrize("sign", ["\t", " ........ "])
def test_data_that_looks_like_a_table_of_contents_stays(sign: str) -> None:
    lines = [f"Weight{sign}12", f"Order number{sign}4711"]
    document = _parsed(_heading("Data", 1), *map(_text, lines))
    assert document.blocks[0].text.splitlines()[2::2] == lines


def test_empty_items_are_left_out() -> None:
    assert _parsed(_text(" \ufeff "), LayoutItem(role="table")).blocks == []


# ── Headings ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("word", ["WARNUNG", "Caution!", "HINWEIS:"])
def test_a_signal_word_is_no_heading(word: str) -> None:
    document = _parsed(_heading("2 Setup", 1), _heading(word, 2), _text("Hot."))
    assert _paths(document) == [("2 Setup",)]
    assert document.blocks[0].text == f"2 Setup\n\n{word}\n\nHot."


@pytest.mark.parametrize("text", ["Close the valve first.", "• Close the valve"])
def test_a_sentence_on_a_page_is_no_heading(text: str) -> None:
    assert _paths(_parsed(_heading("2 Setup", 1), _heading(text, 1))) == [("2 Setup",)]


def test_a_heading_that_the_author_marked_may_be_a_sentence() -> None:
    document = _parsed(_heading("Close the valve first.", 1, page=None))
    assert _paths(document) == [("Close the valve first.",)]


def test_a_missing_level_comes_from_the_number() -> None:
    names = ["4 Data", "4.2 Pressure", "4.2.1 Inlet", "Remarks", "4.3 Weight", "5 Care"]
    assert _paths(_parsed(*map(_heading, names))) == [
        ("4 Data",),
        ("4 Data", "4.2 Pressure"),
        ("4 Data", "4.2 Pressure", "4.2.1 Inlet"),
        ("4 Data", "4.2 Pressure", "4.2.1 Inlet", "Remarks"),
        ("4 Data", "4.3 Weight"),
        ("5 Care",),
    ]


def test_a_number_that_does_not_follow_starts_no_chapter() -> None:
    document = _parsed(*map(_heading, ["3 Models", "33 kW version", "4 Data"]))
    assert _paths(document) == [
        ("3 Models",),
        ("3 Models", "33 kW version"),
        ("4 Data",),
    ]


def test_headings_without_level_and_number_stand_side_by_side() -> None:
    assert _paths(_parsed(*map(_heading, ["Safety", "Data"]))) == [
        ("Safety",),
        ("Data",),
    ]


# ── Tables, figures and their captions ───────────────────────────────────────

_ROWS = (("Name", "Bar"), ("in", "2"))


def _table(**changes: object) -> LayoutItem:
    fields = {"role": "table", "rows": _ROWS, "header_rows": 1, "page": 1}
    return LayoutItem.model_validate(fields | changes)


def test_a_table_is_a_block_of_its_own_after_its_caption() -> None:
    document = _parsed(_text("See below."), _table(caption="Table 1: Pressures"))
    assert [(b.kind, b.text) for b in document.blocks] == [
        ("text", "See below.\n\nTable 1: Pressures"),
        ("table", "Name | Bar\nin | 2"),
    ]


def test_a_line_break_in_a_cell_starts_no_new_row() -> None:
    document = _parsed(_table(rows=(("Name", "Bar"), ("in\nout", "2"))))
    assert document.blocks[0].text == "Name | Bar\nin out | 2"


@pytest.mark.parametrize(
    "line", ["Table 1: Pressures", "Tabelle 2.1 Drücke", "Tab. 3 – Drücke"]
)
def test_a_line_below_a_table_can_be_its_caption(line: str) -> None:
    document = _parsed(_table(), _text(line), _text("Next."))
    assert [b.text for b in document.blocks] == [line, "Name | Bar\nin | 2", "Next."]


def test_a_sentence_about_a_table_is_no_caption() -> None:
    sentence = "Table 1 shows the pressures that the pump reaches with a new filter."
    document = _parsed(_table(), _text(sentence))
    assert [b.text for b in document.blocks] == ["Name | Bar\nin | 2", sentence]


def test_the_line_between_two_tables_belongs_to_one_of_them() -> None:
    first, second = _table(), _table(rows=(("A", "B"), ("1", "2")))
    document = _parsed(
        _text("Table 1: One"), first, _text("Table 2: Two"), second, _text("End.")
    )
    assert [b.text for b in document.blocks] == [
        "Table 1: One",
        "Name | Bar\nin | 2",
        "Table 2: Two",
        "A | B\n1 | 2",
        "End.",
    ]


def test_a_caption_that_the_reader_found_needs_no_number() -> None:
    caption = LayoutItem(role="caption", text="Pressures", page=1)
    document = _parsed(_table(), caption)
    assert [b.text for b in document.blocks] == ["Pressures", "Name | Bar\nin | 2"]


def test_a_caption_without_a_table_or_figure_is_text() -> None:
    document = _parsed(_text("A."), LayoutItem(role="caption", text="Alone", page=1))
    assert document.blocks[0].text == "A.\n\nAlone"


def test_the_caption_of_a_figure_stays_in_the_text() -> None:
    figure = LayoutItem(role="figure", page=1)
    document = _parsed(_text("A."), figure, _text("Figure 1: The pump"), _text("B."))
    assert [b.text for b in document.blocks] == ["A.\n\nFigure 1: The pump\n\nB."]
