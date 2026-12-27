"""Live integration test for the local Docling pipeline (opt-in).

Marked ``integration`` and gated behind ``pytest.importorskip("docling")`` so the
default unit run (no ``docling`` installed) skips it cleanly. When ``docling`` is
present it builds a real one-page PDF and asserts the in-process :class:`DoclingChunker`
returns non-empty, well-formed chunks — exercising the real ``DocumentConverter``
and ``HybridChunker`` end to end.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from runic_rag_docling import DoclingChunker, DoclingSettings

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.integration

# Skip the whole module unless docling is actually installed.
pytest.importorskip("docling")


def _one_page_pdf(tmp_path: Path) -> Path:
    """Write a one-page PDF with a line of text, without a PDF library."""
    text = "Runic Graph-RAG turns documents into a knowledge graph."
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
    ]
    body = b"%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n".encode("ascii")
    xref = "xref\n0 6\n0000000000 65535 f \n"
    xref += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    xref += f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF\n"
    path = tmp_path / "sample.pdf"
    path.write_bytes(body + xref.encode("ascii"))
    return path


def test_local_chunker_produces_non_empty_chunks(tmp_path: Path) -> None:
    """A real local Docling parse+chunk yields non-empty, source-tagged chunks."""
    pdf = _one_page_pdf(tmp_path)
    chunker = DoclingChunker(DoclingSettings(mode="local"))

    chunks = chunker.chunk_document(pdf)

    assert chunks, "expected at least one chunk from the one-page PDF"
    assert all(chunk.text.strip() for chunk in chunks)
    assert all(chunk.source == str(pdf) for chunk in chunks)
    assert [chunk.seq for chunk in chunks] == list(range(len(chunks)))
