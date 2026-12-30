"""The file with corrections by hand (``corrections.jsonl``).

A person who works with the graph finds single facts that are missing or wrong.
Each correction is one line of JSON.  Nobody edits a line; an entry with the
action ``withdraw`` takes an earlier one back.  Types and relations are named by
their ``id`` in the ontology file, so a new name there changes no entry.

This entry says that a relation is wrong::

    {
        "id": "c0001",
        "action": "remove",
        "kind": "relation",
        "old": {
            "relation": "r02",
            "from": {"type": "t01", "name": "GB-7"},
            "to": {"type": "t05", "name": "hall 7"},
        },
        "source": {"document": "manual", "page": 4, "quote": "GB-7 stands in hall 7"},
    }

:mod:`runic.rag.corrections.service` applies the entries to a graph.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from runic.rag.core.exceptions import CorrectionError

__all__ = [
    "Correction",
    "Place",
    "RelationRef",
    "ThingRef",
    "active_corrections",
    "load_corrections",
]


class _Entry(BaseModel):
    # Fields for people, e.g. the reason, may stand beside those that runic reads.
    model_config = ConfigDict(frozen=True, extra="ignore", populate_by_name=True)


class Place(_Entry):
    """Where a fact stands. The words around the quote tell equal quotes apart."""

    document: str
    quote: str = Field(min_length=1)
    page: int | None = None
    before: str = ""
    after: str = ""


class ThingRef(_Entry):
    """A thing by the id of its type, its name and the name of its owner."""

    type: str
    name: str = Field(min_length=1)
    within: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict)
    source: Place | None = None

    def __str__(self) -> str:
        return f"{self.name} of {self.within}" if self.within else self.name


class RelationRef(_Entry):
    """A relation by its id and its two ends."""

    relation: str
    start: ThingRef = Field(alias="from")
    end: ThingRef = Field(alias="to")
    attributes: dict[str, Any] = Field(default_factory=dict)

    def __str__(self) -> str:
        return f"{self.start} {self.relation} {self.end}"


_Fact = ThingRef | RelationRef
_NEEDS = {
    "add": ("new",),
    "change": ("old", "new"),
    "remove": ("old",),
    "confirm": ("new",),
    "merge": ("old", "new"),
    "keep_apart": ("old",),
    "withdraw": ("withdraws",),
}


class Correction(_Entry):
    """One entry of the file."""

    id: str = Field(min_length=1)
    action: Literal[
        "add", "change", "remove", "confirm", "merge", "keep_apart", "withdraw"
    ]
    old: _Fact | list[ThingRef] | None = None
    new: _Fact | None = None
    source: Place | None = None
    withdraws: str | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        for name in _NEEDS[self.action]:
            if not getattr(self, name):
                raise ValueError(f"{self.action} needs {name!r}")
        two = self.action in ("merge", "keep_apart")
        if two != isinstance(self.old, list) and self.old is not None:
            raise ValueError(f"{self.action} needs {'a list' if two else 'one fact'}")
        if isinstance(self.old, list) and len(self.old) != 2:  # noqa: PLR2004
            raise ValueError("'old' needs two things")
        if self.action == "merge" and not isinstance(self.new, ThingRef):
            raise ValueError("'new' needs the thing that stays")
        if self.action == "change" and type(self.old) is not type(self.new):
            raise ValueError("'old' and 'new' need the same kind of fact")
        return self

    def digest(self) -> str:
        """Return a hash of the entry, to see whether it was edited."""
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]


def load_corrections(path: str | Path) -> list[Correction]:
    """Read and check all entries of the file at *path*, in their order."""
    entries: dict[str, Correction] = {}
    # Not splitlines(), because a quote from a PDF can hold other line separators.
    lines = Path(path).read_text(encoding="utf-8").split("\n")
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        where = f"{path}, line {number}"
        try:
            entry = Correction.model_validate_json(line)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
                for error in exc.errors()
            )
            raise CorrectionError(f"{where}: {problems}") from exc
        if entry.id in entries:
            raise CorrectionError(f"{where}: the entry {entry.id} exists twice")
        if entry.action == "withdraw" and entry.withdraws not in entries:
            raise CorrectionError(f"{where}: there is no entry {entry.withdraws} above")
        entries[entry.id] = entry
    return list(entries.values())


def active_corrections(entries: list[Correction]) -> list[Correction]:
    """Return the entries that nobody withdrew, without the withdrawals."""
    withdrawn: set[str] = set()
    active: list[Correction] = []
    # From the end, because a withdrawal can be withdrawn too.
    for entry in reversed(entries):
        if entry.id in withdrawn:
            continue
        if entry.action == "withdraw":
            withdrawn.add(entry.withdraws or "")
        else:
            active.append(entry)
    return active[::-1]
