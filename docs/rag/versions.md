# Versions and relations of documents

A manual or a contract gets a new version, and people still need the old one. runic can
keep both. A question then uses only the versions that are valid today, and you can still
ask for the old ones.

Documents can also belong together, e.g. an annex to its contract. runic stores this too,
so a question about a contract can cover its annexes.

This page explains how to state such relations, which documents runic treats as valid, and
how to ask about an earlier day or about a document with everything that belongs to it.

---

## A new version needs its own source

`source` identifies a document in the graph. So the source decides whether the old text
stays:

| You ingest a changed document with | Result |
| --- | --- |
| the same `source` | runic deletes the old text and stores the new one. |
| a new `source` and `replaces=` | Both versions are in the graph. Questions use the new one. |
| a new `source` without `replaces=` | Both versions are in the graph, and questions use both. |

Without `source=`, the path of the file is the source. Two files with the same name in two
folders are therefore two documents:

```python
rag.ingest_document("2025/manual.pdf", metadata={"version": "1"})
rag.ingest_document(
    "2026/manual.pdf",
    metadata={"version": "2", "valid_from": "2026-05-01"},
    replaces="2025/manual.pdf",
)
```

An upload often has a temporary name. Pass a source for each version then:

```python
rag.ingest_document("/tmp/upload-7f3a.pdf", source="manual-v2.pdf", replaces="manual-v1.pdf")
```

---

## State what a document replaces

`ingest_text()`, `ingest_document()`, `ingest_parsed()` and `ingest_rows()` accept
`replaces=` with the source of the old version. The command line has the same option:

```bash
python -m runic.rag ingest manual-v2.pdf --replaces manual-v1.pdf
```

- **The order does not matter.** You can ingest the new version first. The report then lists
  the old one in `missing_documents`, and runic creates the relation when it arrives.
- **The relation stays.** If you ingest the new version again without `replaces=`, runic
  keeps what you stated before. If you pass another source, it takes the place of the old
  one.
