"""Things and values from tables, read with a saved mapping and without a model.

A large table is too long for a small model, and a value must not move to the wrong
column.  So a person or a tool writes once what each column means, and code reads
the rows::

    tables:
      - file: machines.xlsx
        sheet: Machines
        type: Equipment
        name: Tag
        columns:
          Pressure: {attribute: max_pressure}
          Hall: {relation: LOCATED_IN, type: Room}
          Oil: {relation: HAS_VALUE, type: Parameter, attribute: value}

The first column gives a value to the thing of the row.  The second one links it
with another thing whose name is in the cell.  The third one links it with a thing
that is named after the column and has the cell as its value.

With ``layout: columns`` the table has one thing in each column, and the headers
stand in the first column.  A column without a clear header is reported and never
guessed.
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from runic.rag.core.domain import (
    Block,
    Chunk,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    LeftOut,
)
from runic.rag.core.exceptions import ConfigError, OntologyError
from runic.rag.documents.content import document_id
from runic.rag.extraction.facts import FactBuilder

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from runic.rag.ontology.file import OntologyFile

__all__ = ["ColumnRule", "TableContent", "TableMapping", "load_tables", "read_table"]

_METHOD = "table"
_SPREADSHEETS = frozenset([".xlsx", ".xlsm"])
_DELIMITERS = ";,\t|"
# A dash or dots in a cell say that there is no value.
_NO_VALUE = re.compile(r"[\s.,/_\-\u2010-\u2015\u2026\u2212]*")

type _Rows = list[list[str]]


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ColumnRule(_Strict):
    """What the cells of one column mean (see the module text)."""

    attribute: str | None = None
    relation: str | None = None
    type: str | None = None
    name: str | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.relation is None and self.attribute is None:
            raise ValueError("a column needs an attribute or a relation")
        if (self.relation is None) != (self.type is None):
            raise ValueError("a relation needs the type of the other thing")
        return self


class TableMapping(_Strict):
    """How one table is read. ``header`` counts from 1."""

    file: str
    sheet: str | None = None
    layout: Literal["rows", "columns"] = "rows"
    header: int = Field(default=1, ge=1)
    delimiter: str | None = Field(default=None, min_length=1, max_length=1)
    type: str
    name: str
    columns: dict[str, ColumnRule] = Field(default_factory=dict)


class _TablesFile(_Strict):
    tables: list[TableMapping]


@dataclass(frozen=True)
class TableContent:
    """The tables of one file, their chunks, and what each row says."""

    blocks: list[Block] = field(default_factory=list)
    chunks: list[Chunk] = field(default_factory=list)
    found: list[tuple[Chunk, Extraction]] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)


def load_tables(path: str | Path, spec: OntologyFile) -> list[TableMapping]:
    """Read the mappings at *path* and check them against the ontology."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        tables = _TablesFile.model_validate(data).tables
    except yaml.YAMLError as exc:
        raise OntologyError(f"{path} is not valid YAML: {exc}") from exc
    except ValidationError as exc:
        problems = [
            f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
            for error in exc.errors()
        ]
        raise OntologyError(f"{path}: {'; '.join(problems)}") from exc
    problems = [problem for table in tables for problem in _problems(table, spec)]
    if problems:
        raise OntologyError(f"{path}: {'; '.join(problems)}")
    return tables


def _problems(table: TableMapping, spec: OntologyFile) -> Iterator[str]:
    """Yield everything in *table* that the ontology does not have."""
    rules = FactBuilder(spec)
    attributes = {t: {a.name for a in found} for t, found in rules.attributes.items()}
    if table.type not in attributes:
        yield f"{table.file}: there is no type {table.type}"
        return
    for header, rule in table.columns.items():
        where = f"{table.file}, {header}"
        owner = rule.type or table.type
        if owner not in attributes:
            yield f"{where}: there is no type {owner}"
        elif rule.attribute is not None and rule.attribute not in attributes[owner]:
            yield f"{where}: {owner} has no attribute {rule.attribute}"
        if (
            rule.relation is not None
            and owner in attributes
            and rules.orient(table.type, rule.relation, owner) is None
        ):
            yield f"{where}: there is no {table.type} {rule.relation} {owner}"


def read_table(
    path: str | Path, tables: Sequence[TableMapping], *, title: str, size: int
) -> TableContent:
    """Read the tables of the file at *path*.

    Every table is one block, and every row becomes one line of text.  Lines are
    joined into chunks of about *size* characters, so a row can be found by a search
    too.
    """
    source = str(path)
    root = document_id(source)
    content = TableContent()
    for table in tables:
        rows = _read(Path(path), table)
        if table.layout == "columns":
            rows = [list(column) for column in zip(*rows, strict=True)]
        body = _Body(table, rows)
        content.left_out.extend(body.left_out())
        headings = (table.sheet,) if table.sheet else ()
        parts = list(body.chunks(size))
        text = "\n".join(line for lines, _ in parts for line in lines)
        position = len(content.blocks)
        content.blocks.append(Block(text=text, headings=headings, kind="table"))
        for lines, extractions in parts:
            number = len(content.chunks)
            chunk = Chunk(
                id=f"{root}-c{number}",
                text="\n".join(lines),
                seq=number,
                source=source,
                title=title,
                headings=headings,
                kind="table",
                blocks=(position,),
            )
            content.chunks.append(chunk)
            content.found.extend((chunk, extraction) for extraction in extractions)
    return content


