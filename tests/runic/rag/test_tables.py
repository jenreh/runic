"""Tables that are read with a saved mapping, without any model."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from runic.rag.core.config import RagSettings
from runic.rag.core.domain import Answer, Chunk, Extraction, RetrievalContext
from runic.rag.core.exceptions import ConfigError, OntologyError
from runic.rag.extraction.facts import convert
from runic.rag.extraction.tables import load_tables, read_table
from runic.rag.facade import GraphRAG
from runic.rag.ontology.file import load_ontology
from runic.rag.ontology.ontology import Ontology
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"

MAPPING = """
tables:
  - file: machines.csv
    header: 2
    type: Equipment
    name: Tag
    columns:
      Pressure: {attribute: max_pressure}
      Hall: {relation: LOCATED_IN, type: Room}
"""
ROWS = """List of machines;;;;
Tag;Pressure;Hall;;Remark
GB-7;16 bar;hall 7;99;loud
GB-8;10,5 bar;hall 7;98;
;12 bar;hall 9;;
P-3;high;;;
"""


def _no_model(chunk: Chunk) -> Extraction:
    raise AssertionError(f"a model was asked about {chunk.text}")


class _Echo:
    """A synthesizer that only returns what it was given."""

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        return Answer(text=query, context=context)


@pytest.fixture
def load(graph_driver: Any, tmp_path: Path) -> Callable[..., Any]:
    """Load one table and return the project and the report."""
    settings = RagSettings(
        embedding={"dim": 16, "api_key": "sk-test"},
        llm={"api_key": "sk-test"},
        cache_dir=str(tmp_path / "cache"),
        **rag_connection(graph_driver),
    )
    rag = GraphRAG.with_defaults(
        graph_driver,
        settings=settings,
        ontology=Ontology.from_file(FILE),
        extractor=FakeExtractor(_no_model),
        embedder=FakeEmbedder(16),
        synthesizer=_Echo(),
    )
    rag.bootstrap_schema()

    def run(
        rows: str = ROWS, mapping: str = MAPPING, name: str = "machines.csv"
    ) -> Any:
        (tmp_path / "tables.yaml").write_text(mapping, encoding="utf-8")
        table = tmp_path / name
        if rows:
            table.write_text(rows, encoding="utf-8")
        return rag, rag.ingest_rows(table, mapping=tmp_path / "tables.yaml")

    return run


def _rows(driver: Any, cypher: str) -> list[list[Any]]:
    return [list(row) for row in driver.execute(cypher, {}).rows]


@pytest.mark.integration
def test_rows_become_things_with_values_and_relations(
    load: Any, graph_driver: Any
) -> None:
    rag, _ = load()
    machines = _rows(
        graph_driver,
        "MATCH (e:Entity {type: 'Equipment'}) RETURN e.name, e.max_pressure, e.method, e.model "
        "ORDER BY e.name",
    )
    assert machines == [
        ["GB-7", 16.0, "table", None],
        ["GB-8", 10.5, "table", None],
        ["P-3", None, "table", None],
    ]
    assert _rows(
        graph_driver,
        "MATCH (a:Entity {type: 'Equipment'})-[r:LOCATED_IN]->(b:Entity {type: 'Room'}) "
        "RETURN a.name AS a, b.name AS b, r.method AS method ORDER BY a",
    ) == [["GB-7", "hall 7", "table"], ["GB-8", "hall 7", "table"]]
    assert rag.find_gaps() == {}
    # A table needs no model, so no chunk is left for extract_missing().
    status = "MATCH (c:Chunk) RETURN DISTINCT c.extraction_status AS status"
    assert _rows(graph_driver, status) == [["done"]]
    assert rag.extract_missing().chunks == 0


@pytest.mark.integration
def test_what_has_no_clear_place_is_reported_and_not_written(
    load: Any, graph_driver: Any
) -> None:
    _, report = load()
    left_out = {(item.reason, item.item) for item in report.left_out}
    assert left_out == {
        ("column without a clear header", "column 4: 2 values, e.g. 99"),
        ("column that the mapping does not name", "Remark: 1 values, e.g. loud"),
        ("row without a name", "row 5: Pressure: 12 bar; Hall: hall 9"),
        ("value that does not fit its attribute", "P-3: max_pressure = high"),
    }
    assert sorted(_rows(graph_driver, "MATCH (e:Entity) RETURN e.name")) == [
        ["GB-7"],
        ["GB-8"],
        ["P-3"],
        ["hall 7"],
    ]


@pytest.mark.integration
def test_each_table_is_one_element_with_all_its_chunks(
    load: Any, graph_driver: Any
) -> None:
    table = "\n".join(MAPPING.splitlines()[2:])
    rows = [f"M-{n};{n} bar;hall {n}" for n in range(100)]
    rag, _ = load("\n".join(["", "Tag;Pressure;Hall", *rows]), f"{MAPPING}{table}\n")
    first, second = _rows(
        graph_driver,
        "MATCH (d:ContentDocument)-[:HAS_ELEMENT]->(e:ContentElement) "
        "-[:HAS_CHUNK]->(c:Chunk) "
        "RETURN e.seq AS seq, e.kind AS kind, e.text AS text, count(c) AS chunks "
        "ORDER BY seq",
    )
    assert (first[0], second[0]) == (0, 1)
    assert first[1:] == second[1:]
    assert first[1] == "table"
    assert len(first[2].splitlines()) == 100
    assert first[3] > 1
    assert rag.find_gaps() == {}


@pytest.mark.integration
def test_a_header_that_exists_twice_is_not_clear(load: Any, graph_driver: Any) -> None:
    rows = "\nTag;Pressure;Pressure\nGB-7;16;20\n"
    hall = "      Hall: {relation: LOCATED_IN, type: Room}\n"
    _, report = load(rows, MAPPING.replace(hall, ""))
    assert [item.item for item in report.left_out] == [
        "column 2: 1 values, e.g. 16",
        "column 3: 1 values, e.g. 20",
    ]
    assert _rows(
        graph_driver, "MATCH (e:Entity {type: 'Equipment'}) RETURN e.max_pressure"
    ) == [[None]]


@pytest.mark.integration
def test_the_rows_can_be_searched_as_text(load: Any) -> None:
    rag, _ = load()
    context = rag.query("Which machine is loud?", mode="chunks").context
    (chunk,) = context.chunks
    assert "Tag: GB-7; Pressure: 16 bar; Hall: hall 7" in chunk.text
    assert "Remark: loud" in chunk.text


@pytest.mark.integration
def test_a_table_can_have_one_thing_in_each_column(
    load: Any, graph_driver: Any
) -> None:
    mapping = """
