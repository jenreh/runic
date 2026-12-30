"""How a hit is widened to its section, its chapter and its document."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from runic.rag.core.config import RagSettings
from runic.rag.core.domain import (
    Answer,
    Block,
    ChunkHit,
    Extraction,
    ParsedDocument,
    RetrievalContext,
)
from runic.rag.core.exceptions import ConfigError
from runic.rag.facade import GraphRAG
from runic.rag.ontology.ontology import Ontology
from runic.rag.retrieval.widening import with_context
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

# ── The order and the limit ─────────────────────────────────────────────────


def _hit(number: int, score: float = 1.0, source: str = "a") -> ChunkHit:
    text = "x" * 10
    return ChunkHit(
        id=f"{source}{number}", text=text, source=source, seq=number, score=score
    )


class _Chunks:
    """Ten chunks of ten characters in the documents a and b.

    The section of a chunk has two chunks, and its chapter five.
    """

    size = 10

    def __init__(self, references: dict[str, list[str]] | None = None) -> None:
        self.references = references or {}
        self.read: list[str] = []

    def get_chunks(self, ids: list[str]) -> list[ChunkHit]:
        self.read += ids
        return [_hit(int(key[1:]), source=key[0]) for key in ids]

    def chunks_around(self, ids: list[str], **steps: Any) -> dict[str, list[str]]:
        around = {}
        for key in ids:
            here, near = int(key[1:]), {int(key[1:])}
            near |= {here - n for n in range(steps.get("before", 0) + 1)}
            near |= {here + n for n in range(steps.get("after", 0) + 1)}
            for name, size in (("section", 2), ("chapter", 5), ("document", self.size)):
                if steps.get(name):
                    near |= {n for n in range(self.size) if n // size == here // size}
            around[key] = [f"{key[0]}{n}" for n in sorted(near) if 0 <= n < self.size]
        return around

    def referenced_chunks(
        self, ids: list[str], *, without: Any = ()
    ) -> dict[str, list[str]]:
        found = {key: self.references[key] for key in ids if key in self.references}
        return {
            key: [c for c in chunks if c[0] not in without]
            for key, chunks in found.items()
        }


def _shown(
    hits: list[ChunkHit], store: _Chunks | None = None, **changes: Any
) -> list[str]:
    without = changes.pop("without", ())
    settings = RagSettings(_env_file=None, retrieval=changes).retrieval
    level = changes.get("widen", "none")
    found = with_context(store or _Chunks(), hits, settings, level, without)  # ty: ignore[invalid-argument-type]
    return [hit.id for hit in found]


def test_without_widening_the_neighbours_stay_beside_the_best_hits() -> None:
    hits = [_hit(4), _hit(8), _hit(1)]
    assert _shown(hits, context_hits=1) == ["a3", "a4", "a5", "a8", "a1"]


@pytest.mark.parametrize(
    ("widen", "expected"),
    [("section", [5, 6, 7, 8]), ("chapter", [5, 6, 7, 8, 9]), ("document", range(10))],
)
def test_each_step_has_all_of_the_one_before(widen: str, expected: Any) -> None:
    shown = _shown([_hit(7)], widen=widen, context_after=1, context_before=2)
    assert shown == [f"a{n}" for n in expected]


def test_a_hit_inside_a_wider_group_stands_there() -> None:
    assert _shown([_hit(1), _hit(8), _hit(3)], widen="chapter", context_hits=1) == [
        *("a0", "a1", "a2", "a3", "a4"),
        "a8",
    ]


def test_the_chunks_around_a_hit_have_its_score() -> None:
    settings = RagSettings(_env_file=None).retrieval
    found = with_context(_Chunks(), [_hit(4, 0.5)], settings, "section", ())  # ty: ignore[invalid-argument-type]
    assert {hit.score for hit in found} == {0.5}


def test_the_limit_leaves_out_what_is_farther_away() -> None:
    limits: dict[str, Any] = {"widen": "document", "context_max_chars": 45}
    assert _shown([_hit(7)], **limits) == ["a6", "a7", "a8", "a9"]
    limits["context_max_chars"] = 10
    assert _shown([_hit(7)], **limits) == ["a7"]


def test_the_hits_come_before_everything_else() -> None:
    hits = [_hit(2), _hit(9), _hit(6)]
    shown = _shown(hits, widen="document", context_hits=1, context_max_chars=40)
    assert shown == ["a2", "a3", "a9", "a6"]
    assert _shown(hits, context_max_chars=20) == ["a2", "a9"]


def test_the_best_hit_is_always_there() -> None:
    assert _shown([_hit(2), _hit(3)], context_max_chars=5) == ["a2"]


def test_no_limit() -> None:
    shown = _shown([_hit(2)], widen="document", context_max_chars=0)
    assert len(shown) == 10


def test_a_long_document_is_not_read_beyond_the_limit() -> None:
    store = _Chunks()
    store.size = 1000
    shown = _shown([_hit(0)], store, widen="document", context_max_chars=300)
    assert len(shown) == 30
    assert len(store.read) < 100


def test_nothing_is_found() -> None:
    assert _shown([], widen="document", context_references=True) == []


def test_the_target_of_a_reference_follows_the_group_of_its_hit() -> None:
    store = _Chunks({"a4": ["a9", "b0"]})
    hits = [_hit(4), _hit(1)]
    shown = _shown(hits, store, context_hits=1, context_references=True)
    assert shown == ["a3", "a4", "a5", "a9", "b0", "a1"]
    assert "b0" not in _shown(hits, store, context_hits=1)
    options = {"context_hits": 1, "context_references": True}
    assert "b0" not in _shown(hits, store, without=("b",), **options)


def test_a_referenced_chunk_stands_only_in_the_group_that_has_it() -> None:
    store = _Chunks({"a4": ["a5", "a8"]})
    shown = _shown([_hit(4), _hit(9)], store, context_references=True)
    assert shown == ["a3", "a4", "a5", "a8", "a9"]


def test_a_store_without_references_says_so() -> None:
    store: Any = SimpleNamespace(
        get_chunks=_Chunks().get_chunks, chunks_around=_Chunks().chunks_around
    )
    with pytest.raises(ConfigError, match="context_references"):
        _shown([_hit(1)], store, context_references=True)


# ── In a graph ──────────────────────────────────────────────────────────────

FILLER = " The text goes on with some words that say nothing about it." * 4
MANUAL = [
    (("Manual", "1 Setup"), "Put it on the floor."),
    (("Manual", "2 Care", "2.1 Filling"), "The gearbox needs oil, see section 1."),
    (("Manual", "2 Care", "2.1 Filling"), "Fill it slowly."),
    (("Manual", "2 Care", "2.2 Belt"), "Tighten the belt."),
    (("Manual", "3 Parts", "3.1 Wheels"), "Use wheels of steel."),
]

type Build = Callable[..., GraphRAG]


class _Echo:
    """A synthesizer that only returns what it was given."""

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        return Answer(text=query, context=context)


@pytest.fixture
def build(graph_driver: Any, tmp_path: Path) -> Build:
    def make(**changes: Any) -> GraphRAG:
        one_hit = {
            "top_chunks": 1,
            "chunks_per_document": 0,
            "context_before": 0,
            "context_after": 0,
        }
        settings = RagSettings(
            _env_file=None,
            embedding={"dim": 16, "api_key": "sk-test"},
            llm={"api_key": "sk-test"},
            cache_dir=str(tmp_path / "cache"),
            chunker={"size": 400},
            retrieval={**one_hit, **changes},
            **rag_connection(graph_driver),
        )
        rag = GraphRAG.with_defaults(
            graph_driver,
            settings=settings,
            ontology=Ontology.default(),
            extractor=FakeExtractor(lambda _: Extraction()),
            embedder=FakeEmbedder(16),
            synthesizer=_Echo(),
        )
        rag.bootstrap_schema()
        return rag

    return make


def _add(
    rag: GraphRAG, source: str, title: str, *parts: tuple[tuple[str, ...], str]
) -> None:
    blocks = [
        Block(text=text + FILLER, headings=headings, page=n)
        for n, (headings, text) in enumerate(parts, 1)
    ]
    rag.ingest_parsed(ParsedDocument(source=source, title=title, blocks=blocks))


def _pages(rag: GraphRAG, question: str = "gearbox oil", **options: Any) -> list[Any]:
    context = rag.retrieve(question, mode="chunks", **options)
    return [chunk.page for chunk in context.chunks]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("widen", "pages"),
    [
        (None, [2]),
        ("none", [2]),
        ("section", [2, 3]),
        ("chapter", [2, 3, 4]),
        ("document", [1, 2, 3, 4, 5]),
    ],
)
def test_a_question_can_widen_its_hits(
    build: Build, widen: Any, pages: list[int]
) -> None:
    """Success criterion 10 of the concept."""
    rag = build()
    _add(rag, "m", "Manual", *MANUAL)
    _add(rag, "n", "Notes", ((), "Something else."))
    assert _pages(rag, widen=widen) == pages
    answer = rag.query("gearbox oil", mode="chunks", widen=widen)
    assert answer.context is not None
    assert [chunk.page for chunk in answer.context.chunks] == pages


@pytest.mark.integration
def test_the_setting_counts_without_the_parameter(build: Build) -> None:
    rag = build(widen="chapter", context_max_chars=600)
    _add(rag, "m", "Manual", *MANUAL)
    context = rag.retrieve("gearbox oil", mode="chunks")
    assert [chunk.page for chunk in context.chunks] == [2, 3]
    assert sum(len(chunk.text) for chunk in context.chunks) <= 600
    assert _pages(rag, widen="none") == [2]


@pytest.mark.integration
def test_an_unknown_step_is_refused(build: Build) -> None:
    with pytest.raises(ValueError, match="none, section, chapter, document"):
        build().retrieve("oil", widen="page")  # ty: ignore[invalid-argument-type]


@pytest.mark.integration
def test_a_reference_brings_its_target(build: Build) -> None:
    rag = build(context_references=True)
    _add(rag, "m", "Manual", *MANUAL)
    assert _pages(rag) == [2, 1]
    # Section 3 has no text of its own, so the one of its sections counts.
    _add(
        rag, "k", "Kit", *[(h, t.replace("section 1", "section 3")) for h, t in MANUAL]
    )
    assert _pages(rag, only={"source": "k"}) == [2, 5]


@pytest.mark.integration
def test_a_reference_to_a_document_brings_its_first_chunk(build: Build) -> None:
    rag = build(context_references=True)
    _add(rag, "x", "Letter", ((), "The gearbox oil follows Contract B1."))
    _add(rag, "b1", "Contract B1", ((), "First page."), ((), "Second page."))
    found = rag.retrieve("gearbox oil", mode="chunks").chunks
    assert [(chunk.source, chunk.page) for chunk in found] == [("x", 1), ("b1", 1)]
    # A question about one document does not leave it.
    only = rag.retrieve("gearbox oil", mode="chunks", only={"source": "x"}).chunks
    assert [chunk.source for chunk in only] == ["x"]

    document = ParsedDocument(
        source="b2", title="Contract B2", blocks=[Block(text="A new page.")]
    )
    rag.ingest_parsed(document, replaces="b1")
    context = rag.retrieve("gearbox oil", mode="chunks")
    assert [chunk.source for chunk in context.chunks] == ["x"]
    (letter,) = [d for d in context.documents if d.source == "x"]
    assert letter.links == ["mentions Contract B1 (replaced by b2)"]
