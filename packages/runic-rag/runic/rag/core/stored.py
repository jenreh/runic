"""What a correction by hand reads from the graph and writes to it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

__all__ = ["StoredCorrection", "StoredRelation", "StoredThing", "source_of"]


def source_of(correction: str) -> str:
    """Return the name of an entry in the list of who states a value."""
    return f"correction {correction}"


@dataclass(frozen=True)
class StoredThing:
    """A thing of the graph with all its fields, but without its embedding."""

    key: str
    name: str
    type: str
    fields: dict[str, Any]
    quote: str = ""

    def names(self) -> list[str]:
        """Return the name and the other names."""
        return [self.name, *(self.fields.get("aliases") or [])]


@dataclass(frozen=True)
class StoredRelation:
    """A relation of the graph with the names and types of its ends."""

    start: StoredThing
    type: str
    end: StoredThing
    fields: dict[str, Any]

    @property
    def id(self) -> tuple[str, str, str]:
        """The keys of the ends and the type, which identify the relation."""
        return self.start.key, self.type, self.end.key


@dataclass
class StoredCorrection:
    """What an applied entry did, so that it can be taken back."""

    id: str
    digest: str
    readings: list[str] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)
    documents: list[str] = field(default_factory=list)
