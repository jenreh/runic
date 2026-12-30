"""What a question may use, and what a document is called."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest

from runic.rag.domain import DocumentRelation, StoredDocument
from runic.rag.services.scope import Scope, as_day

DAY = date(2026, 7, 1)


def _doc(
    source: str, *replaces: str, title: str = "PS-7", **more: Any
) -> StoredDocument:
    relations = [DocumentRelation(kind="replaces", target=t) for t in replaces]
    return StoredDocument(
        source=source, title=title, metadata=more, relations=relations
    )


def test_a_document_is_shown_with_its_version() -> None:
    assert _doc("a").name == "PS-7"
    assert _doc("a", version="2").name == "PS-7, version 2"
    assert _doc("a", version=2.0).name == "PS-7, version 2"
    assert _doc("a", title="", version="2").name == "a, version 2"


@pytest.mark.parametrize(
    ("metadata", "note"),
    [
        ({}, ""),
        ({"valid_from": "2026-01-01"}, ""),
        ({"valid_to": "2026-06-30"}, "only valid until 2026-06-30"),
        ({"valid_from": "2027-01-01"}, "only valid from 2027-01-01"),
        (
            {"valid_from": "2026-01-01", "valid_to": "2026-06-30"},
            "only valid from 2026-01-01 until 2026-06-30",
        ),
    ],
)
def test_the_note_says_why_a_document_is_not_valid(
    metadata: dict[str, str], note: str
) -> None:
    scope = Scope.on(DAY, [_doc("a", **metadata)])
    assert scope.documents["a"].note == note
    assert scope.without == ({"a"} if note else set())


def test_the_note_names_the_successor() -> None:
    scope = Scope.on(DAY, [_doc("v1"), _doc("v2", "v1")])
    assert scope.documents["v1"].note == "replaced by v2"


def test_only_documents_with_the_same_name_are_shown_with_their_source() -> None:
    documents = [
        _doc("a"),
        _doc("b"),
        _doc("c", version="2"),
        _doc("d", title="P-3"),
        _doc("old", title="P-3", valid_to="2020-01-01"),
    ]
    assert Scope.on(DAY, documents).names == {
        "a": "PS-7 (a)",
        "b": "PS-7 (b)",
        "c": "PS-7, version 2",
        "d": "P-3",
    }


def test_a_question_can_ask_for_a_document_that_is_not_valid() -> None:
    documents = [_doc("v1"), _doc("v2", "v1"), _doc("other", valid_to="2020-01-01")]
    assert Scope.on(DAY, documents).without == {"v1", "other"}
    assert Scope.on(DAY, documents, only={"source": "v1"}).without == {"other"}
    assert Scope.on(DAY, documents, only={"version": "1"}).without == {"v1", "other"}
    assert Scope.on(DAY, documents, include_outdated=True).without == set()


def test_a_scope_can_be_limited_further() -> None:
    documents = [_doc("a"), _doc("b"), _doc("old", valid_to="2020-01-01")]
    limited = Scope.on(DAY, documents).limited_to(["a", "old"])
    assert limited.without == {"b", "old"}
    assert limited.names == {"a": "PS-7 (a)"}


def test_a_day_can_be_a_text_or_a_date() -> None:
    assert as_day("2026-07-01") == as_day(DAY) == DAY
    assert as_day(datetime(2026, 7, 1, 10)).isoformat() == "2026-07-01"  # noqa: DTZ001
    assert isinstance(as_day(None), date)
