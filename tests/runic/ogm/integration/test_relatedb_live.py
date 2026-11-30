"""OGM behaviour that only a running RelateDB can confirm."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from runic.ogm import Field, GeoLocation, Node, Vector, score
from runic.ogm.driver.relatedb import create_async_relatedb_driver
from runic.ogm.session.async_session import AsyncSession
from runic.ogm.session.session import Session
from tests._backends import enabled_backends, make_driver

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        "relatedb" not in enabled_backends(), reason="relatedb is not enabled"
    ),
]


class RelatePlace(Node, labels=["RelatePlace"]):
    id: str = Field(primary_key=True)
    name: str = Field(index_type="FULLTEXT")
    embedding: Vector | None = Field(default=None, index_type="VECTOR")
    location: GeoLocation | None = Field(default=None)


@pytest.fixture
def driver() -> Iterator[Any]:
    from runic.migrate.adapters.relatedb import RelateDBAdapter

    driver, cleanup = make_driver("relatedb", "neo4j")
    adapter = RelateDBAdapter(driver, "neo4j")
    adapter.create_fulltext_index("RelatePlace", "name")
    adapter.create_vector_index("RelatePlace", "embedding", 3, "cosine")
    with Session(driver) as session:
        session.add(
            RelatePlace(
                id="far",
                name="a coffee shop near the old railway station",
                embedding=Vector([0.0, 1.0, 0.0]),
            )
        )
        session.add(
            RelatePlace(
                id="near",
                name="coffee coffee house",
                embedding=Vector([1.0, 0.0, 0.0]),
                location=GeoLocation(52.5, 13.4),
            )
        )
        session.commit()
    yield driver
    cleanup()


def test_fulltext_search_ranks_by_relevance(driver: Any) -> None:
    with Session(driver) as session:
        search = session.fulltext_search(RelatePlace, query="coffee")
        assert [p.id for p in search.all()] == ["near", "far"]
        assert search.count() == 2
        rows = (
            session.fulltext_search(RelatePlace, query="coffee")
            .project(
                RelatePlace.id.as_("id"),  # ty: ignore[missing-attribute]
                score().as_("relevance"),
            )
            .all_rows()
        )

    assert rows[0]["relevance"] > rows[1]["relevance"]


def test_vector_search_returns_the_closest_first(driver: Any) -> None:
    with Session(driver) as session:
        search = session.vector_search(
            RelatePlace,
            field=RelatePlace.embedding,
            vector=[0.9, 0.1, 0.0],
            k=2,
        )
        places = search.all()
        assert search.count() == 2

    assert [p.id for p in places] == ["near", "far"]
    assert places[0].embedding == [1.0, 0.0, 0.0]
    assert places[0].location == GeoLocation(52.5, 13.4)


def test_a_typed_vector_written_by_another_tool_is_read(driver: Any) -> None:
    driver.execute(
        "MATCH (n:RelatePlace {id: 'far'}) "
        "SET n.embedding = vector([0.0, 0.5, 0.0], 3, FLOAT32)",
        {},
    )

    with Session(driver) as session:
        place = session.get(RelatePlace, "far")

    assert place is not None
    assert place.embedding == [0.0, 0.5, 0.0]


@pytest.mark.usefixtures("driver")
async def test_async_session_searches_and_writes() -> None:
    import os

    port = int(
        os.environ.get("RUNIC_RELATEDB_URI", "bolt://localhost:7689").rsplit(":", 1)[-1]
    )
    async_driver = create_async_relatedb_driver(
        port=port,
        password=os.environ.get("RUNIC_RELATEDB_PASSWORD", ""),
    )
    try:
        async with AsyncSession(async_driver) as session:
            session.add(RelatePlace(id="new", name="tea room"))
        async with AsyncSession(async_driver) as session:
            hits = await session.fulltext_search(RelatePlace, query="tea").all()
            closest = await session.vector_search(
                RelatePlace,
                field=RelatePlace.embedding,
                vector=[1.0, 0.0, 0.0],
                k=1,
            ).one()
    finally:
        await async_driver.close()

    assert [p.id for p in hits] == ["new"]
    assert closest is not None
    assert closest.id == "near"