tables:
  - file: machines.csv
    layout: columns
    type: Equipment
    name: Tag
    columns: {Pressure: {attribute: max_pressure}}
"""
    load("Tag,GB-7,GB-8\nPressure,16,10\n", mapping)
    assert _rows(
        graph_driver,
        "MATCH (e:Entity {type: 'Equipment'}) RETURN e.name, e.max_pressure ORDER BY e.name",
    ) == [["GB-7", 16.0], ["GB-8", 10.0]]


@pytest.mark.integration
def test_a_part_belongs_to_the_thing_of_its_row(load: Any, graph_driver: Any) -> None:
    mapping = """
tables:
  - file: machines.csv
    type: Equipment
    name: Tag
    columns: {Fan: {relation: PART_OF, type: Component}}
"""
    load("Tag;Fan\nGB-7;fan\nGB-8;fan\n", mapping)
    keys = _rows(
        graph_driver,
        "MATCH (e:Entity {type: 'Component'}) RETURN e.canonical_key ORDER BY e.canonical_key",
    )
    assert keys == [["Component:gb 7/fan"], ["Component:gb 8/fan"]]


def test_a_value_can_become_a_thing_that_is_named_after_its_column(
    tmp_path: Path,
) -> None:
    spec = load_ontology(FILE)
    path = tmp_path / "t.csv"
    path.write_text("Tag;Guard\nGB-7;12\n", encoding="utf-8")
    (tmp_path / "tables.yaml").write_text(
        "tables:\n  - {file: t.csv, type: Equipment, name: Tag, columns: "
        "{Guard: {relation: PART_OF, type: Equipment, attribute: max_pressure, "
        "name: guard}}}\n",
        encoding="utf-8",
    )
    (mapping,) = load_tables(tmp_path / "tables.yaml", spec)
    table = read_table(path, [mapping], title="t", size=400)
    ((_, extraction),) = table.found
    assert [(e.name, e.attributes) for e in extraction.entities] == [
        ("GB-7", {}),
        ("guard", {"max_pressure": "12"}),
    ]


@pytest.mark.integration
def test_the_same_table_twice_changes_nothing(load: Any, graph_driver: Any) -> None:
    count = "MATCH (n) RETURN count(n)"
    load()
    before = _rows(graph_driver, count)
    load()
    assert _rows(graph_driver, count) == before
    load(mapping=MAPPING.replace("{attribute: max_pressure}", "{attribute: tag}"))
    assert ["16 bar", None] in _rows(
        graph_driver,
        "MATCH (e:Entity {type: 'Equipment'}) RETURN e.tag, e.max_pressure",
    )
    load("\nTag;Pressure;Hall\nGB-7;16;hall 7\n")
    assert _rows(
        graph_driver, "MATCH (e:Entity {type: 'Equipment'}) RETURN e.name"
    ) == [["GB-7"]]


@pytest.mark.integration
def test_five_thousand_rows_need_no_model(load: Any, graph_driver: Any) -> None:
    rows = [f"M-{n};{n % 40} bar;hall {n % 9}" for n in range(5000)]
    _, report = load("\n".join(["", "Tag;Pressure;Hall", *rows]))
    assert (report.entities, report.left_out) == (5009, [])
    assert _rows(graph_driver, "MATCH ()-[r:LOCATED_IN]->() RETURN count(r)") == [
        [5000]
    ]


@pytest.mark.integration
def test_a_spreadsheet_has_sheets_and_merged_cells(
    load: Any, graph_driver: Any, tmp_path: Path
) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    book.active.append(["nothing", "here"])
    sheet = book.create_sheet("Machines")
    for row in (["Tag", "Hall"], ["GB-7", "hall 7"], ["GB-8", None], ["P-3", 9]):
        sheet.append(row)
    sheet.merge_cells("B2:B3")
    book.save(tmp_path / "machines.xlsx")
    mapping = """
