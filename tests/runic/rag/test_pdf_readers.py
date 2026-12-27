"""Both PDF adapters fulfil the PdfReader port, and the choice is configurable."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from runic.rag.adapters.documents import load_pdf, load_pdf_pages, read_document
from runic.rag.adapters.pdf import (
    PyMuPDFReader,
    Pypdfium2Reader,
    _join_words,
    make_pdf_reader,
)
from runic.rag.config import RagSettings
from runic.rag.exceptions import ConfigError
from runic.rag.ports import PdfReader
from tests.runic.rag.pdf_files import write_pdf


class _StubReader:
    def read_pages(
        self,
        path: str | Path,
        *,
        first_page: int | None = None,
        last_page: int | None = None,
    ) -> list[tuple[int, str]]:
        return [(1, "stub    text")]


@pytest.fixture(params=[Pypdfium2Reader, PyMuPDFReader])
def reader(request: pytest.FixtureRequest) -> PdfReader:
    return request.param()


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    path = tmp_path / "multi.pdf"
    write_pdf(path, ["Alpha", "Bravo", "Charlie"])
    return path


def test_reader_fulfils_port(reader: PdfReader) -> None:
    assert isinstance(reader, PdfReader)


def test_reader_returns_numbered_pages(reader: PdfReader, pdf: Path) -> None:
    pages = load_pdf_pages(pdf, reader=reader)
    assert pages == [(1, "Alpha"), (2, "Bravo"), (3, "Charlie")]


def test_reader_bounds_pages(reader: PdfReader, pdf: Path) -> None:
    assert load_pdf_pages(pdf, first_page=2, last_page=99, reader=reader) == [
        (2, "Bravo"),
        (3, "Charlie"),
    ]
    assert load_pdf_pages(pdf, first_page=3, last_page=1, reader=reader) == []


@pytest.mark.parametrize(
    ("raw", "text"),
    [
        ("gebür\ufffetigen", "gebürtigen"),
        ("Audi\ufffeArchitektur", "Audi-Architektur"),
        ("A\ufffe4", "A-4"),
        ("end\ufffe", "end-"),
    ],
)
def test_broken_words_are_joined(raw: str, text: str) -> None:
    assert _join_words(raw) == text


def test_loaders_use_given_reader(pdf: Path) -> None:
    assert load_pdf(pdf, reader=_StubReader()) == "stub text"
    document = read_document(pdf, pdf_reader=_StubReader())
    assert [block.text for block in document.blocks] == ["stub text"]


def test_factory_default_is_permissive_backend() -> None:
    assert isinstance(make_pdf_reader(), Pypdfium2Reader)
    assert RagSettings(_env_file=None).pdf_backend == "pypdfium2"


def test_factory_selects_pymupdf() -> None:
    assert isinstance(make_pdf_reader("pymupdf"), PyMuPDFReader)


def test_backend_is_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RUNIC_RAG_PDF_BACKEND", "pymupdf")
    assert RagSettings(_env_file=None).pdf_backend == "pymupdf"


def test_factory_rejects_unknown_backend() -> None:
    with pytest.raises(ConfigError, match="nope"):
        make_pdf_reader("nope")


@pytest.mark.parametrize(
    ("reader_type", "module", "extra"),
    [
        (Pypdfium2Reader, "pypdfium2", "graphrag"),
        (PyMuPDFReader, "pymupdf", "graphrag-pymupdf"),
    ],
)
def test_missing_library_names_the_extra(
    monkeypatch: pytest.MonkeyPatch,
    pdf: Path,
    reader_type: type[PdfReader],
    module: str,
    extra: str,
) -> None:
    monkeypatch.setitem(sys.modules, module, None)
    with pytest.raises(ConfigError, match=extra):
        reader_type().read_pages(pdf)