- **A new version can replace several documents.** Pass one
  `DocumentRelation(kind="replaces", target="...")` for each in
  [`relations=`](#state-other-relations).
- **No document replaces itself.** runic raises a `ValueError`, also if this happens over
  several versions.

If you remove the new version with `rag.remove_document()`, the old one is valid again.

---

## State other relations

A new version is one of five relations that runic knows:

| Kind | Meaning |
| --- | --- |
| `replaces` | The document is the new version of the other one. |
| `annex_of` | The document belongs to the other one, e.g. to a contract. |
| `amends` | The document changes a part of the other one, and both stay valid. |
| `drops` | The document no longer uses an annex, which can be its own or one of the document that it replaces. |
| `references` | The document only mentions the other one. |

You can also use a kind of your own, e.g. `translation_of`. runic stores and shows it, but it
does not change which documents are valid. A kind has small letters, digits and underscores.

Every `ingest_*` method accepts `relations=`:

```python
from runic.rag import DocumentRelation

rag.ingest_document(
    "annex-c.pdf",
    relations=[DocumentRelation(kind="annex_of", target="contract-a.pdf")],
)
```

You can also state a relation later, without a new ingestion:

```python
rag.relate_documents("annex-c.pdf", "annex_of", "contract-a.pdf")
rag.unrelate_documents("annex-c.pdf", "annex_of", "contract-a.pdf")   # takes it back
```

The command line has both ways:

```bash
python -m runic.rag ingest annex-c.pdf --annex-of contract-a.pdf
python -m runic.rag relate contract-b.pdf drops annex-c.pdf
python -m runic.rag relate contract-b.pdf drops annex-c.pdf --remove
```

The rules for `replaces` hold for the other kinds too:

- The order does not matter. `relate_documents()` returns `False` if the other document is not
  in the graph yet.
- A relation stays if you ingest the document again. If you pass `relations=`, they take the
  place of the stored ones of the same kinds. `relate_documents()` only adds one.
- No document can be its own annex, also not over several steps.

What you pass counts as confirmed, so runic stores it with `method: "stated"`. It raises a
`ValueError` for a relation with `review="open"`, which is only a
[suggestion](#suggestions-from-an-ontology-file).

### Annexes that runic finds by their title

If the title of a document says to what it belongs, e.g. "Annex C to Contract A" or "Anhang C
zu Vertrag A", runic creates `annex_of` itself. It needs exactly one other document with the
title "Contract A". If there is none or if there are several, `report.left_out` names the
case. The contract can also arrive after its annex, because runic looks again after each
ingestion. If you remove the contract and ingest it with another source, the annex belongs to
the new source.

runic never creates `replaces` from a title, because a wrong guess would hide a valid
document.

### References that runic finds in the text

If a text names another document, e.g. "according to Contract B", runic creates
`references` itself. It needs no model for this, and it reads English and German. It finds:

- the titles of all documents in the graph. A title of one word such as "Handbook" needs a word
  such as "see" or "according to" before it.
- names after such a word, e.g. "see Contract B", also if this document is not in the graph yet
- numbers of standards, e.g. "ISO 9001"

The name must fit exactly one document:

| What fits | Result |
| --- | --- |
| one document | A relation with `method: "text"`, the quote and the chunk. |
| several versions of one document | The relation leads to the version that is valid on the day of the last ingestion. |
| several other documents | No relation. `report.left_out` names the case. |
| no document | `report.missing_documents` and `missing` in `rag.list_documents()` hold the name. runic creates the relation when the document arrives. |

A short name such as "Annex C" first means an annex of the same contract. A standard that is
not in the graph is only listed in `report.left_out`.

A reference never changes which documents are valid, so nobody has to confirm it. If one is
wrong, take it back with `rag.unrelate_documents()`, and it does not come back. If you ingest a
changed text, its new references take the place of the old ones.

A text can also refer to a part of its own document, e.g. "see section 4.2". See
[Show the text around a hit](./retrieval.md#show-the-text-around-a-hit).

---

## Annexes of a new contract

A new contract takes over the annexes of the one that it replaces. So you do not have to state
them again.

![Contract B replaces contract A, takes over its annex C and has the new annex D](../public/diagrams/contract-annexes.svg)

In this example, contract B replaces contract A, and C is an annex of A. What B uses depends
on what you state:

| What you state | Annexes of B |
| --- | --- |
| nothing about C | C |
| C2 replaces C | C2 |
| B drops C | none |
| C2 replaces C, and C2 is valid from next year | C today, C2 next year |
| D is an annex of B | C and D |

```python
rag.ingest_document("contract-a.pdf")
rag.ingest_document(
    "annex-c.pdf", relations=[DocumentRelation(kind="annex_of", target="contract-a.pdf")]
)
rag.ingest_document(
    "contract-b.pdf", metadata={"valid_from": "2026-05-01"}, replaces="contract-a.pdf"
)
```

runic computes this for each day and does not store it. So it is right again after each
change. These rules apply:

- **A relation counts from the first day of its document.** Until 30 April, contract A and its
  annex are valid.
- **An annex is outdated together with its contracts.** If no contract that uses it is valid on
  a day, the annex is not valid either. If its contract is not in the graph, the annex is
  valid.
- **A dropped annex stays valid if another valid contract uses it.**
- **An amendment can end an annex too.** If a document amends contract B and drops C, B no
  longer uses C, and later versions of B do not take it over. This counts from the first day of
  the amendment until it expires or is replaced.
- **The old contract keeps its annexes.** A question about contract A uses C and not C2,
  because C was its annex on its last valid day.
- **Only annexes are taken over.** A document that amends A is outdated together with A,
  because the next version usually contains the change.

::: warning
`replaces` holds for every contract that uses an annex. If only contract B gets the new annex
C2 and another contract keeps C, do not state that C2 replaces C. State that B drops C, and
that C2 is an annex of B.
:::

---

## Values without an ontology file

Every document can have these values in `metadata`, also without an
[ontology file](./ontology-file.md#metadata):

| Name | Meaning |
| --- | --- |
| `product` | What the document is about, e.g. the name of a device. |
| `version` | The version as text, e.g. `2.1`. |
| `language` | The language of the document. |
| `valid_from` | The first day on which the document is valid. |
| `valid_to` | The last day on which it is valid. |

runic also stores them on the chunks. So you can use them in `only=`, e.g.
`only={"product": "GB-7"}`. A date is a `datetime.date` or a text like `"2026-05-01"`.

A value that does not fit is not stored, e.g. a wrong date or a `valid_to` before
`valid_from`. `report.left_out` lists it with the reason. A `valid_from` of `0001-01-01`,
which many systems write for "no date", counts like a missing one.

---

## Which documents are valid

runic uses only what you state. It never compares version numbers, because a wrong guess
would hide a valid document. On a given day, a document is valid if all of this is true:

- Its `valid_from` is not after this day.
- Its `valid_to` is not before this day.
- No other document replaces it. A new version counts from its own `valid_from`.
- If it belongs to a contract or amends one, at least one of these contracts is
  [valid too](#annexes-of-a-new-contract).

A document without dates is always valid until another one replaces it. If version 2 is valid
from 1 May, version 1 stays valid until 30 April.

---

## Ask about old versions

```python
from datetime import date

rag.query("What is the highest pressure?")                                # today
rag.query("What is the highest pressure?", as_of=date(2026, 4, 30))       # an earlier day
rag.query("What is the highest pressure?", only={"source": "manual-v1.pdf"})
rag.query("What is the highest pressure?", include_outdated=True)         # all versions
```

`query()` and `retrieve()` use the documents that are valid on the day `as_of`, which is
today by default. A source that you name in `only=` is always used. With
`include_outdated=True`, runic uses every document.

This is the same in every mode. If a document is left out, a question gets none of this:

- its chunks
- relations and things that only this document has
- its values. If two versions state a different pressure for the same pump, the question gets
  the value of the version that it may use.

Facts from [corrections by hand](./ontology-file.md#corrections-by-hand) belong to no
document, so runic never leaves them out.

::: warning
With `include_outdated=True`, a thing still has only one value for each attribute, which is
the one that was stored last. The chunks and the relations of all versions are there. To
compare the values of two versions, ask once for each version.
:::

---

## Ask about a document and what belongs to it

With `only=` and a source, a question covers only this document. `include_related=True` adds
what belongs to it:

```python
rag.query(
    "What is the price for one hour?",
    only={"source": "contract-b.pdf"},
    include_related=True,
)
```

- For a contract, these are its annexes, also those that it took over, and the documents that
  amend it.
- For an annex, these are the contracts that use it.

To follow other relations, pass their kinds, e.g. `include_related=["references"]`. runic then
follows only these relations. It finds the documents that the named one refers to, and also
those that refer to it.

Related documents must be valid on the day of the question, unless you pass
`include_outdated=True`. For an outdated contract, runic uses the annexes of its last valid
day. Other fields in `only=`, e.g. the language, apply to every document. Without a source in
`only=`, `include_related` raises a `ValueError`.

---

## Suggestions from an ontology file

A text can say itself what a document is for another one, e.g. "Annex C no longer applies" in
contract B. If you use an [ontology file](./ontology-file.md#relations-between-documents), it
can name the relations that mean this. runic then suggests a relation between the documents
and keeps the quote.

A suggestion has no effect, because a wrong one would hide a valid document. A person has to
confirm or reject it:

```python
for document in rag.list_documents():
    for found in document.suggestions:
        print(f"{document.name} {found.kind} {found.target}: {found.quotes}")

rag.relate_documents("contract-b.pdf", "drops", "annex-c.pdf")     # confirm
rag.unrelate_documents("contract-b.pdf", "drops", "annex-c.pdf")   # or reject
```

- runic does not suggest a rejected relation again.
- If the text changes and no longer says it, the suggestion is gone after the next ingestion.
- `references` needs no confirmation, because it hides no document.
- The names in the text must fit exactly one document. runic first looks among the annexes of
  the contract, also if the document only amends it, and then among all titles. A short name
  such as "Annex 1" is enough for an annex of the contract. Otherwise `report.left_out` names
  the case.

---

## How runic shows the version

Two versions often have the same title. So runic shows the title together with the version,
e.g. `PS-7, version 2`:

- `context.documents` lists the documents behind the found chunks and relations. Each one has
  `name`, `valid` and `replaced_by`. If a new version has replaced one of them, it is in the
  list too.
- `Citation.document` is the name of the cited document.
- `ListItem.documents` holds the names of the documents that name a thing. If two documents
  have the same name, their source is added in brackets.

The model sees for each chunk whether its document was replaced and by which one, so that it
does not mix two versions. It also sees what the documents are for each other, e.g. "Annex C:
annex of Contract B, taken over from Contract A". The same words are in `links` of each
document in `context.documents`. If a document mentions more than ten others, the list ends with
their number.

---

## List all documents

```python
for document in rag.list_documents():
    state = "valid" if document.valid else document.note
    print(f"{document.source}: {document.name}, {state}")
```

```text
manual-v1.pdf: Manual, version 1, replaced by manual-v2.pdf
manual-v2.pdf: Manual, version 2, valid
```

Each entry has the `metadata` and these lists:

| Field | Content |
| --- | --- |
| `relations` | What you stated or confirmed, what a title says, and the references in the text. |
| `suggestions` | What a person still has to confirm, with the quotes. |
| `rejected` | What a person has taken back. |
| `annexes` | The annexes on this day. `taken_over_from` names the older version for which an annex was stated. |
| `missing` | The documents that this one names and that are not in the graph. |

`list_documents(as_of=...)` shows the state on another day.

In the graph, each relation is an edge `RELATED_DOCUMENT` with its `kind`. It leads from the
document that states it to the other one, e.g. from the new version to the old one. A
suggestion has `review: "open"`. If you read these edges yourself, leave the open ones out.
Annexes that a contract took over have no edge.

---

## Next steps

::: info See also

- [Ingesting documents](./ingestion.md) explains the pipeline and the report.
- [Retrieval & answers](./retrieval.md) explains the modes and the answer.
- [Metadata](./ontology-file.md#metadata) explains how to declare further fields.
:::
