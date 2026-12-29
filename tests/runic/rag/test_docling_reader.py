"""The Docling adapter: from a file or a ``DoclingDocument`` to the neutral layout.

Only the last test converts a PDF.  It needs the models of Docling and is skipped
without them, because a unit test must not download them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import docx
import pytest
from docling_core.types.doc import (
    BoundingBox,
    ContentLayer,
    CoordOrigin,
    DescriptionMetaField,
    DocItemLabel,
    DoclingDocument,
    PictureMeta,
    ProvenanceItem,
    Size,
    TableCell,
    TableData,
)
from pydantic import SecretStr, ValidationError
from pytest_httpserver import HTTPServer
from werkzeug import Request, Response

from runic.rag.adapters.readers import DoclingReader, DoclingSettings
from runic.rag.domain import LayoutItem
from runic.rag.exceptions import ConfigError, ReadingError
from runic.rag.layout import parsed_document
from tests.runic.rag.pdf_files import write_pdf


class _Converter:
    """Returns a document that was built by hand."""

    def __init__(self, document: DoclingDocument) -> None:
        self._document = document

    def convert(self, path: Path) -> DoclingDocument:  # noqa: ARG002 - one document
        return self._document


def _settings(**changes: Any) -> DoclingSettings:
    return DoclingSettings(_env_file=None, **changes)


def _items(document: DoclingDocument) -> list[LayoutItem]:
    reader = DoclingReader(_settings(), converter=_Converter(document))
    return reader.read("made-by-hand.pdf").items


def _read(tmp_path: Path, name: str, text: str) -> list[tuple[str, str]]:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    items = DoclingReader(_settings()).read(path).items
    return [(item.role, item.text or item.caption) for item in items]


# ── Text ─────────────────────────────────────────────────────────────────────


def test_a_formatted_sentence_is_one_paragraph(tmp_path: Path) -> None:
    text = "Do **not**, ever, touch `it` or [this](https://example.org)."
    assert _read(tmp_path, "a.md", text) == [
        ("paragraph", "Do not, ever, touch it or this.")
    ]


def test_a_word_document_keeps_its_headings_and_sentences(tmp_path: Path) -> None:
    file = docx.Document()
    file.add_heading("Manual", 0)
    file.add_heading("Safety", 1)
    paragraph = file.add_paragraph("Do ")
    paragraph.add_run("not").bold = True
    paragraph.add_run(" touch it.")
    file.save(str(tmp_path / "a.docx"))
    items = DoclingReader(_settings()).read(tmp_path / "a.docx").items
    assert [(i.role, i.text, i.level) for i in items] == [
        ("title", "Manual", None),
        ("heading", "Safety", 1),
        ("paragraph", "Do not touch it.", None),
    ]


def test_a_formatted_heading_is_one_heading(tmp_path: Path) -> None:
    assert _read(tmp_path, "a.md", "# T\n\n## A **bold** title\n\nText") == [
        ("title", "T"),
        ("heading", "A bold title"),
        ("paragraph", "Text"),
    ]


def test_a_list_shows_its_signs_and_depth(tmp_path: Path) -> None:
    text = "- one\n- a **bold** one\n  - below\n\n1. first\n2. second\n"
    assert _read(tmp_path, "a.md", text) == [
        ("list", "- one"),
        ("list", "- a bold one"),
        ("list", "  - below"),
        ("list", "1. first"),
        ("list", "2. second"),
    ]


def test_running_heads_and_notes_are_no_text() -> None:
    document = DoclingDocument(name="x")
    furniture = ContentLayer.FURNITURE
    document.add_text(DocItemLabel.PAGE_HEADER, "Pump", content_layer=furniture)
    document.add_text(DocItemLabel.TEXT, "Text")
    document.add_text(DocItemLabel.PAGE_FOOTER, "7", content_layer=furniture)
    document.add_text(DocItemLabel.TEXT, "Hidden", content_layer=ContentLayer.INVISIBLE)
    assert [(i.role, i.text) for i in _items(document)] == [
        ("page_header", "Pump"),
        ("paragraph", "Text"),
        ("page_footer", "7"),
    ]


# ── Pictures ─────────────────────────────────────────────────────────────────


def test_the_alt_text_of_a_picture_is_its_caption(tmp_path: Path) -> None:
    text = "![](a.png)\n\nNo caption.\n\n![The pump](b.png)\n\nNext."
    assert _read(tmp_path, "a.md", text) == [
        ("figure", ""),
        ("paragraph", "No caption."),
        ("figure", "The pump"),
        ("paragraph", "Next."),
    ]


def test_the_alt_text_of_a_picture_in_a_sentence_stays_there(tmp_path: Path) -> None:
    assert _read(tmp_path, "a.md", "Press the ![green](a.png) key.") == [
        ("paragraph", "Press the green key.")
    ]


def test_two_pictures_side_by_side_are_two_figures(tmp_path: Path) -> None:
    assert _read(tmp_path, "a.md", "![Left](a.png) ![Right](b.png)") == [
        ("figure", "Left"),
        ("figure", "Right"),
    ]


def test_a_caption_is_not_repeated_as_text(tmp_path: Path) -> None:
    html = (
        "<h1>T</h1><figure><img src='a.png'><figcaption>The pump</figcaption>"
        "</figure><p>Next.</p>"
    )
    assert _read(tmp_path, "a.html", html) == [
        ("title", "T"),
        ("figure", "The pump"),
        ("paragraph", "Next."),
    ]


def test_a_caption_that_docling_could_not_assign_keeps_its_role() -> None:
    document = DoclingDocument(name="x")
    document.add_text(DocItemLabel.CAPTION, "Pressures")
    assert [(i.role, i.text) for i in _items(document)] == [("caption", "Pressures")]


def test_a_description_by_a_model_is_kept_apart() -> None:
    document = DoclingDocument(name="x")
    picture = document.add_picture()
    picture.meta = PictureMeta(description=DescriptionMetaField(text="A blue pump"))
    (item,) = _items(document)
    assert (item.role, item.caption, item.description) == ("figure", "", "A blue pump")


# ── Tables ───────────────────────────────────────────────────────────────────


def test_a_table_with_formatted_cells_has_no_loose_text(tmp_path: Path) -> None:
    path = tmp_path / "a.md"
    path.write_text("| A | **B** x |\n|---|---|\n| 1 | `2` y |\n", encoding="utf-8")
    (table,) = DoclingReader(_settings()).read(path).items
    assert table.rows == (("A", "B x"), ("1", "2 y"))
    assert table.header_rows == 1


def test_all_header_rows_are_counted(tmp_path: Path) -> None:
    path = tmp_path / "a.html"
    path.write_text(
        "<table><tr><th colspan='2'>Pressure</th></tr><tr><th>in</th><th>out</th></tr>"
        "<tr><td>2</td><td>8</td></tr></table>",
        encoding="utf-8",
    )
    (table,) = DoclingReader(_settings()).read(path).items
    assert table.rows == (("Pressure", "Pressure"), ("in", "out"), ("2", "8"))
    assert table.header_rows == 2


def _cell(text: str, row: int) -> TableCell:
    return TableCell(
        text=text,
        start_row_offset_idx=row,
        end_row_offset_idx=row + 1,
        start_col_offset_idx=0,
        end_col_offset_idx=1,
    )


def test_a_footnote_stays_and_a_table_of_contents_goes() -> None:
    document = DoclingDocument(name="x")
    data = TableData(table_cells=[_cell("8 bar *", 0)], num_rows=1, num_cols=1)
    table = document.add_table(data)
    note = document.add_text(DocItemLabel.FOOTNOTE, "* at 20 degrees", parent=table)
    table.footnotes.append(note.get_ref())
    document.add_table(data, label=DocItemLabel.DOCUMENT_INDEX)
    assert [(i.role, i.text) for i in _items(document)] == [
        ("table", ""),
        ("paragraph", "* at 20 degrees"),
    ]


# ── Places ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("box", "expected"),
    [
        (BoundingBox(l=60, t=80, r=300, b=160), (0.1, 0.1, 0.5, 0.2)),
        (
            BoundingBox(l=60, t=720, r=300, b=640, coord_origin=CoordOrigin.BOTTOMLEFT),
            (0.1, 0.1, 0.5, 0.2),
        ),
        (BoundingBox(l=-3, t=80, r=612, b=160), (0.0, 0.1, 1.0, 0.2)),
    ],
)
def test_a_position_is_a_share_of_the_page(
    box: BoundingBox, expected: tuple[float, ...]
) -> None:
    document = DoclingDocument(name="x")
    document.add_page(page_no=3, size=Size(width=600, height=800))
    place = ProvenanceItem(page_no=3, bbox=box, charspan=(0, 4))
    document.add_text(DocItemLabel.TEXT, "Text", prov=place)
    (item,) = _items(document)
    assert item.page == 3
    assert item.bbox == pytest.approx(expected)


def test_a_place_without_the_size_of_the_page_has_no_position() -> None:
    document = DoclingDocument(name="x")
    place = ProvenanceItem(
        page_no=2, bbox=BoundingBox(l=1, t=1, r=2, b=2), charspan=(0, 4)
    )
    document.add_text(DocItemLabel.TEXT, "Text", prov=place)
    (item,) = _items(document)
    assert (item.page, item.bbox) == (2, None)


# ── Settings, fingerprint and errors ─────────────────────────────────────────


def test_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _settings().mode == "local"
    assert _settings().ocr is False
    monkeypatch.setenv("RUNIC_DOCLING_OCR", "true")
    monkeypatch.setenv("RUNIC_DOCLING_PAGE_RANGE", "[2, 5]")
    monkeypatch.setenv("RUNIC_RAG_FALKORDB_GRAPH", "other")
    assert _settings().ocr is True
    assert _settings().page_range == (2, 5)


def test_pages_are_counted_from_one() -> None:
    with pytest.raises(ValidationError):
        _settings(page_range=(0, 2))


def test_the_fingerprint_names_what_changes_the_result() -> None:
    plain = DoclingReader(_settings()).fingerprint
    server = {"mode": "server", "server_url": "http://localhost:5001"}
    others = [{"ocr": True}, {"page_range": (1, 2)}, server]
    prints = {DoclingReader(_settings(**other)).fingerprint for other in others}
    assert len(prints | {plain}) == 4
    key = DoclingReader(_settings(**server, api_key=SecretStr("k-123"))).fingerprint
    assert "k-123" not in key


def test_an_unfinished_conversion_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "empty.docx"
    path.write_bytes(b"")
    with pytest.raises(ReadingError, match=r"empty\.docx"):
        DoclingReader(_settings()).read(path)


def test_a_missing_file_is_a_reading_error(tmp_path: Path) -> None:
    with pytest.raises(ReadingError, match=r"gone\.html"):
        DoclingReader(_settings()).read(tmp_path / "gone.html")


# ── docling-serve ────────────────────────────────────────────────────────────

_CONVERT = "/v1/convert/file"


class _Service:
    """Answers like docling-serve and keeps what was sent."""

    def __init__(
        self, status: str = "success", errors: list[Any] | None = None
    ) -> None:
        self._status = status
        self._errors = errors or []
        self.file: tuple[str | None, bytes] = (None, b"")
        self.form: dict[str, list[str]] = {}
        self.api_key: str | None = None

    def __call__(self, request: Request) -> Response:
        upload = request.files["files"]
        self.file = (upload.filename, upload.read())
        self.form = request.form.to_dict(flat=False)
        self.api_key = request.headers.get("X-Api-Key")
        document = DoclingDocument(name="served")
        document.add_text(DocItemLabel.TEXT, "Served text")
        answer = {
            "document": {"json_content": document.export_to_dict()},
            "status": self._status,
            "errors": self._errors,
        }
        return Response(json.dumps(answer), content_type="application/json")


@pytest.fixture
def report(tmp_path: Path) -> Path:
    path = tmp_path / "report.pdf"
    path.write_bytes(b"%PDF fake")
    return path


def _served(httpserver: HTTPServer, service: _Service, **changes: Any) -> DoclingReader:
    httpserver.expect_request(_CONVERT, method="POST").respond_with_handler(service)
    url = httpserver.url_for("/")
    return DoclingReader(_settings(mode="server", server_url=url, **changes))


def test_the_service_reads_the_file(httpserver: HTTPServer, report: Path) -> None:
    service = _Service()
    items = _served(httpserver, service, page_range=(2, 3)).read(report).items
    assert [(i.role, i.text) for i in items] == [("paragraph", "Served text")]
    assert service.file == ("report.pdf", b"%PDF fake")
    assert service.form["to_formats"] == ["json"]
    assert service.form["do_ocr"] == ["false"]
    assert service.form["do_pdf_heading_hierarchy"] == ["true"]
    assert service.form["page_range"] == ["2", "3"]
    assert service.api_key is None


def test_the_service_gets_the_api_key(httpserver: HTTPServer, report: Path) -> None:
    service = _Service()
    _served(httpserver, service, api_key=SecretStr("k-123")).read(report)
    assert service.api_key == "k-123"


def test_a_failed_conversion_names_the_reason(
    httpserver: HTTPServer, report: Path
) -> None:
    service = _Service("partial_success", [{"error_message": "page 3 is broken"}])
    with pytest.raises(ReadingError, match=r"report\.pdf.*page 3 is broken"):
        _served(httpserver, service).read(report)


def test_an_error_of_the_service_is_a_reading_error(
    httpserver: HTTPServer, report: Path
) -> None:
    httpserver.expect_request(_CONVERT).respond_with_data("boom", status=500)
    settings = _settings(mode="server", server_url=httpserver.url_for("/"))
    with pytest.raises(ReadingError, match=r"report\.pdf.*500"):
        DoclingReader(settings).read(report)


def test_a_wrong_server_setting_is_a_config_error(report: Path) -> None:
    with pytest.raises(ConfigError, match="RUNIC_DOCLING_SERVER_URL"):
        DoclingReader(_settings(mode="server")).read(report)
    key = {"api_key": SecretStr("k"), "server_url": "http://docling.example:5001"}
    with pytest.raises(ConfigError, match="https"):
        DoclingReader(_settings(mode="server", **key)).read(report)


# ── A PDF with the models of Docling ─────────────────────────────────────────


@pytest.mark.docling_models
def test_a_pdf_keeps_its_pages(tmp_path: Path) -> None:
    path = tmp_path / "two.pdf"
    write_pdf(path, ["The first page has a sentence.", "The second page has one."])
    document = parsed_document(DoclingReader(_settings()).read(path), source="two.pdf")
    assert [(b.page, b.text) for b in document.blocks] == [
        (1, "The first page has a sentence."),
        (2, "The second page has one."),
    ]
    second = DoclingReader(_settings(page_range=(2, 2))).read(path)
    assert [item.page for item in second.items] == [2]
