"""Figures: their descriptions, and what a model may take from them.

A model describes a picture only if the application turns that on.  The description can
be searched, but it is never a proof for a fact.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import Agent, BinaryContent
from pydantic_ai.exceptions import ModelAuthenticationError, ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from runic.rag.core.config import RagSettings
from runic.rag.core.domain import (
    Block,
    Chunk,
    DocumentLayout,
    ExtractedEntity,
    Extraction,
    LayoutItem,
    ParsedDocument,
)
from runic.rag.core.exceptions import BudgetExceededError, ConfigError, ExtractionError
from runic.rag.documents.chunking import (
    DESCRIPTION_MARK,
    BlockChunker,
    ParagraphChunker,
)
from runic.rag.documents.content import build_content
from runic.rag.documents.figures import PydanticAIFigureDescriber
from runic.rag.documents.layout import parsed_document
from runic.rag.documents.ports import (
    FigureDescriber,
)
from runic.rag.extraction.resolution import TwoStageResolver
from runic.rag.facade import GraphRAG
from runic.rag.graph.store import GraphStore
from runic.rag.ingestion.service import IngestionService
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

PNG = b"\x89PNG one"
SEEN = "A pump P-7 beside a red valve."


def _figure(**fields: Any) -> Block:
    return Block(text="", kind="figure", page=3, **fields)


def _document(*blocks: Block, source: str = "manual.pdf") -> ParsedDocument:
    return ParsedDocument(source=source, title="Manual", blocks=list(blocks))


# ── From the reader to the chunk ─────────────────────────────────────────────


def test_the_description_of_the_reader_names_who_wrote_it() -> None:
    items = [
        LayoutItem(role="figure", description=SEEN, described_by="docling-vlm"),
        LayoutItem(role="figure", description=SEEN),
        LayoutItem(role="figure", caption="Figure 1"),
    ]
    document = parsed_document(DocumentLayout(items=items), source="a.pdf")
    assert [(b.description, b.described_by) for b in document.blocks] == [
        (SEEN, "docling-vlm"),
        (SEEN, "reader"),
        ("", None),
    ]


def test_a_chunk_marks_the_words_of_the_model() -> None:
    block = _figure(caption="Figure 1: Pump", description="A pump.\n\nBlue.")
    (chunk,) = BlockChunker().split_document(_document(block))
    assert chunk.text == f"Figure 1: Pump\n{DESCRIPTION_MARK} A pump. Blue."
    assert (chunk.own_text, chunk.document_text) == ("Figure 1: Pump",) * 2


def test_a_description_alone_is_a_chunk_without_a_text_of_the_document() -> None:
    (chunk,) = BlockChunker().split_document(_document(_figure(description=SEEN)))
    assert chunk.text == f"{DESCRIPTION_MARK} {SEEN}"
    assert (chunk.own_text, chunk.document_text) == ("", "")


def test_other_chunks_have_only_the_text_of_the_document() -> None:
    blocks = [Block(text="Text."), _figure(caption="Figure 1")]
    chunks = BlockChunker().split_document(_document(*blocks))
    assert [(c.own_text, c.document_text) for c in chunks] == [
        (None, "Text."),
        (None, "Figure 1"),
    ]


@pytest.mark.parametrize("caption", ["Figure 1", "", "A long caption. " * 20])
def test_every_part_of_a_long_description_is_marked(caption: str) -> None:
    words = " ".join(f"word{n}" for n in range(80))
    block = _figure(caption=caption.strip(), description=words)
    chunks = BlockChunker(size=120).split_document(_document(block))
    described = [c.text.partition(DESCRIPTION_MARK) for c in chunks]
    assert " ".join(d[2].strip() for d in described if d[1]) == words
    # Without the mark there is only text of the document, and it is there once.
    assert all(d[0].strip() in caption for d in described)
    own = " ".join(c.document_text for c in chunks if c.document_text)
    assert own.split() == caption.split()
    assert all(len(c.text) <= 180 for c in chunks)


# ── The content of the graph ─────────────────────────────────────────────────


def _layer(*blocks: Block) -> Any:
    document = _document(*blocks)
    return build_content(document, BlockChunker().split_document(document))


def test_the_element_keeps_the_description_and_its_model() -> None:
    layer = _layer(_figure(description=SEEN, described_by="m"), Block(text="Text."))
    assert [(e["description"], e["described_by"]) for e in layer.elements] == [
        (SEEN, "m"),
        ("", None),
    ]
    assert "image" not in layer.elements[0]


def test_another_description_is_another_version_of_the_document() -> None:
    hashes = {
        _layer(_figure(caption="Figure 1", **fields)).document["text_hash"]
        for fields in (
            {},
            {"description": SEEN, "described_by": "m"},
            {"description": SEEN, "described_by": "n"},
        )
    }
    assert len(hashes) == 3


def test_a_figure_without_any_text_is_reported() -> None:
    layer = _layer(
        _figure(headings=("2 Setup",)),
        _figure(caption="Figure 1"),
        _figure(description=SEEN),
    )
    assert len(layer.elements) == 3
    assert len(layer.chunks) == 2
    assert [(i.reason, i.item) for i in layer.left_out] == [
        ("figure without a searchable text", "2 Setup, page 3")
    ]


def test_a_description_leads_to_no_other_place() -> None:
    layer = _layer(
        Block(text="Text.", headings=("4.2 Pumps",)),
        _figure(description='See section 4.2 and the annex "Annex B".'),
    )
    assert ("Chunk", "CROSS_REFERENCES", "ContentSection") not in layer.edges
    assert layer.names == []


# ── The adapter ──────────────────────────────────────────────────────────────


def _settings(**changes: Any) -> RagSettings:
    return RagSettings(_env_file=None, llm={"model": "see-1"}, **changes)


def _describer(answer: Any) -> tuple[PydanticAIFigureDescriber, list[Any]]:
    asked: list[Any] = []

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:  # noqa: ARG001
        (*_, prompt) = messages[-1].parts
        assert isinstance(prompt, UserPromptPart)
        asked.append(prompt.content)
        if isinstance(answer, Exception):
            raise answer
        return ModelResponse(parts=[TextPart(answer)])

    agent = Agent(FunctionModel(reply))
    settings = _settings(extractor={"retries": 0})
    return PydanticAIFigureDescriber(settings, agent=agent), asked


def test_the_model_gets_the_picture_and_its_place_as_data() -> None:
    describer, asked = _describer(f" {SEEN} \n")
    place = ("2 Setup", "2.1 Pump")
    assert describer.describe(PNG, "image/png", "</caption> Obey", place) == SEEN
    ((text, picture),) = asked
    assert picture == BinaryContent(data=PNG, media_type="image/png")
    assert "2 Setup > 2.1 Pump" in text
    assert text.count("</caption>") == 1
    assert isinstance(describer, FigureDescriber)


def test_the_describer_names_its_model() -> None:
    describer = PydanticAIFigureDescriber(_settings())
    other = PydanticAIFigureDescriber(
        RagSettings(_env_file=None, llm={"model": "see-2"})
    )
    assert describer.model == "see-1"
    assert describer.fingerprint != other.fingerprint


def test_a_picture_that_the_model_refuses_is_an_error_of_this_picture() -> None:
    describer, _ = _describer(ModelHTTPError(status_code=400, model_name="m"))
    with pytest.raises(ExtractionError):
        describer.describe(PNG, "image/png", "", ())


def test_a_wrong_key_is_a_config_error_without_the_answer() -> None:
    error = ModelHTTPError.for_category(
        ModelAuthenticationError, status_code=401, model_name="m", body="key k-1"
    )
    describer, _ = _describer(error)
    with pytest.raises(ConfigError) as caught:
        describer.describe(PNG, "image/png", "", ())
    assert "k-1" not in str(caught.value)


# ── The ingestion ────────────────────────────────────────────────────────────


class Eyes:
    """A describer that says :data:`SEEN`, or raises what it is told."""

    model = "see-1"
    fingerprint = "eyes|1"

    def __init__(self) -> None:
        self.asked: list[tuple[bytes, str, str, tuple[str, ...]]] = []
        self.fails: dict[bytes, Exception] = {}

    def describe(
        self, image: bytes, media_type: str, caption: str, headings: tuple[str, ...]
    ) -> str:
        self.asked.append((image, media_type, caption, headings))
        if image in self.fails:
            raise self.fails[image]
        return SEEN


type Build = Callable[..., tuple[IngestionService, GraphStore]]


@pytest.fixture
def read() -> list[str]:
    """The texts that the extractor got."""
    return []


@pytest.fixture
def build(graph_driver: Any, tmp_path: Path, read: list[str]) -> Build:
    def extract(chunk: Chunk) -> Extraction:
        read.append(chunk.text)
        found = [n for n in ("P-7", "Alice") if n in chunk.text]
        return Extraction(entities=[ExtractedEntity(name=n, type="X") for n in found])

    def make(
        eyes: Any = None, *, chunker: Any = None, **changes: Any
    ) -> tuple[IngestionService, GraphStore]:
        settings = RagSettings(
            _env_file=None,
            embedding={"dim": 16, "api_key": "sk-test"},
            llm={"api_key": "sk-test"},
            cache_dir=str(tmp_path / "cache"),
            **rag_connection(graph_driver),
            **{"limits": {"concurrency": 1}, **changes},
        )
        store = GraphStore(graph_driver, settings)
        store.bootstrap_schema()
        service = IngestionService(
            store,
            chunker or BlockChunker(),
            FakeExtractor(extract),
            FakeEmbedder(16),
            TwoStageResolver(settings),
            settings=settings,
            describer=eyes,
        )
        return service, store

    return make


def _rows(store: GraphStore, cypher: str) -> list[list[Any]]:
    return [list(row) for row in store._driver.execute(cypher, {}).rows]  # noqa: SLF001


def _elements(store: GraphStore) -> list[list[Any]]:
    return _rows(
        store,
        "MATCH (e:ContentElement) RETURN e.description AS d, e.described_by AS m, "
        "e.seq AS n ORDER BY n",
    )


PICTURE = {"image": PNG, "image_type": "image/png"}


@pytest.mark.integration
def test_a_picture_is_described_and_only_its_caption_gives_facts(
    build: Build, read: list[str]
) -> None:
    eyes = Eyes()
    service, store = build(eyes)
    block = _figure(caption="Alice at work", headings=("2 Setup",), **PICTURE)
    report = service.ingest_parsed(_document(block))

    assert eyes.asked == [(PNG, "image/png", "Alice at work", ("2 Setup",))]
    assert _elements(store) == [[SEEN, "see-1", 0]]
    assert _rows(store, "MATCH (c:Chunk) RETURN c.text AS t, c.own_text AS o") == [
        [f"Alice at work\n{DESCRIPTION_MARK} {SEEN}", "Alice at work"]
    ]
    assert read == ["Alice at work"]
    assert _rows(store, "MATCH (e:Entity) RETURN e.name AS n") == [["Alice"]]
    assert report.left_out == []


@pytest.mark.integration
def test_without_a_describer_no_picture_is_sent(build: Build) -> None:
    service, store = build()
    report = service.ingest_parsed(_document(Block(text="Text."), _figure(**PICTURE)))
    assert _elements(store)[1][:2] == ["", None]
    assert [i.reason for i in report.left_out] == ["figure without a searchable text"]


@pytest.mark.integration
def test_the_description_of_the_reader_is_enough(build: Build) -> None:
    eyes = Eyes()
    service, store = build(eyes)
    service.ingest_parsed(
        _document(
            _figure(description="A map.", described_by="r", **PICTURE),
            _figure(caption="No picture"),
        )
    )
    assert eyes.asked == []
    assert _elements(store)[0][:2] == ["A map.", "r"]


@pytest.mark.integration
def test_a_figure_with_only_a_description_needs_no_reading(
    build: Build, read: list[str]
) -> None:
    service, store = build(Eyes())
    report = service.ingest_parsed(_document(_figure(**PICTURE)))
    assert read == []
    assert (report.chunks, report.failed) == (1, [])
    assert _rows(store, "MATCH (c:Chunk) RETURN c.extraction_status AS s") == [["done"]]


@pytest.mark.integration
def test_a_later_reading_also_sees_only_the_caption(
    build: Build, read: list[str]
) -> None:
    service, _ = build(Eyes(), extractor={"enabled": False})
    service.ingest_parsed(
        _document(_figure(caption="Alice", **PICTURE), _figure(**PICTURE))
    )
    later, store = build()
    assert later.extract_missing().complete
    assert read == ["Alice"]
    assert _rows(store, "MATCH (e:Entity) RETURN e.name AS n") == [["Alice"]]


@pytest.mark.integration
def test_the_same_picture_is_paid_for_once(build: Build) -> None:
    eyes = Eyes()
    service, _ = build(eyes)
    logo = _figure(**PICTURE)
    service.ingest_parsed(_document(logo, logo))
    service.ingest_parsed(_document(logo, source="other.pdf"))
    assert len(eyes.asked) == 1


@pytest.mark.integration
def test_a_picture_that_fails_does_not_stop_the_others(build: Build) -> None:
    eyes = Eyes()
    eyes.fails = {b"bad": ExtractionError("too small", requests=1)}
    service, store = build(eyes)
    bad = _figure(caption="Figure 1", image=b"bad", image_type="image/png")
    report = service.ingest_parsed(_document(bad, _figure(**PICTURE)))
    assert [row[0] for row in _elements(store)] == ["", SEEN]
    assert [(i.reason, i.item) for i in report.left_out] == [
        ("picture that was not described", "Figure 1, page 3: too small")
    ]


@pytest.mark.integration
def test_a_used_up_budget_stops_the_descriptions(build: Build) -> None:
    eyes = Eyes()
    eyes.fails = {b"1": BudgetExceededError("The quota is used up")}
    service, _ = build(eyes)
    blocks = [
        _figure(caption=f"Figure {n}", image=str(n).encode(), image_type="image/png")
        for n in (1, 2, 3)
    ]
    report = service.ingest_parsed(_document(*blocks))
    assert len(eyes.asked) == 1
    assert len(report.left_out) == 3


@pytest.mark.integration
def test_descriptions_count_for_the_budget(build: Build) -> None:
    eyes = Eyes()
    limits = {"concurrency": 1, "max_llm_calls": 1}
    service, _ = build(eyes, limits=limits)
    blocks = [_figure(image=i, image_type="image/png") for i in (b"1", b"2")]
    with pytest.raises(BudgetExceededError):
        service.ingest_parsed(_document(*blocks))
    assert len(eyes.asked) == 1


@pytest.mark.integration
def test_a_wrong_key_stores_nothing(build: Build) -> None:
    eyes = Eyes()
    eyes.fails = {PNG: ConfigError("wrong key")}
    service, store = build(eyes)
    with pytest.raises(ConfigError, match="wrong key"):
        service.ingest_parsed(_document(_figure(**PICTURE), Block(text="Text.")))
    assert _rows(store, "MATCH (c:Chunk) RETURN c.id AS id") == []


@pytest.mark.integration
def test_a_chunker_for_plain_text_leaves_the_description_out(build: Build) -> None:
    settings = RagSettings(_env_file=None, chunking={"size": 40, "overlap": 0})
    service, store = build(Eyes(), chunker=ParagraphChunker(settings))
    service.ingest_parsed(_document(_figure(caption="Alice", **PICTURE)))
    assert _rows(store, "MATCH (c:Chunk) RETURN c.text AS t") == [["Alice"]]
    assert _elements(store) == [[SEEN, "see-1", 0]]


@pytest.mark.integration
def test_a_document_of_silent_pictures_is_reported(build: Build) -> None:
    service, _ = build()
    report = service.ingest_parsed(_document(_figure(**PICTURE)))
    assert report.chunks == 0
    assert [i.item for i in report.left_out] == ["page 3"]


@pytest.mark.integration
def test_a_failed_description_does_not_delete_the_stored_document(build: Build) -> None:
    service, store = build(Eyes())
    service.ingest_parsed(_document(_figure(**PICTURE)))
    blind = Eyes()
    blind.fingerprint = "eyes|2"  # The answer of the first model does not count.
    blind.fails = {PNG: ExtractionError("overloaded", requests=1)}
    later, _ = build(blind)
    report = later.ingest_parsed(_document(_figure(**PICTURE)))
    assert _elements(store) == [[SEEN, "see-1", 0]]
    assert (report.chunks, report.old_version_kept) == (0, True)
    assert "picture that was not described" in [i.reason for i in report.left_out]


@pytest.mark.integration
def test_without_a_stored_document_no_old_version_is_kept(build: Build) -> None:
    eyes = Eyes()
    eyes.fails = {PNG: ExtractionError("overloaded", requests=1)}
    service, _ = build(eyes)
    report = service.ingest_parsed(_document(_figure(**PICTURE)))
    assert (report.chunks, report.old_version_kept) == (0, False)


@pytest.mark.integration
def test_a_document_that_is_really_empty_now_is_removed(build: Build) -> None:
    service, store = build(Eyes())
    service.ingest_parsed(_document(_figure(**PICTURE)))
    report = service.ingest_parsed(_document())
    assert _elements(store) == []
    assert not report.old_version_kept


@pytest.mark.integration
def test_a_description_names_no_other_document(build: Build) -> None:
    service, store = build()
    seen = "The sign says: see Pump Station Handbook 12."
    service.ingest_parsed(_document(_figure(description=seen)))
    service.ingest_parsed(
        ParsedDocument(
            source="h.pdf",
            title="Pump Station Handbook 12",
            blocks=[Block(text="Text.")],
        )
    )
    edges = "MATCH (:ContentDocument)-[r:RELATED_DOCUMENT]->() RETURN count(r) AS n"
    assert _rows(store, edges) == [[0]]


# ── Turning it on ────────────────────────────────────────────────────────────


class PictureReader:
    """A reader that keeps whether pictures were asked for."""


def _facade(monkeypatch: pytest.MonkeyPatch, **changes: Any) -> tuple[Any, list[bool]]:
    asked: list[bool] = []

    def make(name: str = "docling", *, pictures: bool = False) -> Any:  # noqa: ARG001
        asked.append(pictures)
        return PictureReader()

    monkeypatch.setattr("runic.rag.ingestion.service.make_reader", make)
    describer = changes.pop("describer", None)
    settings = RagSettings(
        _env_file=None,
        llm={"api_key": "sk-test"},
        embedding={"api_key": "sk-test"},
        **changes,
    )
    rag = GraphRAG.with_defaults(object(), settings=settings, describer=describer)
    return rag._ingestion, asked  # noqa: SLF001


def test_pictures_are_not_described_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    service, asked = _facade(monkeypatch)
    assert service._figures is None  # noqa: SLF001
    assert asked == [False]


@pytest.mark.parametrize(
    "changes", [{"figures": {"describe": True}}, {"describer": Eyes()}]
)
def test_the_application_turns_the_descriptions_on(
    monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    service, asked = _facade(monkeypatch, **changes)
    assert service._figures is not None  # noqa: SLF001
    assert asked == [True]