class _Body:
    """The rows below the header of one table."""

    def __init__(self, table: TableMapping, rows: _Rows) -> None:
        if len(rows) < table.header:
            raise ConfigError(f"{table.file} has no row {table.header} for the header")
        self._table = table
        self._rows = rows[table.header :]
        headers = rows[table.header - 1]
        often = Counter(headers)
        # A header that is empty or exists twice does not say what a value is.
        self._headers = [h if h and often[h] == 1 else "" for h in headers]
        missing = {table.name, *table.columns} - set(headers)
        if missing:
            names = ", ".join(sorted(missing))
            raise ConfigError(f"{table.file} has no column {names}")

    def left_out(self) -> list[LeftOut]:
        """Report columns that are not read and rows without a name."""
        known = {self._table.name, *self._table.columns}
        items: list[LeftOut] = []
        for index, header in enumerate(self._headers):
            values = [row[index] for row in self._rows if row[index]]
            if header in known or not values:
                continue
            reason = "column that the mapping does not name"
            if not header:
                reason = "column without a clear header"
            shown = header or f"column {index + 1}"
            text = f"{shown}: {len(values)} values, e.g. {values[0]}"
            items.append(LeftOut(reason=reason, item=text))
        for number, row in enumerate(self._rows, self._table.header + 1):
            if any(row) and not self._cells(row).get(self._table.name):
                text = f"row {number}: {self._line(row)}"
                items.append(LeftOut(reason="row without a name", item=text))
        return items

    def chunks(self, size: int) -> Iterator[tuple[list[str], list[Extraction]]]:
        """Yield the lines of each chunk with what their rows say."""
        lines: list[str] = []
        found: list[Extraction] = []
        for row in self._rows:
            if not any(row):
                continue
            line = self._line(row)
            if lines and sum(map(len, lines)) + len(lines) + len(line) > size:
                yield lines, found
                lines, found = [], []
            lines.append(line)
            found.append(self._extraction(row))
        if lines:
            yield lines, found

    def _cells(self, row: list[str]) -> dict[str, str]:
        """Return the cells with a value. A dash says that there is none."""
        return {
            header: cell
            for header, cell in zip(self._headers, row, strict=True)
            if header and not _NO_VALUE.fullmatch(cell)
        }

    def _line(self, row: list[str]) -> str:
        names = [h or f"column {n}" for n, h in enumerate(self._headers, 1)]
        return "; ".join(f"{h}: {c}" for h, c in zip(names, row, strict=True) if c)

    def _extraction(self, row: list[str]) -> Extraction:
        cells = self._cells(row)
        name = cells.get(self._table.name)
        if not name:
            return Extraction()
        values: dict[str, Any] = {}
        others: list[ExtractedEntity] = []
        relations: list[ExtractedRelation] = []
        for header, rule in self._table.columns.items():
            cell = cells.get(header)
            if not cell:
                continue
            if rule.relation is None or rule.type is None:
                values[rule.attribute or ""] = cell
                continue
            other = cell if rule.attribute is None else rule.name or header
            others.append(
                ExtractedEntity(
                    name=other,
                    type=rule.type,
                    quote=cell,
                    attributes={rule.attribute: cell} if rule.attribute else {},
                    method=_METHOD,
                )
            )
            relations.append(
                ExtractedRelation(
                    source=name,
                    source_type=self._table.type,
                    target=other,
                    target_type=rule.type,
                    rel_type=rule.relation,
                    quote=cell,
                    method=_METHOD,
                )
            )
        thing = ExtractedEntity(
            name=name,
            type=self._table.type,
            quote=name,
            attributes=values,
            method=_METHOD,
        )
        return Extraction(entities=[thing, *others], relations=relations)


# ── Files ───────────────────────────────────────────────────────────────────


def _read(path: Path, table: TableMapping) -> _Rows:
    """Return all cells as text, with the same number of cells in every row."""
    if path.suffix.lower() in _SPREADSHEETS:
        rows = _read_spreadsheet(path, table.sheet)
    else:
        rows = _read_csv(path, table)
    width = max(map(len, rows), default=0)
    return [
        [" ".join(cell.split()) for cell in row] + [""] * (width - len(row))
        for row in rows
    ]


def _read_csv(path: Path, table: TableMapping) -> _Rows:
    lines = path.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    delimiter = table.delimiter
    if delimiter is None:
        head = "".join(lines[: table.header])
        delimiter = max(_DELIMITERS, key=head.count)
    return [list(row) for row in csv.reader(lines, delimiter=delimiter)]


def _read_spreadsheet(path: Path, sheet: str | None) -> _Rows:
    """Read a sheet. A merged cell counts for all cells that it covers."""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ConfigError(
            "Spreadsheets need the openpyxl package: "
            "pip install 'runic-py[graphrag-openai,graphrag-tables]'"
        ) from exc
    # data_only gives the stored result of a formula and not its text.
    book = load_workbook(path, data_only=True)
    if sheet is not None and sheet not in book.sheetnames:
        raise ConfigError(f"{path.name} has no sheet {sheet}")
    page = book[sheet] if sheet is not None else book.worksheets[0]
    rows = [
        [_cell_text(value) for value in row] for row in page.iter_rows(values_only=True)
    ]
    for area in page.merged_cells.ranges:
        left, top, right, bottom = area.bounds
        value = rows[top - 1][left - 1]
        for row in rows[top - 1 : bottom]:
            row[left - 1 : right] = [value] * (right - left + 1)
    return rows


def _cell_text(value: Any) -> str:
    """Return a cell as text. A date in a spreadsheet always has a time."""
    if value is None:
        return ""
    if isinstance(value, datetime) and value.time() == time.min:
        return value.date().isoformat()
    return str(value)
