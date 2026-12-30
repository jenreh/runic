"""The port for readers: who is asked for a file, and what every reader must do.

The tests in :class:`TestEveryReader` run with Docling and with a reader that
behaves like a cloud service.  A new adapter belongs into ``READERS`` as well.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

import runic.rag
import runic_docling
from runic.rag.core.concurrency import ContentCache
from runic.rag.core.domain import DocumentLayout, LayoutItem
from runic.rag.core.exceptions import ConfigError, ReadingError
from runic.rag.documents.layout import parsed_document
from runic.rag.documents.parsing import parse_markdown, parse_text, read_document
from runic.rag.documents.ports import (
    DocumentReader,
)
from runic.rag.documents.readers import make_reader
from runic_docling import DoclingReader
from tests.runic.rag.fakes import CloudReader

MANUAL = """<html><head><title>Page</title></head><body>
<h1>Pump P-100</h1>
<p>Intro with <b>one</b> word in bold.</p>
<h2>1 Safety</h2>
<p>Switch it off.</p>
<h2>2 Data</h2>
<h3>2.1 Pressures</h3>
<ul><li>measured at 20 degrees</li><li>with water</li></ul>
<table><caption>Table 1: Pressures</caption>
<tr><th>Name</th><th>Bar</th></tr><tr><td>inlet</td><td>2</td></tr></table>
<p>The end.</p>
</body></html>"""

READERS = {"docling": DoclingReader, "cloud": CloudReader}


@pytest.fixture(params=READERS)
def reader(request: pytest.FixtureRequest) -> DocumentReader:
    return READERS[request.param]()


@pytest.fixture
def manual(tmp_path: Path) -> Path:
    path = tmp_path / "manual.html"
    path.write_text(MANUAL, encoding="utf-8")
    return path


class TestEveryReader:
    """What the rest of runic relies on, whoever reads the file."""

    def test_it_fulfils_the_port(self, reader: DocumentReader) -> None:
        assert isinstance(reader, DocumentReader)

    def test_it_knows_its_file_types(self, reader: DocumentReader) -> None:
        assert reader.supports("Folder/MANUAL.HTML")
        assert not reader.supports("archive.unknown")

    def test_its_fingerprint_is_stable(self, reader: DocumentReader) -> None:
        assert reader.fingerprint
        assert reader.fingerprint == type(reader)().fingerprint

    def test_the_items_are_in_reading_order(
        self, reader: DocumentReader, manual: Path
    ) -> None:
        texts = [item.text for item in reader.read(manual).items if item.text]
        found = [text for text in texts if text in MANUAL]
        assert found == sorted(found, key=MANUAL.index)
        assert "Intro with one word in bold." in texts

    def test_a_table_has_its_cells_and_header_rows(
        self, reader: DocumentReader, manual: Path
    ) -> None:
        (table,) = [i for i in reader.read(manual).items if i.role == "table"]
        assert table.rows == (("Name", "Bar"), ("inlet", "2"))
        assert table.header_rows == 1

    def test_the_file_becomes_the_same_document(
        self, reader: DocumentReader, manual: Path
    ) -> None:
        document = parsed_document(reader.read(manual), source="manual.html")
        assert document.title == "Pump P-100"
        pressures = ("Pump P-100", "2 Data", "2.1 Pressures")
        assert [(b.headings, b.kind, b.text) for b in document.blocks] == [
            (("Pump P-100",), "heading", "Pump P-100"),
            (("Pump P-100",), "text", "Intro with one word in bold."),
            (("Pump P-100", "1 Safety"), "heading", "1 Safety"),
            (("Pump P-100", "1 Safety"), "text", "Switch it off."),
            (("Pump P-100", "2 Data"), "heading", "2 Data"),
            (pressures, "heading", "2.1 Pressures"),
            (pressures, "text", "- measured at 20 degrees\n- with water"),
            (pressures, "table", "Name | Bar\ninlet | 2"),
            (pressures, "text", "The end."),
        ]
        (table,) = [block for block in document.blocks if block.kind == "table"]
        assert (table.caption, table.header_lines) == ("Table 1: Pressures", 1)

    def test_an_error_names_the_file_and_the_reason(
        self, reader: DocumentReader, tmp_path: Path
    ) -> None:
        broken = tmp_path / "broken.pdf"
        broken.write_bytes(b"no pdf")
        with pytest.raises(ReadingError, match=r"broken\.pdf.+\w"):
            reader.read(broken)


# ── Which reader is asked ────────────────────────────────────────────────────


def test_docling_is_the_default_reader() -> None:
    assert isinstance(make_reader(), DoclingReader)


def test_an_unknown_reader_is_a_config_error() -> None:
    with pytest.raises(ConfigError, match=r"unknown.*docling"):
        make_reader("unknown")


def test_plain_text_needs_no_reader(tmp_path: Path) -> None:
    path = tmp_path / "note.TXT"
    path.write_text("Just   text", encoding="utf-8")
    reader = CloudReader(suffixes=(".txt",))
    document = read_document(path, reader=reader)
    assert [block.text for block in document.blocks] == ["Just text"]
    assert reader.calls == 0


def test_each_paragraph_of_a_plain_text_is_a_block() -> None:
    document = parse_text("One.\nStill one.\n \n\n  Two.\n\n", source="a.txt")
    assert [(b.kind, b.text) for b in document.blocks] == [
        ("text", "One.\nStill one."),
        ("text", "  Two."),
    ]
    assert parse_text(" \n\n ", source="a.txt").blocks == []


def test_docling_reads_what_the_chosen_reader_does_not_support(tmp_path: Path) -> None:
    path = tmp_path / "note.md"
    path.write_text("# Title\n\nText", encoding="utf-8")
    reader = CloudReader(suffixes=(".pdf",))
    document = read_document(path, reader=reader)
    assert (document.title, reader.calls) == ("Title", 0)


def test_a_file_that_no_reader_knows_is_read_as_text(tmp_path: Path) -> None:
    path = tmp_path / "server.conf"
    path.write_text("port = 1", encoding="utf-8")
    assert read_document(path, reader=CloudReader()).blocks[0].text == "port = 1"


def test_a_binary_file_that_no_reader_knows_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "data.bin"
    path.write_bytes(b"\xff\xfe\x00\x81")
    with pytest.raises(ReadingError, match=r"data\.bin"):
        read_document(path, reader=CloudReader())


def test_markdown_text_is_read_like_a_markdown_file() -> None:
    document = parse_markdown("# Title\n\n## Part\n\nText", source="notes/a.md")
    assert (document.source, document.title) == ("notes/a.md", "Title")
    assert document.blocks[-1].headings == ("Title", "Part")
    assert parse_markdown("Text", source="a.md", title="Mine").title == "Mine"


# ── The cache ────────────────────────────────────────────────────────────────


@pytest.fixture
def cache(tmp_path: Path) -> ContentCache:
    return ContentCache(tmp_path / "cache")


def test_a_file_is_read_only_once(manual: Path, cache: ContentCache) -> None:
    reader = CloudReader()
    first = read_document(manual, reader=reader, cache=cache)
    assert read_document(manual, reader=reader, cache=cache) == first
    assert reader.calls == 1


def test_a_copy_of_a_file_keeps_its_own_source(
    manual: Path, cache: ContentCache
) -> None:
    reader = CloudReader()
    read_document(manual, reader=reader, cache=cache)
    copy = manual.rename(manual.with_name("copy.html"))
    assert read_document(copy, reader=reader, cache=cache).source == str(copy)
    assert reader.calls == 1


def test_a_changed_file_is_read_again(manual: Path, cache: ContentCache) -> None:
    reader = CloudReader()
    read_document(manual, reader=reader, cache=cache)
    manual.write_text("<p>New</p>", encoding="utf-8")
    document = read_document(manual, reader=reader, cache=cache)
    assert [block.text for block in document.blocks] == ["New"]


def test_a_changed_reader_reads_again(manual: Path, cache: ContentCache) -> None:
    read_document(manual, reader=CloudReader(), cache=cache)
    newer = CloudReader(version="2")
    read_document(manual, reader=newer, cache=cache)
    assert newer.calls == 1


# ── Docling stays behind the port ────────────────────────────────────────────


def _imports_docling(package: Path) -> bool:
    return any(
        name.split(".")[0] in {"docling", "docling_core"}
        for path in package.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        for name in _imported(node)
    )


def test_only_the_add_on_imports_docling() -> None:
    assert _imports_docling(Path(runic_docling.__path__[0]))
    assert not _imports_docling(Path(runic.rag.__path__[0]))


def _imported(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    return [node.module or ""] if isinstance(node, ast.ImportFrom) else []


def test_docling_and_torch_load_only_when_a_file_is_read() -> None:
    code = """
import sys
from runic.rag import GraphRAG, RagSettings
from runic_docling import DoclingReader
from runic.rag.documents.parsing import parse_text
DoclingReader().supports("a.pdf")
parse_text("text", source="a.txt")
print([name for name in ("docling", "docling_core", "torch") if name in sys.modules])
"""
    result = subprocess.run(  # noqa: S603 - our own code
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "[]"


def test_the_neutral_types_name_no_reader() -> None:
    fields = {*LayoutItem.model_fields, *DocumentLayout.model_fields}
    assert not [name for name in fields if "docling" in name]
