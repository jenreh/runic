"""Which documents are valid on a day, computed without a graph."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from runic.rag.core.domain import DocumentRelation, StoredDocument
from runic.rag.ingestion.report import IngestionReport
from runic.rag.versions.validity import DocumentsOnDay, check_relations

DAY = date(2026, 7, 1)


def not_valid(documents: list[StoredDocument], day: date) -> dict[str, str | None]:
    """Return the documents that are not valid on *day*, each with its successor."""
    return DocumentsOnDay(documents, day).outdated()


def _doc(source: str, *replaces: str, **metadata: Any) -> StoredDocument:
    return StoredDocument(
        source=source,
        title="PS-7",
        metadata=metadata,
        relations=[DocumentRelation(kind="replaces", target=t) for t in replaces],
    )


def test_a_document_without_dates_is_valid() -> None:
    assert not_valid([_doc("a"), _doc("b")], DAY) == {}


def test_a_replaced_document_is_not_valid() -> None:
    assert not_valid([_doc("v1"), _doc("v2", "v1")], DAY) == {"v1": "v2"}


def test_without_the_new_document_the_old_one_is_valid_again() -> None:
    assert not_valid([_doc("v1")], DAY) == {}


@pytest.mark.parametrize(
    ("metadata", "valid"),
    [
        ({"valid_from": "2026-07-01"}, True),
        ({"valid_from": "2026-07-02"}, False),
        ({"valid_to": "2026-07-01"}, True),
        ({"valid_to": "2026-06-30"}, False),
        ({"valid_from": "2026-01-01", "valid_to": "2026-12-31"}, True),
    ],
)
def test_both_dates_belong_to_the_time_of_validity(
    metadata: dict[str, str], valid: bool
) -> None:
    assert not_valid([_doc("a", **metadata)], DAY) == ({} if valid else {"a": None})


def test_a_successor_counts_from_its_own_first_day() -> None:
    documents = [_doc("v1"), _doc("v2", "v1", valid_from="2026-07-02")]
    assert not_valid(documents, DAY) == {"v2": None}
    assert not_valid(documents, date(2026, 7, 2)) == {"v1": "v2"}


def test_a_successor_that_has_expired_does_not_bring_the_old_one_back() -> None:
    documents = [_doc("v1"), _doc("v2", "v1", valid_to="2026-06-30")]
    assert not_valid(documents, DAY) == {"v1": "v2", "v2": None}


def test_the_successor_is_the_newest_one() -> None:
    documents = [
        _doc("v1"),
        _doc("v2", "v1"),
        _doc("v3", "v2"),
        _doc("v4", "v3", valid_from="2027-01-01"),
    ]
    assert not_valid(documents, DAY) == {"v1": "v3", "v2": "v3", "v4": None}


def test_of_two_successors_the_later_one_counts() -> None:
    documents = [
        _doc("v1"),
        _doc("late", "v1", valid_from="2026-06-01"),
        _doc("early", "v1", valid_from="2026-02-01"),
    ]
    assert not_valid(documents, DAY) == {"v1": "late"}


def test_a_relation_to_an_unknown_document_says_nothing() -> None:
    assert not_valid([_doc("v2", "v1")], DAY) == {}


def test_a_circle_in_the_graph_ends() -> None:
    # Two ingestions at the same time can state it.
    assert set(not_valid([_doc("a", "b"), _doc("b", "a")], DAY)) == {"a", "b"}


def _check(source: str, target: str, stored: list[StoredDocument]) -> None:
    relations = {document.source: document.relations for document in stored}
    check_relations(source, _doc(source, target).relations, relations)


def test_a_document_cannot_replace_itself() -> None:
    stored = [_doc("v2", "v1"), _doc("v3", "v2")]
    with pytest.raises(ValueError, match="v1 would replace itself"):
        _check("v1", "v1", [])
    with pytest.raises(ValueError, match="v1 would replace itself"):
        _check("v1", "v3", stored)
    _check("v4", "v3", stored)
    # What v2 has said until now does not count any more.
    _check("v2", "v0", [_doc("v2", "v1"), _doc("v0", "v3")])


def test_the_sum_of_reports_names_each_missing_document_once() -> None:
    reports = [
        IngestionReport(missing_documents=["a", "b"]),
        IngestionReport(missing_documents=["b"]),
    ]
    assert IngestionReport.total(reports).missing_documents == ["a", "b"]
