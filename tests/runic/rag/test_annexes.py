"""Which annexes a contract has on a day, and which documents belong together.

All contracts are invented.  In most tests B replaces A from 1 May, and C is an annex
of A.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from time import perf_counter
from typing import Any

import pytest

from runic.rag.core.domain import DocumentRelation, StoredDocument
from runic.rag.versions.validity import DocumentsOnDay, check_relations

BEFORE = date(2026, 4, 30)
DAY = date(2026, 7, 1)
NEXT_YEAR = date(2027, 7, 1)


def _doc(source: str, *relations: str, **metadata: Any) -> StoredDocument:
    """Return a document; ``"drops C"`` is a relation to C."""
    pairs = [relation.split(" ", 1) for relation in relations]
    return StoredDocument(
        source=source,
        title=f"Paper {source}",
        metadata=metadata,
        relations=[DocumentRelation(kind=k, target=t) for k, t in pairs],
    )


A = _doc("A")
B = _doc("B", "replaces A", valid_from="2026-05-01")
C = _doc("C", "annex_of A")


def _annexes(
    source: str, documents: Iterable[StoredDocument], day: date = DAY
) -> dict[str, str]:
    return DocumentsOnDay(documents, day).annexes_of(source)


def _outdated(*documents: StoredDocument, day: date = DAY) -> set[str]:
    return set(DocumentsOnDay(documents, day).outdated())


def test_a_new_version_from_the_first_possible_day_is_no_error() -> None:
    """Many systems write 0001-01-01 for "no date", so it counts like a missing one."""
    new = _doc("B", "replaces A", valid_from="0001-01-01")
    documents = DocumentsOnDay([A, new, C], DAY)
    undated = DocumentsOnDay([A, _doc("B", "replaces A"), C], DAY)
    assert documents.annexes_of("A") == undated.annexes_of("A") == {"C": "A"}
    assert documents.annexes_of("B") == {"C": "A"}
    assert documents.related_to("A", ["replaces"], include_outdated=True) == {"B"}


# ── The table of the concept ────────────────────────────────────────────────


def test_a_new_contract_takes_over_the_annexes() -> None:
    assert _annexes("B", [A, B, C]) == {"C": "A"}
    assert _outdated(A, B, C) == {"A"}


def test_a_new_annex_takes_the_place_of_the_old_one() -> None:
    new = _doc("C2", "replaces C", valid_from="2026-06-01")
    assert _annexes("B", [A, B, C, new]) == {"C2": "A"}
    assert _outdated(A, B, C, new) == {"A", "C"}


def test_a_new_contract_can_drop_an_annex() -> None:
    drops = _doc("B", "replaces A", "drops C", valid_from="2026-05-01")
    assert _annexes("B", [A, drops, C]) == {}
    assert _outdated(A, drops, C) == {"A", "C"}


def test_a_new_annex_counts_from_its_own_first_day() -> None:
    new = _doc("C2", "replaces C", valid_from="2027-01-01")
    documents = [A, B, C, new]
    assert _annexes("B", documents) == {"C": "A"}
    assert _annexes("B", documents, NEXT_YEAR) == {"C2": "A"}
    assert _outdated(*documents) == {"A", "C2"}
    assert _outdated(*documents, day=NEXT_YEAR) == {"A", "C"}


def test_a_new_contract_can_have_annexes_of_its_own() -> None:
    own = _doc("D", "annex_of B")
    assert _annexes("B", [A, B, C, own]) == {"C": "A", "D": "B"}
    assert _outdated(A, B, C, own) == {"A"}


# ── The old contract ────────────────────────────────────────────────────────


def test_an_old_contract_has_the_annexes_of_its_last_valid_day() -> None:
    new = _doc("C2", "replaces C", valid_from="2026-05-01")
    drops = _doc("B", "replaces A", "drops D", valid_from="2026-05-01")
    late = _doc("E", "annex_of A", valid_from="2026-06-01")
    documents = [A, drops, C, new, _doc("D", "annex_of A"), late]
    assert _annexes("A", documents) == {"C": "A", "D": "A"}
    assert _annexes("B", documents) == {"C2": "A", "E": "A"}


def test_the_last_valid_day_can_also_be_a_date_of_the_contract() -> None:
    contract = _doc("A", valid_to="2026-03-31")
    new = _doc("C2", "replaces C", valid_from="2026-04-01")
    assert _annexes("A", [contract, C, new]) == {"C": "A"}
    assert _annexes("A", [contract, B, C, new]) == {"C": "A"}


def test_without_dates_an_old_contract_keeps_what_was_stated_for_it() -> None:
    contract = _doc("B", "replaces A")
    new = _doc("C2", "replaces C")
    assert _annexes("A", [A, contract, C, new]) == {"C": "A"}
    assert _annexes("B", [A, contract, C, new]) == {"C2": "A"}
    # The newer one of two annexes that were both stated for A.
    both = _doc("C2", "replaces C", "annex_of A")
    assert _annexes("A", [A, contract, C, both]) == {"C2": "A"}


def test_a_contract_that_has_not_started_has_the_annexes_of_its_first_day() -> None:
    documents = [A, B, C, _doc("D", "annex_of B")]
    assert _annexes("B", documents, BEFORE) == {"C": "A", "D": "B"}
    assert _outdated(*documents, day=BEFORE) == {"B", "D"}


# ── Several versions ────────────────────────────────────────────────────────


def test_annexes_go_through_all_versions() -> None:
    third = _doc("B3", "replaces B", valid_from="2026-06-01")
    assert _annexes("B3", [A, B, C, third]) == {"C": "A"}
    assert _outdated(A, B, C, third) == {"A", "B"}


def test_a_dropped_annex_does_not_come_back() -> None:
    drops = _doc("B", "replaces A", "drops C", valid_from="2026-05-01")
    third = _doc("B3", "replaces B", valid_from="2026-06-01")
    assert _annexes("B3", [A, drops, C, third]) == {}
    # Except if a later version states it again.
    again = _doc("C", "annex_of A", "annex_of B3")
    assert _annexes("B3", [A, drops, again, third]) == {"C": "B3"}
    assert _outdated(A, drops, again, third) == {"A", "B"}


@pytest.mark.parametrize("dropped", ["C", "C2"])
def test_an_annex_is_dropped_in_all_its_versions(dropped: str) -> None:
    drops = _doc("B", "replaces A", f"drops {dropped}", valid_from="2026-05-01")
    new = _doc("C2", "replaces C")
    assert _annexes("B", [A, drops, C, new]) == {}


@pytest.mark.parametrize("dropped", ["C", "C2"])
def test_a_contract_can_drop_an_annex_of_its_own(dropped: str) -> None:
    drops = _doc("B", f"drops {dropped}")
    own, new = _doc("C", "annex_of B"), _doc("C2", "replaces C")
    assert _annexes("B", [drops, own, new]) == {}
    assert _outdated(drops, own, new) == {"C", "C2"}
    # Another contract still uses it.
    shared = _doc("C", "annex_of B", "annex_of X")
    documents = [drops, shared, new, _doc("X")]
    assert _outdated(*documents) == {"C"}
    assert _annexes("X", documents) == {"C2": "X"}
    assert _related("B", *documents) == set()
    assert _related("C2", *documents) == {"X"}


def test_a_contract_can_have_a_new_annex_in_place_of_a_dropped_one() -> None:
    drops, own = _doc("B", "drops C"), _doc("C", "annex_of B")
    new = _doc("C2", "annex_of B", "replaces C")
    assert _annexes("B", [drops, own, new]) == {"C2": "B"}
    assert _outdated(drops, own, new) == {"C"}


# N is an amendment of B that ends annex C from 1 June.
CHANGE = _doc("N", "amends B", "drops C", valid_from="2026-06-01")
MAY = date(2026, 5, 31)


def test_an_amendment_can_end_an_annex_of_its_contract() -> None:
    documents = [A, B, C, CHANGE]
    assert _annexes("B", documents) == {}
    assert _outdated(*documents) == {"A", "C"}
    assert _annexes("B", documents, MAY) == {"C": "A"}
    assert _annexes("A", documents) == {"C": "A"}


def test_an_amendment_can_end_an_annex_that_was_stated_for_its_contract() -> None:
    own = _doc("C", "annex_of B")
    assert _annexes("B", [B, own, CHANGE]) == {}
    assert _outdated(B, own, CHANGE) == {"C"}
    assert _annexes("B", [B, own, CHANGE], MAY) == {"C": "B"}
    new = _doc("C2", "annex_of B")
    assert _annexes("B", [B, own, CHANGE, new]) == {"C2": "B"}


def test_an_amendment_ends_an_annex_only_for_its_contract() -> None:
    shared = _doc("C", "annex_of B", "annex_of X")
    documents = [B, shared, CHANGE, _doc("X")]
    assert _annexes("B", documents) == {}
    assert _annexes("X", documents) == {"C": "X"}
    assert _outdated(*documents) == set()


def test_a_later_contract_does_not_take_over_what_an_amendment_has_ended() -> None:
    documents = [A, B, C, CHANGE, _doc("B2", "replaces B", valid_from="2026-07-01")]
    assert _annexes("B2", documents) == {}
    # The amendment counted on the last valid day of B, but not on the one of A.
    assert _annexes("B", documents) == {}
    assert _annexes("A", documents) == {"C": "A"}


@pytest.mark.parametrize(
    "changes",
    [
        [_doc("N", "amends B", "drops C", valid_to="2026-06-15")],
        [CHANGE, _doc("N2", "replaces N", "amends B", valid_from="2026-06-15")],
    ],
    ids=["expired", "replaced"],
)
def test_an_amendment_that_no_longer_applies_ends_nothing(
    changes: list[StoredDocument],
) -> None:
    documents = [A, B, C, *changes]
    assert _annexes("B", documents, date(2026, 6, 10)) == {}
    assert _annexes("B", documents) == {"C": "A"}
    # This also holds for the last valid day of an old contract.
    later = _doc("B2", "replaces B", valid_from="2026-07-01")
    assert _annexes("B", [*documents, later]) == {"C": "A"}
    assert _annexes("B2", [*documents, later]) == {"C": "A"}


def test_only_one_contract_gets_a_new_annex() -> None:
    drops = _doc("B", "replaces A", "drops C", valid_from="2026-05-01")
    other = _doc("X")
    shared = _doc("C", "annex_of A", "annex_of X")
    new = _doc("C2", "annex_of B")
    documents = [A, drops, other, shared, new]
    assert _annexes("B", documents) == {"C2": "B"}
    assert _annexes("X", documents) == {"C": "X"}
    # X still uses C, so C stays valid.
    assert _outdated(*documents) == {"A"}


def test_a_stated_annex_is_not_shown_as_taken_over() -> None:
    new = _doc("C2", "replaces C", "annex_of B")
    assert _annexes("B", [A, B, C, new]) == {"C2": "B"}


# ── What is outdated together with another document ─────────────────────────


def test_an_annex_ends_with_its_contract() -> None:
    contract = _doc("A", valid_to="2026-06-30")
    part = _doc("P", "annex_of C")
    assert _outdated(contract, C, part) == {"A", "C", "P"}
    assert _outdated(contract, C, part, day=BEFORE) == set()


def test_an_annex_without_its_contract_in_the_graph_is_valid() -> None:
    assert _outdated(C) == set()
    # Also if another contract of it is known, and is not valid.
    shared = _doc("C", "annex_of A", "annex_of X")
    assert _outdated(shared, _doc("X", valid_to="2020-01-01")) == {"X"}


def test_a_removed_old_contract_does_not_bring_a_dropped_annex_back() -> None:
    drops = _doc("B", "replaces A", "drops C", valid_from="2026-05-01")
    assert _outdated(drops, C) == {"C"}
    assert _annexes("B", [B, C]) == {"C": "A"}


def test_a_change_of_a_contract_is_outdated_together_with_it() -> None:
    change = _doc("N", "amends A")
    assert _outdated(A, change) == set()
    assert _outdated(A, B, change) == {"A", "N"}
    assert _annexes("B", [A, B, change]) == {}


@pytest.mark.parametrize("kind", ["references", "translation_of"])
def test_other_relations_do_not_change_what_is_valid(kind: str) -> None:
    assert _outdated(A, B, _doc("R", f"{kind} A")) == {"A"}


def test_circles_in_the_graph_end() -> None:
    # Two ingestions at the same time can state them.
    one = _doc("P", "annex_of Q", "amends Q", "replaces R")
    two = _doc("Q", "annex_of P", "amends P")
    three = _doc("R", "replaces P", "annex_of P")
    assert _outdated(one, two) == set()
    assert _outdated(one, two, three) == {"P", "R", "Q"}


def test_a_long_chain_of_versions_is_no_problem() -> None:
    chain = [_doc(f"v{n}", f"replaces v{n - 1}") for n in range(1, 1500)]
    documents = [*chain, _doc("C", "annex_of v0")]
    assert _annexes("v1499", documents) == {"C": "v0"}


def test_old_contracts_do_not_depend_on_each_other() -> None:
    """The annexes of each old contract are looked up on a day of its own."""
    documents = []
    for n in range(1500):
        last = str(date(2020, 1, 1) + timedelta(days=n))
        contract = _doc(f"A{n}", valid_to=last)
        documents += [contract, _doc(f"C{n}", f"annex_of A{n}", "references A0")]
    there = DocumentsOnDay(documents, DAY)
    begin = perf_counter()
    found = [there.annexes_of(f"A{n}") for n in range(1500)]
    # This takes far less than a second, and with all documents each time about 8.
    assert perf_counter() - begin < 3
    assert found == [{f"C{n}": f"A{n}"} for n in range(1500)]


def test_many_old_contracts_can_share_one_annex() -> None:
    """The terms that belong to all contracts do not make each one read all others."""
    contracts = range(1500)
    documents = [_doc("T", *[f"annex_of A{n}" for n in contracts])]
    for n in contracts:
        documents += [
            _doc(f"A{n}"),
            _doc(f"B{n}", f"replaces A{n}", valid_from="2026-05-01"),
        ]
    there = DocumentsOnDay(documents, DAY)
    begin = perf_counter()
    found = [there.annexes_of(f"A{n}") for n in contracts]
    # This takes less than a second, and with all contracts each time about 9.
    assert perf_counter() - begin < 3
    assert found == [{"T": f"A{n}"} for n in contracts]


def test_the_reason_names_the_contract() -> None:
    documents = [A, B, C, _doc("N", "amends A")]
    states = {d.source: d for d in DocumentsOnDay(documents, DAY).described()}
    assert states["C"].valid
    assert not states["N"].valid
    assert states["N"].replaced_by is None
    assert states["N"].note == "belongs to A, which is not valid"


def test_the_reason_can_name_several_contracts() -> None:
    contracts = [_doc(source, valid_to="2026-01-31") for source in ("A", "X")]
    shared = _doc("C", "annex_of A", "annex_of X")
    states = DocumentsOnDay([*contracts, shared], DAY).described()
    assert states[-1].note == "belongs to A and X, which are not valid"


def test_the_reason_names_the_contract_that_has_dropped_its_annex() -> None:
    documents = [_doc("B", "drops C"), _doc("C", "annex_of B", valid_from="2026-01-01")]
    state = DocumentsOnDay(documents, DAY).described()[-1]
    assert (state.valid, state.dropped_by, state.outdated_with) == (False, ["B"], [])
    assert state.note == "no longer used by B"
    assert state.links == []


# ── What the documents are for each other, in words ─────────────────────────


def _links(source: str, *documents: StoredDocument) -> list[str]:
    return next(
        d.links
        for d in DocumentsOnDay(documents, DAY).described()
        if d.source == source
    )


def test_the_words_say_from_where_an_annex_was_taken_over() -> None:
    assert _links("C", A, C) == ["annex of Paper A"]
    assert _links("C", A, B, C) == ["annex of Paper B, taken over from Paper A"]
    new = _doc("C2", "replaces C")
    assert _links("C2", A, B, C, new) == [
        "replaces Paper C",
        "annex of Paper B, taken over from Paper A",
    ]


def test_the_words_name_the_contract_of_an_outdated_annex() -> None:
    drops = _doc("B", "replaces A", "drops C", valid_from="2026-05-01")
    assert _links("C", A, drops, C) == ["annex of Paper A (replaced by B)"]
    assert _links("B", A, drops, C) == ["replaces Paper A", "no longer uses Paper C"]
    assert _links("C", C) == ["annex of A"]


def test_the_words_name_the_successor_of_a_document() -> None:
    letter = _doc("R", "references A")
    assert _links("R", A, B, letter) == ["mentions Paper A (replaced by B)"]
    other = _doc("R", "amends A", "translation_of A")
    assert _links("R", A, B, other) == [
        "amends Paper A (replaced by B)",
        "translation of Paper A (replaced by B)",
    ]


def test_a_mention_says_nothing_new_about_a_related_document() -> None:
    amends = _doc("R", "amends A", "references A", "references C")
    assert _links("R", A, C, amends) == ["amends Paper A", "mentions Paper C"]


def test_a_document_with_many_mentions_names_only_some_of_them() -> None:
    others = [_doc(f"D{n:02}") for n in range(30)]
    new = _doc("D06b", "replaces D06")
    letter = _doc("R", *(f"references {other.source}" for other in others))
    links = _links("R", *others, new, letter)
    # The outdated one comes first, because its successor matters most.
    assert links[0] == "mentions Paper D06 (replaced by D06b)"
    assert links[1:10] == [
        f"mentions Paper D{n:02}" for n in (0, 1, 2, 3, 4, 5, 7, 8, 9)
    ]
    assert links[10:] == ["mentions 20 other documents"]


def test_documents_with_one_name_are_told_apart() -> None:
    same = StoredDocument(source="A2", title="Paper A")
    assert _links("C", A, same, C) == ["annex of Paper A (A)"]


# ── Documents that a question covers in addition ────────────────────────────

BY_DEFAULT = ("annex_of", "amends")


def _related(
    source: str,
    *documents: StoredDocument,
    kinds: Iterable[str] = BY_DEFAULT,
    **options: Any,
) -> set[str]:
    return DocumentsOnDay(documents, DAY).related_to(source, kinds, **options)


def test_a_contract_brings_its_annexes_and_changes() -> None:
    change, own = _doc("N", "amends B"), _doc("D", "annex_of B")
    documents = [A, B, C, own, change, _doc("X"), _doc("R", "references B")]
    assert _related("B", *documents) == {"C", "D", "N"}


@pytest.mark.parametrize("dated", [True, False])
def test_an_old_contract_brings_what_belonged_to_it(dated: bool) -> None:
    dates = {"valid_from": "2026-05-01"} if dated else {}
    drops = _doc("B", "replaces A", "drops D", **dates)
    new = _doc("C2", "replaces C", **dates)
    change = _doc("N", "amends A")
    documents = [A, drops, C, new, _doc("D", "annex_of A"), change]
    assert _related("A", *documents) == {"C", "D", "N"}


def test_an_annex_brings_its_valid_contracts() -> None:
    assert _related("C", A, B, C) == {"B"}
    assert _related("C", A, C) == {"A"}
    assert _related("C", _doc("A", valid_to="2026-01-31"), C) == set()


def test_other_relations_can_be_chosen() -> None:
    mentions = _doc("R", "references A", "references X", "translation_of T")
    documents = [A, B, C, mentions, _doc("X"), _doc("T")]
    assert _related("R", *documents) == set()
    assert _related("R", *documents, kinds=["references"]) == {"X"}
    assert _related("X", *documents, kinds=["references"]) == {"R"}
    assert _related("R", *documents, kinds=["translation_of"]) == {"T"}
    assert _related("R", *documents, kinds=["references"], include_outdated=True) == {
        "A",
        "X",
    }
    assert _related("B", *documents, kinds=["replaces"], include_outdated=True) == {"A"}


def test_a_document_that_is_not_in_the_graph_is_not_covered() -> None:
    assert _related("C", C) == set()


# ── Relations that lead back ────────────────────────────────────────────────


def _check(source: str, relation: str, *documents: StoredDocument) -> None:
    stored = {document.source: document.relations for document in documents}
    check_relations(source, _doc(source, relation).relations, stored)


def test_no_document_is_its_own_annex() -> None:
    with pytest.raises(ValueError, match="A would be an annex of itself"):
        _check("A", "annex_of A")
    with pytest.raises(ValueError, match="A would be an annex of itself"):
        _check("A", "annex_of P", C, _doc("P", "annex_of C"))
    _check("P", "annex_of C", A, C)


def test_only_relations_of_one_kind_can_lead_back() -> None:
    _check("A", "annex_of B", A, B)
    _check("A", "references R", A, _doc("R", "references A"))


@pytest.mark.parametrize("kind", ["references", "drops", "translation_of"])
def test_no_document_has_a_relation_with_itself(kind: str) -> None:
    with pytest.raises(ValueError, match=f"A cannot have the relation {kind} with"):
        _check("A", f"{kind} A")


@pytest.mark.parametrize("kind", ["", "Replaces", "annex of", "x" * 60])
def test_a_kind_is_one_plain_word(kind: str) -> None:
    with pytest.raises(ValueError, match="kind"):
        DocumentRelation(kind=kind, target="A")
