"""Counting and aggregating over ordered statements, against real backends."""

from __future__ import annotations

from typing import Any

import pytest

from runic.ogm import Vector, alias, score, select
from runic.ogm.query.expressions import collect, count
from runic.ogm.session.session import Session
from tests.runic.ogm.catalog_models import Message
from tests.runic.ogm.integration.test_catalog_parity_live import (
    _backend_of,
    _ensure_search_indexes,
)

pytestmark = pytest.mark.integration

#: Backends the parity fixture can build a vector index for.
_INDEXED = frozenset({"falkordb", "memgraph", "neo4j", "relatedb"})

_M = alias(Message, "m")


@pytest.fixture
def embedded(graph_driver: Any) -> Any:
    """Three messages whose distance to ``[1, 0, 0, 0]`` runs c, a, b.

    The order differs from both insertion and id order, so a ranking that was
    lost cannot pass by accident.
    """
    backend = _backend_of(graph_driver)
    if backend not in _INDEXED:
        pytest.skip(f"{backend}: no vector index in this fixture")
    _ensure_search_indexes(graph_driver, backend)
    with Session(graph_driver) as session:
        for key, vector in (
            ("a", [0.5, 0.5, 0.0, 0.0]),
            ("b", [0.0, 1.0, 0.0, 0.0]),
            ("c", [1.0, 0.0, 0.0, 0.0]),
        ):
            session.add(Message(id=key, subject="same", embedding=Vector(vector)))
        session.commit()
    return graph_driver


def _search(session: Session) -> Any:
    return session.vector_search(
        _M,  # ty: ignore[invalid-argument-type]
        field=Message.embedding,
        vector=[1.0, 0.0, 0.0, 0.0],
        k=3,
    )


@pytest.mark.parametrize("shape", ["plain", "ordered", "skipped", "limited"])
def test_vector_search_count(embedded: Any, shape: str) -> None:
    with Session(embedded) as session:
        search = _search(session)
        if shape == "ordered":
            search.order_by(_M.id)
        elif shape == "skipped":
            search.skip(1)
        elif shape == "limited":
            search.limit(1)

        assert search.count() == 3


def test_vector_search_collects_closest_first(embedded: Any) -> None:
    with Session(embedded) as session:
        rows = _search(session).project(collect(_M.id).as_("ids")).all_rows()

    assert rows == [{"ids": ["c", "a", "b"]}]


def test_vector_search_aggregates_by_group(embedded: Any) -> None:
    with Session(embedded) as session:
        rows = (
            _search(session)
            .project(
                _M.subject.as_("subject"),
                count().as_("hits"),
            )
            .all_rows()
        )

    assert rows == [{"subject": "same", "hits": 3}]


def test_vector_search_distinct_keeps_the_ranking(embedded: Any) -> None:
    with Session(embedded) as session:
        rows = _search(session).project(_M.id.as_("id")).distinct().limit(2).all_rows()

    assert [row["id"] for row in rows] == ["c", "a"]


def test_vector_search_distinct_with_the_score(embedded: Any) -> None:
    with Session(embedded) as session:
        rows = (
            _search(session)
            .project(
                _M.id.as_("id"),
                score().as_("distance"),
            )
            .distinct()
            .all_rows()
        )

    assert [row["id"] for row in rows] == ["c", "a", "b"]


def test_select_count_ignores_ordering_and_paging(graph_driver: Any) -> None:
    with Session(graph_driver) as session:
        session.add(Message(id="a"))
        session.add(Message(id="b"))
        session.commit()
        stmt = select(_M).order_by(_M.id).skip(1).limit(1)

        assert session.count(stmt) == 2
