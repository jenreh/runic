"""Which relations runic finds itself: in titles, and in what a model has read."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import pytest

from runic.rag.core.domain import DocumentRelation, DocumentStatement, StoredDocument
from runic.rag.versions.relations import FoundRelations, find_relations

CONTRACT = "Contract A"


def _is(kind: str, target: str, **more: Any) -> DocumentRelation:
    return DocumentRelation(kind=kind, target=target, **more)


def _doc(source: str, title: str, *relations: DocumentRelation) -> StoredDocument:
    by_review = {
        review: [r for r in relations if r.review == review]
        for review in ("confirmed", "open", "rejected")
    }
    return StoredDocument(
        source=source,
        title=title,
        relations=by_review["confirmed"],
        suggestions=by_review["open"],
        rejected=by_review["rejected"],
    )


def _reasons(found: FoundRelations, source: str) -> list[tuple[str, str]]:
    return [(item.reason, item.item) for item in found.left_out.get(source, [])]


BY_TITLE = _is("annex_of", "a", method="title")
NO_DOCUMENT = "no document in the graph has this title"
SEVERAL = "several documents in the graph have this title"


# ── Titles ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("annex", "contract"),
    [
        ("Annex C to Contract A", "Contract A"),
        ("ANNEX C to the contract  A", "Contract A"),
        ("Appendix 3 to Contract A", "Contract A"),
        ("Schedule of prices to Contract A", "Contract A"),
        ("Exhibit C - Prices to Contract A", "Contract A"),
        ("Attachment C of Contract A", "Contract A"),
        ("Anhang C zu Vertrag A", "Vertrag A"),
        ("Anlage C zum Vertrag A", "Vertrag A"),
        ("Anlage 3: Preise zur Vereinbarung A", "Vereinbarung A"),
        ("Anlage C zu dem Vertrag A", "Vertrag A"),
    ],
)
def test_a_title_says_what_an_annex_belongs_to(annex: str, contract: str) -> None:
    documents = [_doc("a", contract), _doc("c", annex), _doc("x", "Contract X")]
    found = find_relations(documents)
    assert found.relations == {"a": [], "c": [BY_TITLE], "x": []}
    assert found.left_out == {}
    assert found.links() == {"a": [], "c": [BY_TITLE], "x": []}


@pytest.mark.parametrize(
    "title",
    [
        "Contract C",
        "Annex C",
        "Amendment to Contract A",
        "New version of Contract A",
        "Contract A to Contract A",
        "The annexed plans to Contract A",
    ],
)
def test_other_titles_say_nothing(title: str) -> None:
    found = find_relations([_doc("a", CONTRACT), _doc("c", title)])
    assert found.relations["c"] == []
    assert found.left_out == {}


def test_an_annex_waits_for_its_contract() -> None:
    annex = _doc("c", "Annex C to Contract A")
    found = find_relations([annex])
    assert found.relations == {"c": []}
    assert _reasons(found, "c") == [(NO_DOCUMENT, "Annex C to Contract A")]
    assert found.missing_for("c") == []


def test_two_contracts_with_one_title_are_not_guessed() -> None:
    annex = _doc("c", "Annex C to Contract A")
    versions = [_doc("a", CONTRACT), _doc("b", CONTRACT, _is("replaces", "a"))]
    found = find_relations([*versions, annex])
    assert found.relations["c"] == []
    assert _reasons(found, "c") == [(SEVERAL, "Annex C to Contract A")]


def test_a_found_relation_stays_after_a_second_contract_has_come() -> None:
    annex = _doc("c", "Annex C to Contract A", BY_TITLE)
    found = find_relations([_doc("a", CONTRACT), _doc("b", CONTRACT), annex])
    assert found.relations["c"] == [BY_TITLE]
    assert found.left_out == {}


def test_a_found_relation_waits_for_a_contract_that_was_removed() -> None:
    found = find_relations([_doc("c", "Annex C to Contract A", BY_TITLE)])
    assert found.relations["c"] == [BY_TITLE]
    assert found.links() == {"c": []}
    assert found.missing_for("c") == ["a"]


def test_a_found_relation_follows_a_contract_with_a_new_source() -> None:
    """The file of the contract has a new name, so the old source is gone."""
    annex = _doc("c", "Annex C to Contract A", BY_TITLE)
    found = find_relations([_doc("n", CONTRACT), annex])
    assert found.relations["c"] == [_is("annex_of", "n", method="title")]
    assert found.missing_for("c") == []
    # Two documents fit, so the old one is still the best guess.
    found = find_relations([_doc("n", CONTRACT), _doc("m", CONTRACT), annex])
    assert found.relations["c"] == [BY_TITLE]
    assert _reasons(found, "c") == [(SEVERAL, "Annex C to Contract A")]


def test_a_title_without_a_word_fits_nothing() -> None:
    documents = [_doc("a", ""), _doc("b", "***"), _doc("c", "Annex C to ...")]
    found = find_relations(documents, [_says("a", "§", "drops", "Annex C to ...")])
    assert found.relations == {"a": [], "b": [], "c": []}
    assert [reason for reason, _ in _reasons(found, "a")] == [NO_DOCUMENT]
    assert [reason for reason, _ in _reasons(found, "c")] == [NO_DOCUMENT]


def test_a_found_relation_ends_with_its_title() -> None:
    new_title = _doc("c", "Prices", BY_TITLE)
    assert find_relations([_doc("a", CONTRACT), new_title]).relations["c"] == []
    annex = _doc("c", "Annex C to Contract A", BY_TITLE)
    documents = [_doc("a", "Contract Z"), _doc("n", CONTRACT), annex]
    found = find_relations(documents)
    assert found.relations["c"] == [_is("annex_of", "n", method="title")]


def test_a_stated_contract_counts_more_than_the_title() -> None:
    stated = _is("annex_of", "x")
    documents = [
        _doc("a", CONTRACT),
        _doc("x", "Contract X"),
        _doc("c", "Annex C to Contract A", stated),
    ]
    found = find_relations(documents)
    assert found.relations["c"] == [stated]
    assert found.left_out == {}


def test_a_rejected_contract_is_not_found_again() -> None:
    rejected = _is("annex_of", "a", review="rejected")
    annex = _doc("c", "Annex C to Contract A", rejected)
    found = find_relations([_doc("a", CONTRACT), annex])
    assert found.relations["c"] == [rejected]
    assert found.links()["c"] == []
    assert found.left_out == {}


def test_an_annex_of_an_annex_is_found() -> None:
    documents = [
        _doc("a", CONTRACT),
        _doc("c", "Annex C to Contract A"),
        _doc("p", "Annex P to Annex C to Contract A"),
    ]
    found = find_relations(documents)
    assert found.relations["p"] == [_is("annex_of", "c", method="title")]


def test_an_annex_of_a_missing_annex_does_not_go_to_the_contract() -> None:
    annex = _doc("p", "Annex P to Annex C to Contract A")
    found = find_relations([_doc("a", CONTRACT), annex])
    assert found.relations["p"] == []
    assert [reason for reason, _ in _reasons(found, "p")] == [NO_DOCUMENT]


def test_a_title_never_leads_back() -> None:
    # The annex belongs to x already, and x would belong to the annex.
    annex = _doc("c", "Annex C", _is("annex_of", "x"))
    found = find_relations([annex, _doc("x", "Annex X to Annex C")])
    assert found.relations["x"] == []
    assert [reason for reason, _ in _reasons(found, "x")] == [
        "x would be an annex of itself."
    ]


def _titles(names: Iterable[str]) -> list[StoredDocument]:
    return [_doc(f"d{n}", name) for n, name in enumerate(names)]


def test_many_annexes_are_no_problem() -> None:
    contracts = [f"Contract {n}" for n in range(2000)]
    annexes = [f"Annex C to {name}" for name in contracts]
    found = find_relations(_titles([*contracts, *annexes]))
    assert found.left_out == {}
    assert found.relations["d2005"] == [_is("annex_of", "d5", method="title")]


# ── What a model has read ───────────────────────────────────────────────────
#
# B is the new version of A, and C is an annex of A.


def _says(
    said_by: str, source: str, kind: str, target: str, chunk: str = "1"
) -> DocumentStatement:
    """Return a statement of the document *said_by*; each name can have a second one."""
    return DocumentStatement(
        kind=kind,
        source_names=source.split("|"),
        target_names=target.split("|"),
        said_by=said_by,
        quotes=[f"{source} {kind} {target}"],
        chunks=[f"{said_by}-{chunk}"],
    )


def _open(kind: str, target: str, quote: str, chunk: str, **more: Any) -> Any:
    fields = {"method": "model", "review": "open", **more}
    return _is(kind, target, quotes=[quote], sources=[chunk], **fields)


A = _doc("a", CONTRACT)
B = _doc("b", "Contract B", _is("replaces", "a"))
C = _doc("c", "Annex C to Contract A", BY_TITLE)


def test_a_statement_is_only_a_suggestion() -> None:
    said = _says("b", "Contract B", "drops", "Annex C to Contract A")
    found = find_relations([A, B, C], [said])
    drops = _open("drops", "c", said.quotes[0], "b-1")
    assert found.relations["b"] == [_is("replaces", "a"), drops]
    assert found.links()["b"] == [_is("replaces", "a"), drops]
    assert found.missing_for("b") == []


def test_a_short_name_means_an_annex_of_this_contract() -> None:
    others = [
        _doc("x", "Contract X"),
        _doc("cx", "Annex C to Contract X", _is("annex_of", "x", method="title")),
    ]
    for said_by, title, annex in (("b", "Contract B", "c"), ("x", "Contract X", "cx")):
        said = _says(said_by, title, "drops", "annex c")
        found = find_relations([A, B, C, *others], [said])
        assert [r.target for r in found.relations[said_by] if r.kind == "drops"] == [
            annex
        ]


@pytest.mark.parametrize(
    "title", ["Annex 3: Prices to Contract A", "Annex 3 (Prices)", "Annex 3"]
)
def test_a_short_name_can_leave_out_the_topic(title: str) -> None:
    annex = _doc("p", title, _is("annex_of", "a"))
    said = _says("b", "Contract B", "drops", "Annex 3")
    found = find_relations([A, B, annex], [said])
    assert [r.target for r in found.relations["b"]] == ["a", "p"]


@pytest.mark.parametrize("number", ["1.1", "1-1", "1/1", "1.a"])
def test_a_short_name_has_the_whole_number(number: str) -> None:
    annexes = [
        _doc(source, f"Annex {n}: Prices to Contract A", _is("annex_of", "a"))
        for source, n in (("p", "1"), ("q", number))
    ]
    for name, source in (("Annex 1", "p"), (f"Annex {number}", "q")):
        said = _says("b", "Contract B", "drops", name)
        found = find_relations([A, B, *annexes], [said])
        assert found.left_out == {}
        assert [r.target for r in found.relations["b"]] == ["a", source]


def test_an_amendment_means_an_annex_of_its_contract() -> None:
    letter = _doc("n", "Letter", _is("amends", "b"))
    said = _says("n", "Letter", "drops", "Annex C")
    found = find_relations([A, B, C, letter], [said])
    assert found.left_out == {}
    assert [(r.kind, r.target) for r in found.relations["n"]] == [
        ("amends", "b"),
        ("drops", "c"),
    ]


def test_a_short_name_is_no_title_of_another_document() -> None:
    letter = _doc("l", "Letter")
    said = _says("l", "Letter", "references", "Annex C")
    found = find_relations([A, C, letter], [said])
    assert found.relations["l"] == []
    assert _reasons(found, "l") == [(NO_DOCUMENT, "Letter references Annex C")]
    assert found.left_out["l"][0].chunk_id == "l-1"


def test_a_statement_can_be_about_two_other_documents() -> None:
    new = _doc("c2", "Annex C of 2026")
    said = _says("b", "Annex C of 2026", "replaces", "Annex C")
    found = find_relations([A, B, C, new], [said])
    assert found.relations["c2"] == [_open("replaces", "c", said.quotes[0], "b-1")]
    # Without the new annex there is nothing to suggest yet.
    found = find_relations([A, B, C], [said])
    assert _reasons(found, "b") == [(NO_DOCUMENT, said.quotes[0])]


def test_an_annex_can_speak_about_its_old_version() -> None:
    new = _doc("c2", "Annex C to Contract A", BY_TITLE)
    said = _says("c2", "Annex C to Contract A", "replaces", "Annex C")
    found = find_relations([A, C, new], [said])
    assert [r.target for r in found.relations["c2"]] == ["a", "c"]


def test_a_name_that_fits_several_documents_is_not_guessed() -> None:
    twin = _doc("c2", "Annex C to Contract A", BY_TITLE)
    said = _says("b", "Contract B", "drops", "Annex C")
    found = find_relations([A, B, C, twin], [said])
    assert [r.kind for r in found.relations["b"]] == ["replaces"]
    assert _reasons(found, "b") == [(SEVERAL, said.quotes[0])]


def test_the_second_name_of_a_thing_counts_too() -> None:
    said = _says("b", "The agreement|Contract B", "drops", "Prices|Annex C")
    found = find_relations([A, B, C], [said])
    assert [r.kind for r in found.relations["b"]] == ["replaces", "drops"]


def test_a_document_is_nothing_for_itself() -> None:
    said = _says("b", "Contract B", "references", "Contract B|Agreement")
    found = find_relations([A, B, C], [said])
    assert [r.kind for r in found.relations["b"]] == ["replaces"]
    assert _reasons(found, "b") == [
        (
            "b cannot have the relation references with itself.",
            "Contract B references Contract B",
        )
    ]


def test_a_mention_needs_no_confirmation() -> None:
    said = _says("b", "Contract B", "references", "Contract A")
    found = find_relations([A, B], [said])
    mention = _open("references", "a", said.quotes[0], "b-1", review="confirmed")
    assert found.relations["b"] == [_is("replaces", "a"), mention]
    # It goes with the text.
    documents = [A, _doc("b", "Contract B", *found.relations["b"])]
    assert find_relations(documents).relations["b"] == [_is("replaces", "a")]


def test_an_old_suggestion_goes_with_its_text() -> None:
    drops = _open("drops", "c", "Annex C ends.", "b-1")
    found = find_relations([A, _doc("b", "Contract B", drops), C])
    assert found.relations["b"] == []


def test_a_confirmed_relation_shows_what_the_text_says_now() -> None:
    confirmed = _is("drops", "c", quotes=["An old text."], sources=["b-0"])
    documents = [A, _doc("b", "Contract B", confirmed), C]
    said = _says("b", "Contract B", "drops", "Annex C to Contract A")
    found = find_relations(documents, [said])
    assert found.relations["b"] == [
        _is("drops", "c", quotes=said.quotes, sources=said.chunks)
    ]
    assert find_relations(documents).relations["b"] == [_is("drops", "c")]


def test_a_stated_relation_keeps_the_quotes_of_the_application() -> None:
    mine = _is("amends", "a", quotes=["Section 2 is new."])
    assert find_relations([A, _doc("n", "Letter", mine)]).relations["n"] == [mine]


def test_a_rejected_suggestion_does_not_come_back() -> None:
    rejected = _is("drops", "c", review="rejected")
    documents = [A, _doc("b", "Contract B", rejected), C]
    said = _says("b", "Contract B", "drops", "Annex C to Contract A")
    found = find_relations(documents, [said])
    assert found.relations["b"] == [rejected]
    assert found.left_out == {}


def test_a_suggestion_never_leads_back() -> None:
    said = _says("b", "Contract A", "replaces", "Contract B")
    found = find_relations([A, B], [said])
    assert found.relations["a"] == []
    assert [reason for reason, _ in _reasons(found, "b")] == [
        "a would replace itself. A new version needs a source of its own."
    ]


def test_two_places_make_one_suggestion() -> None:
    names = ("Contract B", "drops", "Annex C to Contract A")
    said = [_says("b", *names), _says("a", *names, chunk="7")]
    found = find_relations([A, B, C], said)
    [_, drops] = found.relations["b"]
    assert drops.sources == ["a-7", "b-1"]
    assert drops.quotes == [said[1].quotes[0], said[0].quotes[0]]
