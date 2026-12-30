# Versions of documents

A manual or a contract gets a new version, and people still need the old one. runic can
keep both. A question then uses only the versions that are valid today, and you can still
ask for the old ones.

This page explains how to state that a document replaces another one, which documents runic
treats as valid, and how to ask about an earlier day.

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
- **A new version can replace several documents.** Pass them in `ParsedDocument.relations`,
  with one `DocumentRelation(kind="replaces", target="...")` for each.
- **No document replaces itself.** runic raises a `ValueError`, also if this happens over
  several versions.

If you remove the new version with `rag.remove_document()`, the old one is valid again.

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
`valid_from`. `report.left_out` lists it with the reason.

---

## Which documents are valid

runic uses only what you state. It never compares version numbers, because a wrong guess
would hide a valid document. On a given day, a document is valid if all of this is true:

- Its `valid_from` is not after this day.
- Its `valid_to` is not before this day.
- No other document replaces it. A new version counts from its own `valid_from`.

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
does not mix two versions.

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

Each entry has the `metadata` and the `relations` of the document. `list_documents(as_of=...)`
shows the state on another day.

In the graph, the edge `RELATED_DOCUMENT` with `kind: "replaces"` leads from the new version
to the old one.

---

## Next steps

::: info See also

- [Ingesting documents](./ingestion.md) explains the pipeline and the report.
- [Retrieval & answers](./retrieval.md) explains the modes and the answer.
- [Metadata](./ontology-file.md#metadata) explains how to declare further fields.
:::
