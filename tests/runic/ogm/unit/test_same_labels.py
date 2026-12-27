"""Two modules may define a class with the same name and labels.

This happens when an application loads the generated classes of two ontologies,
or a class of its own beside a built-in one.  A class then belongs to the other
classes of its module, like a name in Python.
"""

from __future__ import annotations

from typing import Any

import pytest

from runic.ogm import Edge, Field, Node, Relation, Session, select
from runic.ogm.core.metadata import metadata


def _module(name: str) -> dict[str, Any]:
    """Define a machine that needs a part, as the module *name* would."""

    def node(label: str, **extra: Any) -> type:
        body = {
            "id": Field(primary_key=True),
            "__module__": name,
            "__annotations__": {"id": str, **dict.fromkeys(extra, list[Any])},
            **extra,
        }
        return type(label, (Node,), body, labels=[label], primary_label=label)

    edge = type(
        "Needs", (Edge,), {"__module__": name, "__annotations__": {}}, type="NEEDS"
    )
    part = node("SamePart")
    machine = node(
        "SameMachine",
        parts=Relation(
            relationship="NEEDS",
            direction="OUTGOING",
            target="SamePart",
            edge_model="Needs",
        ),
    )
    return {"part": part, "machine": machine, "edge": edge}


@pytest.fixture
def modules() -> tuple[dict[str, Any], dict[str, Any]]:
    return _module("first_app"), _module("second_app")


def test_a_string_target_means_the_class_of_the_same_module(modules: Any) -> None:
    for module in modules:
        field = module["machine"].parts
        assert metadata.resolve_target("SamePart", field.owner) is module["part"]
        assert metadata.resolve_target("Needs", field.owner) is module["edge"]


def test_without_an_owner_the_first_class_is_still_used(modules: Any) -> None:
    assert metadata.resolve_target("SamePart") is modules[0]["part"]


def test_a_node_gets_the_class_that_was_asked_for(
    modules: Any, graph_driver: Any
) -> None:
    for number, module in enumerate(modules):
        machine, part = module["machine"], module["part"]
        with Session(graph_driver) as session:
            session.add(machine(id=f"m{number}"))
            session.add(part(id=f"p{number}"))
            session.commit()
            found = session.get(machine, f"m{number}")
            session.relate(
                found,
                machine.parts,
                session.get(part, f"p{number}"),
                edge=module["edge"](),
            )
        with Session(graph_driver) as session:
            again: Any = session.get(machine, f"m{number}")
            assert type(again) is machine
            assert [type(p) for p in again.parts] == [part]


def _own_part(name: str) -> tuple[Any, Any]:
    """Define a machine and a part that extend those of another module."""
    base = _module("shared_library")

    def extend(cls: type) -> type:
        label = cls.__name__
        body = {
            "__module__": name,
            "__annotations__": {"site": str | None},
            "site": Field(default=None),
        }
        return type(label, (cls,), body, labels=[label], primary_label=label)

    return extend(base["machine"]), extend(base["part"])


@pytest.mark.parametrize("fetch", [None, ["parts"]])
def test_an_inherited_relation_leads_to_the_class_of_the_same_module(
    graph_driver: Any, fetch: list[str] | None
) -> None:
    machine, part = _own_part("own_app")
    with Session(graph_driver) as session:
        session.add(machine(id="m"))
        session.add(part(id="p", site="Bonn"))
        session.commit()
        session.relate(session.get(machine, "m"), machine.parts, session.get(part, "p"))
    with Session(graph_driver) as session:
        owner: Any = session.get(machine, "m", fetch=fetch)
        (found,) = owner.parts
        assert type(found) is part
        assert found.site == "Bonn"


def test_an_inherited_relation_does_so_in_a_query(graph_driver: Any) -> None:
    machine, part = _own_part("query_app")
    with Session(graph_driver) as session:
        session.add(machine(id="m"))
        session.add(part(id="p", site="Bonn"))
        session.commit()
        session.relate(session.get(machine, "m"), machine.parts, session.get(part, "p"))
        statement = (
            select(machine).traverse(machine.parts, to="part").return_target("part")
        )
        (found,) = session.scalars(statement)
        assert type(found) is part
