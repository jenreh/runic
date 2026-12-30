"""Questions that need chosen relations, a complete list or a count."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from runic.rag.core.config import RagSettings
from runic.rag.core.domain import (
    Answer,
    Block,
    Chunk,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    ItemGroup,
    ParsedDocument,
    QuestionPlan,
    RetrievalContext,
)
from runic.rag.core.exceptions import ConfigError
from runic.rag.facade import GraphRAG
from runic.rag.ontology.ontology import Ontology
from runic.rag.retrieval.lists import same_value
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor
from tests.runic.rag.settings_helpers import changed

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"

# Invented texts.
DOCUMENTS = {
    "GB-7": [
        "These machines stand in hall 7:\n- GB-7\n- GB-8",
        "The guard of GB-7 is made of S235JR.",
        "The fan of GB-7 is made of brass.",
    ],
    "P-3": [
        "P-3 stands in hall 9.",
        "The seal of P-3 is made of S235JR.",
        "The lid of P-3 is painted.",
    ],
}
TYPES = {
    "GB-7": "Equipment",
    "GB-8": "Equipment",
    "P-3": "Equipment",
    "hall 7": "Room",
    "hall 9": "Room",
    "guard": "Component",
    "fan": "Component",
    "seal": "Component",
    "S235JR": "Material",
    "brass": "Material",
}
PRESSURE = {"GB-7": "16 bar", "GB-8": "10 bar", "P-3": "16 bar"}


def _read(chunk: Chunk) -> Extraction:
    names = [name for name in TYPES if name in chunk.text]
    by_type = {TYPES[name]: name for name in names}
    links = [
        ("Component", "PART_OF", "Equipment"),
        ("Component", "MADE_OF", "Material"),
    ]
    relations = [
        (by_type[a], rel, by_type[b])
        for a, rel, b in links
        if a in by_type and b in by_type
    ]
    if "Room" in by_type:
        machines = [name for name in names if TYPES[name] == "Equipment"]
        relations += [(name, "LOCATED_IN", by_type["Room"]) for name in machines]
    return Extraction(
        entities=[
            ExtractedEntity(
                name=name,
                type=TYPES[name],
                quote=name,
                attributes={"max_pressure": PRESSURE[name]} if name in PRESSURE else {},
            )
            for name in names
        ],
        relations=[
            ExtractedRelation(source=a, target=b, rel_type=rel, quote=a)
            for a, rel, b in relations
        ],
    )


class _Reader:
    """Stands for the model: a fixed plan, and lines chosen by a rule."""

    def __init__(self, plan: QuestionPlan, wanted: str = "") -> None:
        self.answer = plan
        self.wanted = wanted
        self.titles: list[str] = []
        self.main_type = ""
        self.blocks: list[str] = []
        self.first_list: list[str] | None = None
        self.checked: list[list[str]] = []
        self.unfit: Callable[[str], bool] = lambda _: False
        self.seen: list[list[str]] = []
        self.forgets: Callable[[str], bool] = lambda _: False
        self.more: list[str] = []
        self.chunks: list[str] = []
        self.joined: list[ItemGroup] | None = None

    def plan(
        self,
        question: str,  # noqa: ARG002
        *,
        documents: Sequence[str],
        main_type: str = "",
    ) -> QuestionPlan:
        self.titles = list(documents)
        self.main_type = main_type
        return self.answer

    def fitting(self, question: str, documents: Sequence[str]) -> list[int]:  # noqa: ARG002
        self.blocks += documents
        return [n for n, block in enumerate(documents) if self.wanted in block]

    def misfits(self, question: str, items: Sequence[str]) -> list[int]:  # noqa: ARG002
        self.checked.append(list(items))
        return [n for n, item in enumerate(items) if self.unfit(item)]

    def choose(self, question: str, lines: Sequence[str]) -> list[int]:  # noqa: ARG002
        self.seen.append(list(lines))
        return [n for n, line in enumerate(lines) if self.wanted in line]

    def group(self, question: str, lines: Sequence[str]) -> list[ItemGroup]:  # noqa: ARG002
        if self.joined is not None:
            return self.joined
        return [
            ItemGroup(name=line.split(" (")[0], lines=[n])
            for n, line in enumerate(lines)
            if not self.forgets(line)
        ]

    def missing(
        self,
        question: str,  # noqa: ARG002
        found: Sequence[str],
        chunks: Sequence[str],
    ) -> list[str]:
        self.first_list = list(found)
        self.chunks = list(chunks)
        return self.more


class _Echo:
    """A synthesizer that only returns what it was given."""

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        return Answer(text=query, context=context)


@pytest.fixture
def ask(graph_driver: Any, tmp_path: Path) -> Callable[..., Answer]:
    settings = RagSettings(
        embedding={"dim": 16, "api_key": "sk-test"},
        llm={"api_key": "sk-test"},
        cache_dir=str(tmp_path),
        **rag_connection(graph_driver),
    )
    ready: list[bool] = []

    def run(reader: _Reader, question: str = "Which ones?", **options: Any) -> Answer:
        rag = GraphRAG.with_defaults(
            graph_driver,
            settings=changed(settings, **options.pop("settings", {})),
            ontology=Ontology.from_file(options.pop("ontology", FILE)),
            extractor=FakeExtractor(_read),
            embedder=FakeEmbedder(16),
            synthesizer=_Echo(),
            questions=reader,
        )
        if not ready:
            rag.bootstrap_schema()
            for title, texts in DOCUMENTS.items():
                blocks = [
                    Block(text=text, page=n, headings=(f"{n} Part",))
                    for n, text in enumerate(texts, 1)
                ]
                rag.ingest_parsed(
                    ParsedDocument(source=f"{title}.pdf", title=title, blocks=blocks)
                )
            ready.append(True)
        for statement in options.pop("change", ()):
            graph_driver.execute(statement, {})
        return rag.query(question, **options)

    return run


def _names(answer: Answer) -> list[str]:
    assert answer.items is not None
    return [item.name for item in answer.items]


# ── Lists and counts ────────────────────────────────────────────────────────


@pytest.mark.integration
def test_a_list_has_every_thing_of_the_chosen_types(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Material"]))
    answer = ask(reader)
    assert _names(answer) == ["S235JR", "brass"]
    assert answer.items[0].documents == ["GB-7", "P-3"]
    assert answer.text.startswith("2\n")
    assert reader.titles == ["GB-7", "P-3"]


@pytest.mark.integration
def test_the_count_is_the_number_of_items(ask: Any) -> None:
    answer = ask(_Reader(QuestionPlan(kind="count", types=["Component"])))
    assert (len(_names(answer)), answer.text.split()[0]) == (3, "3")


@pytest.mark.integration
def test_the_model_chooses_among_lines_that_say_where_a_thing_stands(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Equipment"]), wanted="GB-")
    assert _names(ask(reader)) == ["GB-7", "GB-8"]
    first, backwards = reader.seen
    assert first == backwards[::-1]
    (line,) = [line for line in first if line.startswith("GB-8")]
    assert "introduced by: These machines stand in hall 7:" in line
    assert "section: 1 Part" in line
    assert "max_pressure = 10 bar" in line


@pytest.mark.integration
def test_a_list_can_be_limited_to_documents(ask: Any) -> None:
    plan = QuestionPlan(kind="list", types=["Component"], about=["P-3"])
    assert _names(ask(_Reader(plan))) == ["seal"]


@pytest.mark.integration
def test_a_filter_also_limits_a_list(ask: Any) -> None:
    plan = QuestionPlan(kind="list", types=["Component"])
    assert _names(ask(_Reader(plan), only={"source": "P-3.pdf"})) == ["seal"]


@pytest.mark.integration
def test_code_counts_the_documents_that_name_a_thing(ask: Any) -> None:
    plan = QuestionPlan(kind="list", types=["Material"], at_least=2)
    assert _names(ask(_Reader(plan))) == ["S235JR"]


@pytest.mark.integration
def test_the_documents_themselves_can_be_the_answer(ask: Any) -> None:
    plan = QuestionPlan(kind="list", types=["Material"], wants_documents=True)
    reader = _Reader(plan, wanted="brass")
    answer = ask(reader, "Where is brass?")
    assert _names(answer) == ["GB-7"]
    assert "brass" in answer.citations[0].text
    # Each document is shown with its title, its things and its best chunks.
    (block,) = [block for block in reader.blocks if block.startswith("GB-7\n")]
    assert "- brass (Material): brass" in block
    assert "The fan of GB-7 is made of brass." in block


@pytest.mark.integration
def test_documents_can_be_limited_too(ask: Any) -> None:
    plan = QuestionPlan(kind="list", wants_documents=True, about=["P-3"])
    reader = _Reader(plan)
    assert _names(ask(reader, "Which of them is painted?")) == ["P-3"]
    assert _names(ask(reader, "Which stand?", only={"source": "P-3.pdf"})) == ["P-3"]


@pytest.mark.integration
def test_the_plan_knows_whether_each_document_describes_one_thing(ask: Any) -> None:
    reader = _Reader(QuestionPlan())
    ask(reader)
    assert reader.main_type == "Equipment"
    ask(reader, change=["MATCH (d:ContentDocument) SET d.many_things = true"])
    assert reader.main_type == ""


@pytest.mark.integration
def test_an_item_has_the_values_of_its_thing(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Equipment"]), wanted="GB-")
    answer = ask(reader)
    assert answer.items[0].values == {"max_pressure": "16 bar"}
    assert "- GB-7: max_pressure = 16 bar" in answer.text


@pytest.mark.integration
def test_a_doubtful_entry_is_shown_apart_from_the_list(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Material"]))
    reader.unfit = lambda item: item.startswith("brass")
    answer = ask(reader)
    assert _names(answer) == ["S235JR"]
    assert [item.name for item in answer.doubtful] == ["brass"]
    assert answer.text.splitlines()[0] == "1"
    assert answer.text.endswith("Not certain:\n- brass (GB-7)")
    # The model sees the quote of each entry, once in each order.
    first, backwards = reader.checked
    assert first == backwards[::-1]
    assert first[1] == "brass (GB-7) | brass"


@pytest.mark.integration
def test_an_entry_is_only_doubtful_if_both_checks_say_so(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Material"]))
    reader.unfit = lambda _: len(reader.checked) == 1
    answer = ask(reader)
    assert _names(answer) == ["S235JR", "brass"]
    assert answer.doubtful == []


@pytest.mark.integration
def test_a_list_is_never_only_doubtful(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Material"]))
    reader.unfit = lambda _: True
    assert _names(ask(reader)) == ["S235JR", "brass"]


@pytest.mark.integration
def test_the_chunks_alone_can_make_the_list(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Room"]), wanted="nothing")
    reader.more = ["lid"]
    assert _names(ask(reader, "Which parts are painted?")) == ["lid"]
    assert reader.first_list == []


@pytest.mark.integration
def test_a_list_takes_nothing_from_the_description_of_a_picture(ask: Any) -> None:
    """A model wrote it, so it is no proof that the thing exists."""
    reader = _Reader(QuestionPlan(kind="list", types=["Room"]), wanted="nothing")
    reader.more = ["lid", "valve V9"]
    seen = "[Description by a model] A valve V9."
    add = [
        f"MATCH (c:Chunk) WHERE c.text CONTAINS 'lid' SET c.own_text = c.text, "
        f"c.text = 'The lid of P-3 is painted. {seen}'",
        f"MATCH (c:Chunk) WHERE c.text CONTAINS 'fan' SET c.own_text = '', "
        f"c.text = '{seen}'",
    ]
    answer = ask(reader, "Which parts are painted?", change=add)
    assert _names(answer) == ["lid"]
    assert answer.items[0].quote == "The lid of P-3 is painted."
    assert reader.chunks
    assert not [chunk for chunk in reader.chunks if "V9" in chunk]


@pytest.mark.integration
def test_code_compares_an_exact_value(ask: Any) -> None:
    plan = QuestionPlan(kind="list", types=["Equipment"], value="16 bar")
    assert _names(ask(_Reader(plan))) == ["GB-7", "P-3"]


@pytest.mark.integration
def test_a_line_that_the_model_forgets_stays_in_the_list(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Material"]))
    reader.forgets = lambda line: "brass" in line
    assert _names(ask(reader)) == ["S235JR", "brass"]


@pytest.mark.integration
def test_a_name_that_no_line_has_is_not_used(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Material"]), wanted="S235JR")
    reader.joined = [ItemGroup(name="Structural steel", lines=[0])]
    assert _names(ask(reader)) == ["S235JR"]


@pytest.mark.integration
def test_the_chunks_add_what_the_graph_does_not_have(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Component"]))
    reader.more = ["lid", "fan"]
    answer = ask(reader, "Which parts are there?")
    assert _names(answer) == ["guard", "fan", "seal", "lid"]
    assert answer.items[-1].documents == ["P-3"]


@pytest.mark.integration
def test_with_too_many_things_the_words_of_the_question_decide(ask: Any) -> None:
    plan = QuestionPlan(kind="list", types=["Component"], words=["seal"])
    reader = _Reader(plan)
    ask(reader, "Which parts?", settings={"max_listed": 1})
    assert [line.split(" ")[0] for line in reader.seen[0]] == ["seal"]


@pytest.mark.integration
def test_a_thing_that_the_question_names_is_shown_as_a_link(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Component"]))
    ask(reader, "Which parts are made of S235JR?")
    linked = [line for line in reader.seen[0] if "MADE_OF S235JR" in line]
    assert len(linked) == 2


@pytest.mark.integration
def test_an_empty_list_is_answered_from_the_chunks(ask: Any) -> None:
    answer = ask(_Reader(QuestionPlan(kind="list", types=["Room"]), wanted="nothing"))
    assert answer.items is None
    assert answer.context.chunks


@pytest.mark.integration
def test_a_link_does_not_hide_the_things_with_the_exact_value(ask: Any) -> None:
    """The question names GB-8, but no thing beside it has the value."""
    plan = QuestionPlan(kind="list", types=["Equipment", "Room"], value="16 bar")
    answer = ask(_Reader(plan), "Which machines take more than GB-8, 16 bar?")
    assert _names(answer) == ["GB-7", "P-3"]


@pytest.mark.integration
def test_every_linked_value_is_compared(ask: Any, tmp_path: Path) -> None:
    """A thing can have more linked values than its line shows."""
    file = tmp_path / "values.yaml"
    file.write_text(
        FILE.read_text(encoding="utf-8").replace(
            "{id: t03, name: Material,",
            "{id: t03, name: Material, attributes: [{name: value, type: text}],",
        ),
        encoding="utf-8",
    )
    linked = [
        f"MATCH (a:Entity {{name: 'P-3'}}) CREATE (a)-[:HAS]->(:Entity {{"
        f"canonical_key: '{name}', name: '{name}', type: 'Material', value: '{value}'}})"
        for name, value in {
            "cable colour": "red",
            "cable kind": "flat",
            "longest cable to the switch": "25 m",
        }.items()
    ]
    plan = QuestionPlan(kind="list", types=["Equipment"], value="25 m")
    reader = _Reader(plan)
    answer = ask(reader, "How long is the cable?", ontology=file, change=linked)
    assert _names(answer) == ["P-3"]
    assert "longest cable to the switch = 25 m" in reader.seen[0][0]


@pytest.mark.parametrize(
    ("value", "wanted", "same"),
    [
        ("16.0 bar", "16 bar", True),
        ("5,0 (1,0~6,2) kW", "5.0 kW", True),
        ("5,0 (1,0~6,2) kW", "6.2 kW", False),
        ("16 bar", "16 kW", False),
        ("116 bar", "16 bar", False),
        ("bar", "16 bar", False),
        ("25 mm", "25 m", False),
        ("5 kW", "5 W", False),
        ("10 m3/h", "10 m", False),
        ("max. 25 m", "25 m", True),
        ("24 V DC", "24 V", True),
        ("78dB(A)", "78 dB(A)", True),
        ("IP65", "IP 65", True),
    ],
)
def test_two_values_are_equal_with_the_same_number_and_unit(
    value: str, wanted: str, same: bool
) -> None:
    assert same_value(value, wanted) is same


# ── Facts along the chosen relations ────────────────────────────────────────


@pytest.mark.integration
def test_only_the_chosen_relations_are_followed(ask: Any) -> None:
    plan = QuestionPlan(kind="fact", relations=["PART_OF", "MADE_OF"])
    context = ask(_Reader(plan), "What are the parts of GB-7 made of?").context
    assert {r.rel_type for r in context.relations} == {"PART_OF", "MADE_OF"}
    assert "brass" in {r.target_name for r in context.relations}


@pytest.mark.integration
def test_the_facts_that_fit_the_question_come_first(ask: Any) -> None:
    question, limits = "What about GB-7?", {"max_facts": 2, "top_chunks": 1}
    for word in ("brass", "S235JR"):
        plan = QuestionPlan(kind="fact", words=[word])
        context = ask(_Reader(plan), question, settings=limits).context
        assert word in {r.target_name for r in context.relations}


@pytest.mark.integration
def test_the_words_of_the_plan_are_searched_too(ask: Any) -> None:
    plan = QuestionPlan(kind="fact", words=["painted"])
    context = ask(
        _Reader(plan),
        "Which cover has colour?",
        settings={"top_chunks": 2, "context_hits": 0, "chunks_per_document": 0},
    ).context
    assert any("painted" in chunk.text for chunk in context.chunks)


@pytest.mark.integration
def test_a_thing_in_the_question_is_shown_with_its_values(ask: Any) -> None:
    context = ask(_Reader(QuestionPlan()), "How much pressure can gb 7 take?").context
    (thing,) = context.entities
    assert (thing.name, thing.attributes) == ("GB-7", {"max_pressure": "16 bar"})


@pytest.mark.integration
def test_without_a_chosen_relation_all_are_used(ask: Any) -> None:
    context = ask(_Reader(QuestionPlan()), "What about GB-7?").context
    assert {"LOCATED_IN", "PART_OF"} <= {r.rel_type for r in context.relations}


@pytest.mark.integration
def test_other_modes_do_not_ask_for_a_plan(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="list", types=["Material"]))
    assert ask(reader, mode="chunks").items is None
    assert reader.titles == []


@pytest.mark.integration
def test_the_list_mode_always_makes_a_list(ask: Any) -> None:
    reader = _Reader(QuestionPlan(kind="fact", types=["Material"]))
    assert _names(ask(reader, mode="list")) == ["S235JR", "brass"]


@pytest.mark.integration
def test_the_list_mode_needs_an_ontology_file(
    graph_driver: Any, tmp_path: Path
) -> None:
    settings = RagSettings(
        embedding={"dim": 16, "api_key": "sk-test"},
        llm={"api_key": "sk-test"},
        cache_dir=str(tmp_path),
        **rag_connection(graph_driver),
    )
    rag = GraphRAG.with_defaults(
        graph_driver,
        settings=settings,
        extractor=FakeExtractor(_read),
        embedder=FakeEmbedder(16),
        synthesizer=_Echo(),
    )
    with pytest.raises(ConfigError, match="ontology file"):
        rag.query("Which ones?", mode="list")


# ── Units, filters and long lists ───────────────────────────────────────────


@pytest.mark.integration
def test_a_value_has_the_unit_of_its_own_type(ask: Any, tmp_path: Path) -> None:
    file = tmp_path / "units.yaml"
    text = FILE.read_text(encoding="utf-8")
    for before, after in {
        "      - {name: outdoor, type: yes_no}\n": "      - {name: power, type: number, "
        "unit: kW}\n",
        "    within: Equipment\n": "    within: Equipment\n    attributes: "
        "[{name: power, type: number, unit: W}]\n",
    }.items():
        assert text.count(before) == 1
        text = text.replace(before, after)
    file.write_text(text, encoding="utf-8")
    powers = [
        "MATCH (e:Entity {name: 'GB-8'}) SET e.power = 5",
        "MATCH (e:Entity {name: 'seal'}) SET e.power = 7",
    ]
    reader = _Reader(QuestionPlan(kind="list", types=["Equipment", "Component"]))
    answer = ask(reader, ontology=file, change=powers)
    values = {item.name: item.values.get("power") for item in answer.items}
    assert (values["GB-8"], values["seal"]) == ("5 kW", "7 W")
    assert any("power = 5 kW" in line for line in reader.seen[0])


@pytest.mark.integration
def test_only_documents_of_the_filter_count(ask: Any) -> None:
    """S235JR is in both documents, but only one of them may be used."""
    plan = QuestionPlan(kind="list", types=["Material"], at_least=2)
    assert ask(_Reader(plan), only={"source": "GB-7.pdf"}).items is None


PAINTED = "The lid of P-3 is painted."


@pytest.mark.integration
def test_the_model_reads_every_document(
    ask: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A search returns a fixed number of chunks, whatever number of documents."""
    monkeypatch.setattr("runic.rag.retrieval.chunk_search._FUSED_CANDIDATES", 1)
    reader = _Reader(QuestionPlan(kind="list", wants_documents=True))
    assert _names(ask(reader, PAINTED)) == ["GB-7", "P-3"]
    (block,) = [block for block in reader.blocks if block.startswith("GB-7\n")]
    assert "GB-7" in block.partition("\n")[2]


@pytest.mark.integration
def test_documents_that_were_not_read_are_logged(
    ask: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("runic.rag.retrieval.chunk_search._FUSED_CANDIDATES", 1)
    plan = QuestionPlan(kind="list", wants_documents=True)
    assert _names(ask(_Reader(plan), PAINTED, settings={"max_listed": 1})) == ["P-3"]
    assert "The model reads 1 of 2 documents for a list" in caplog.text
    caplog.clear()
    only = {"source": "P-3.pdf"}
    ask(_Reader(plan), PAINTED, settings={"max_listed": 1}, only=only)
    assert "documents for a list" not in caplog.text