tables:
  - file: machines.xlsx
    sheet: Machines
    type: Equipment
    name: Tag
    columns: {Hall: {relation: LOCATED_IN, type: Room}}
"""
    load("", mapping, name="machines.xlsx")
    assert _rows(
        graph_driver,
        "MATCH (a:Entity {type: 'Equipment'})-[:LOCATED_IN]->(b:Entity {type: 'Room'}) "
        "RETURN a.name AS a, b.name AS b ORDER BY a",
    ) == [["GB-7", "hall 7"], ["GB-8", "hall 7"], ["P-3", "9"]]


@pytest.mark.integration
def test_a_table_without_a_mapping_is_an_error(load: Any) -> None:
    with pytest.raises(ConfigError, match=r"other\.csv"):
        load(name="other.csv")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("type: Equipment", "type: Person"), "Person"),
        (("max_pressure", "weight"), "weight"),
        (("LOCATED_IN", "OWNED_BY"), "OWNED_BY"),
        (("type: Room", "type: Material"), "LOCATED_IN"),
        (("{attribute: max_pressure}", "{}"), "Pressure"),
        (("tables:", "table:"), "tables"),
    ],
)
def test_a_mapping_must_fit_the_ontology(
    tmp_path: Path, change: tuple[str, str], message: str
) -> None:
    path = tmp_path / "tables.yaml"
    path.write_text(MAPPING.replace(*change), encoding="utf-8")
    with pytest.raises(OntologyError, match=message):
        load_tables(path, load_ontology(FILE))


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("16 bar", 16.0),
        ("10,5 bar", 10.5),
        ("1.234,5 kW", 1234.5),
        ("1,234.5 kW", 1234.5),
        ("1.234.567", 1234567.0),
        ("-0.125", -0.125),
        ("from 3 to 5", 3.0),
        ("3, 4 and 5", 3.0),
        ("1.2.3", None),
        ("1.234", 1.234),
        ("high", None),
    ],
)
def test_a_number_is_read_with_its_separators(text: str, number: float | None) -> None:
    assert convert(text, "number") == number


def test_a_mapping_may_use_what_the_type_above_has(tmp_path: Path) -> None:
    spec = load_ontology(FILE)
    pump = {"id": "t11", "name": "Pump", "parent": "Equipment", "attributes": []}
    spec.types.append(spec.types[0].model_copy(update=pump | {"key": None}))
    path = tmp_path / "tables.yaml"
    path.write_text(MAPPING.replace("type: Equipment", "type: Pump"), encoding="utf-8")
    (table,) = load_tables(path, spec)
    assert table.type == "Pump"


@pytest.mark.integration
@pytest.mark.parametrize("sign", ["-", "\u2013", "--", "...", "./."])
def test_a_cell_with_only_a_dash_is_empty(
    load: Any, graph_driver: Any, sign: str
) -> None:
    rows = f"Tag;Pressure;Hall\nP-1;{sign};{sign}\nP-2;16 bar;{sign}\n{sign};;hall 7\n"
    _, report = load(rows, MAPPING.replace("header: 2", "header: 1"))
    assert sorted(_rows(graph_driver, "MATCH (e:Entity) RETURN e.name")) == [
        ["P-1"],
        ["P-2"],
    ]
    assert _rows(graph_driver, "MATCH ()-[r:LOCATED_IN]->() RETURN r") == []
    assert [item.reason for item in report.left_out] == ["row without a name"]


@pytest.mark.integration
def test_a_date_cell_of_a_spreadsheet_is_a_date(
    load: Any, graph_driver: Any, tmp_path: Path
) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    book.active.append(["Tag", "Tested"])
    book.active.append(["GB-7", datetime(2024, 1, 31)])  # noqa: DTZ001
    book.active.append(["GB-8", "2024-02-01"])
    book.save(tmp_path / "machines.xlsx")
    mapping = """
tables:
  - file: machines.xlsx
    type: Equipment
    name: Tag
    columns: {Tested: {attribute: tested_on}}
"""
    _, report = load("", mapping, name="machines.xlsx")
    assert report.left_out == []
    assert _rows(
        graph_driver,
        "MATCH (e:Entity {type: 'Equipment'}) RETURN e.name, e.tested_on ORDER BY e.name",
    ) == [["GB-7", "2024-01-31"], ["GB-8", "2024-02-01"]]
