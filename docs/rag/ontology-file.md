# Ontology files and typed graphs

An ontology file is a YAML file that names the types, attributes and relations of
your domain. With such a file, `runic.rag` changes in these ways:

- Every relation has its own edge type, e.g. `LOCATED_IN` instead of `RELATES_TO`.
- The model may only use the types and relations of the file.
- Every fact is checked before it is written, and what was left out is reported.
- Tables can be read without a model.
- Questions that need a complete list or a count are answered from the graph.
- A person can correct single facts, and the corrections stay after a new ingestion.

Without a file, `runic.rag` works as described in
[Designing & optimizing ontologies](./ontologies.md).

The examples on this page use the files in
[`examples/rag/pump_station`](https://github.com/jenreh/runic/tree/main/examples/rag/pump_station).
You can run them with
[`examples/rag/07_ontology_file.py`](https://github.com/jenreh/runic/blob/main/examples/rag/07_ontology_file.py).

---

## The file

```yaml
format: runic-ontology/1
id: pump-station
version: 0.1.0
main: Equipment
languages: [en, de]

types:
  - id: t01
    name: Equipment
    label: {en: Machine, de: Maschine}
    definition: A machine with its own tag number.
    not: A part inside a machine is a Component.
    examples: [gearbox GB-7]
    key: tag
    attributes:
      - {name: tag, type: text}
      - {name: max_pressure, type: number, unit: bar}
    status: agreed
  - id: t02
    name: Component
    label: {en: Part, de: Bauteil}
    definition: A single part that is built into a machine.
    within: Equipment
    status: agreed

relations:
  - id: r01
    name: PART_OF
    label: {en: is part of, de: ist Teil von}
    pairs: [[Component, Equipment], [Equipment, Equipment]]
    definition: The source is built into the target.
    attributes: [{name: quantity, type: number}]
    status: agreed

metadata:
  - {name: customer, type: text, applies_to: [document, chunk]}
  - {name: cost_center, type: text, applies_to: [thing]}

content: {chunk_size: 1200, before: 1, after: 1, language: en}
```

| Field | Meaning |
| --- | --- |
| `main` | The type of the thing that one document describes, e.g. the device of a manual. |
| `questions` | Questions that the graph must answer, with their paths. Every step of a path must exist as a relation. |
| `types` | The types of things. The model reads `definition`, `not` and `examples`. |
| `types[].parent`, `abstract` | A type can be a special case of another type. It then also has the attributes, the relations and the `within` of that type. A thing never has an abstract type itself. |
| `types[].within` | The name is only unique inside this other type, e.g. the output Q1 of one device. |
| `types[].pattern` | A regular expression for names that code can find without a model, e.g. the numbers of standards. |
| `relations[].pairs` | The pairs of types that the relation may connect. |
| `relations[].document_relation` | The relation also says what one document is for another. See [Relations between documents](#relations-between-documents). |
| `attributes` | Values of a thing or a relation. The type is `text`, `number`, `date` or `yes_no`. A number can have a `unit`. See [Numbers and units](#numbers-and-units). |
| `metadata` | Fields of your project that no document states. See [Metadata](#metadata). |
| `content` | How chunks are cut, how much text is shown around a hit, and the language of the word index. |
| `status` | A type or relation with the status `rejected` stays in the file but is not used. |

`load_ontology()` checks the file when it reads it. A wrong file raises an
`OntologyError` that names every problem.

```python
from runic.rag import GraphRAG, Ontology

rag = GraphRAG.with_defaults(ontology=Ontology.from_file("ontology.yaml"))
rag.bootstrap_schema()
```

You can also set `RUNIC_RAG_ONTOLOGY_FILE`. The command line then uses the file too.

### Numbers and units

runic stores a number in the `unit` of its attribute. If the text has another unit for
the same quantity, runic converts the value. For an attribute in bar, "100 kPa" is
stored as `1`. A number without a unit in the text counts in the unit of the attribute.

A value is left out and reported if its unit does not fit, e.g. "5 kW" for an attribute
in bar, or if runic does not know the unit. The same is true for text that is not a
clear number, e.g. the version "1.2.3".

### Relations between documents

Some relations between things also say what one document is for another, e.g. a contract that
ends an annex. Name the [kind](./versions.md#state-other-relations) in `document_relation`:

```yaml
relations:
  - id: r03
    name: ENDS
    label: {en: ends, de: hebt auf}
    pairs: [[Contract, Annex]]
    definition: The source no longer uses the target.
    document_relation: drops
    status: agreed
```

The kind is `replaces`, `annex_of`, `amends`, `drops` or `references`. The model reads the
relation as before, so there is no further call. If the names of both things fit the titles of
two documents, runic [suggests](./versions.md#suggestions-from-an-ontology-file) the relation
between these documents, and a person confirms it.

The direction must fit the kind. The source of `annex_of` is the annex, so a relation
`BELONGS_TO` from the annex to the contract fits, and `HAS_ANNEX` does not.

An older version of runic refuses a file with this field.

---

## Generate a package

The generator writes a Python package with typed classes, the migration for the
indexes, and the pipeline:

```bash
python -m runic.rag generate ontology.yaml pump_graph
```

| File | Content |
| --- | --- |
| `models.py` | A class for each type and each relation, with typed fields for attributes and metadata. |
| `extraction.py` | The text about the ontology that the model reads, and the format of its answer. |
| `pipeline.py` | `create()`, which returns a `GraphRAG`. |
| `versions/` | Migrations for the indexes. A changed ontology adds a further migration. |
| `ontology.yaml` | A copy of the ontology file. |
| `ontology.lock.json` | From what the package was built. |
| `custom.py` | Your own code. The generator writes it once and never changes it. |

```python
from pump_graph import create
from pump_graph.models import Equipment
from runic.ogm import Session, select

rag = create()
rag.ingest_document("manual.pdf")

with Session(driver) as session:
    machines = session.scalars(select(Equipment).where(Equipment.max_pressure > 10))
```

Run the generator again after a change of the ontology file. `--check` writes
nothing and ends with the exit code 1 if the package is outdated, so you can use it
in a CI job. The exit code 2 means that the ontology file is wrong.

The package is optional. `Ontology.from_file()` builds the same classes at run time.

---

## What is stored

Every document gets a content layer. runic writes it for each ingestion, also
without an ontology file.

| Node | Content | Edges from this node |
| --- | --- | --- |
| `ContentDocument` | Source, title, language, a hash of the text and the metadata. | `HAS_SECTION`, `HAS_ELEMENT`, `HAS_PAGE`, `HAS_CHUNK`, `RELATED_DOCUMENT` |
| `ContentSection` | A heading with its level, its number, e.g. `4.2`, and its chapter. | `HAS_SECTION`, `HAS_ELEMENT`, `HAS_CHUNK`, `NEXT_SECTION` |
| `ContentElement` | What the author wrote. `kind` is `text` for a paragraph or a list, `table` or `figure`. It has the text, the caption with its number, the page and the place on the page. A figure can have a `description`, and `described_by` names the model that wrote it. | `HAS_CHUNK`, `NEXT_ELEMENT` |
| `ContentPage` | A page, if the document has pages. | `HAS_CHUNK` |
| `Chunk` | The text that a search finds, with its embedding, section and page. | `NEXT_CHUNK`, `CROSS_REFERENCES`, `MENTIONS` |

An element and a chunk are not the same. Short paragraphs share a chunk, and a long table
has several chunks. A figure without a caption and without a
[description](./docling.md#descriptions-of-pictures) is an element without a chunk, because
it has no text that a search could find. `report.left_out` lists it.

`NEXT_SECTION` connects the sections under the same heading. `NEXT_ELEMENT` and
`NEXT_CHUNK` go through the whole document in reading order. An element that stands before
the first heading belongs to the document itself. `RELATED_DOCUMENT` leads from a document to
another one, e.g. from a new version to the [version that it replaces](./versions.md) or from
an annex to its contract. `CROSS_REFERENCES` leads from a chunk to the section or the element
that its text refers to, e.g. with "see section 4.2", and it has the quote.

Every thing leads to its chunks through `MENTIONS`, and this edge has the quote.
Every relation lists the ids of its chunks in `sources`, with one quote for each.
So a search can start at a chunk and use the graph, or start at a thing and read
the text.

`rag.find_gaps()` checks this. It returns the number of things, relations, elements
and chunks without their connection, and the number of chunks that the model
[could not read](./ingestion.md#if-the-model-fails). The dictionary is empty if there are
none.

runic also sets these fields on things and relations:

| Field | Meaning |
| --- | --- |
| `method` | Who found it: `model`, `table`, `pattern` or `person`. |
| `model` | The model, if a model found it. |
| `ontology_version` | The version of the ontology file. |
| `value_sources` | Which document or correction states which value or description. |
| `review` | `open`, or `confirmed` after a correction by hand. |
| `created_at`, `updated_at` | When it was written first and last. |

If you ingest a document again, runic compares it with the stored version. If nothing
has changed, the graph stays the same. runic replaces the old version if one of these has
changed:

- the text or the metadata of the document
- the version of the ontology
- the model or its prompt

runic then removes the old chunks, and all facts and values that only this document
supports. If another document states another value for the same attribute, that value
comes back. The old version is only removed after the model has read every new chunk. If a
chunk fails, a complete old version stays in the graph. If the document has no text any
more, runic removes it.

### Metadata

Every document can have a `product`, a `version`, a `language` and the dates `valid_from`
and `valid_to`, see [Versions of documents](./versions.md#values-without-an-ontology-file).
You do not have to declare them. If you do, your declaration decides which of them runic
stores on the document and on its chunks. `valid_from` and `valid_to` need the type `date`.

Other metadata are fields of your project, e.g. the customer. Name them in the ontology
file and pass their values with the document:

```python
from runic.rag import Subject

report = rag.ingest_document(
    "manual.pdf",
    subject=Subject(name="GB-7", aliases=("the gearbox",)),
    metadata={"customer": "Pump Works"},
)
```

A field that applies to `document` and `chunk` is copied to the chunks, so a
search can filter by it. Older files say `passage` in place of `chunk`, and both mean
the same.

```python
rag.query("How often is the guard checked?", only={"customer": "Pump Works"})
```

`subject` says what the document is about. A chunk often only says "the device",
and the model then uses the name of the subject. Use `Subject(name=..., many=True)`
for a document about many things.

### Two readings and exact quotes

The model reads each chunk twice. The second time it is asked for what it missed, and
the things that have no relation yet are named. This doubles the calls of the model. Set
`RUNIC_RAG_EXTRACTOR__GLEANING_PASSES=0` to read each chunk once.

A fact is only written if its quote is in the chunk. Small models often join two parts
of a sentence with "..." or correct a misspelled word. Then runic stores the words that
stand in the chunk. It does not accept a quote with another number, with a word more or
less, or with its parts in another order, because it could say something else.
It also leaves a fact out if a word that it would replace is part of a name or a value of
that fact.

### The report

The report lists what was read but not written, with the reason:

```python
for item in report.left_out:
    print(item.reason, item.item)

for fact in report.sample(24):   # compare these with the document
    print(fact)
```

Reasons are, for example, a pair of types that the ontology does not allow, or a
quote that is not in the text. If a document states two different numbers for one
attribute, runic stores the first one and reports the other. If a document states two
different texts, runic stores both of them completely, with "; " between them.

---

## Tables without a model

A large table is too long for a small model, and a value must not move to the wrong
column. So you write once what each column means, and code reads the rows:

```yaml
# tables.yaml
tables:
  - file: machines.csv
    type: Equipment
    name: Tag
    columns:
      Pressure: {attribute: max_pressure}
      Hall: {relation: LOCATED_IN, type: Room}
```

```python
report = rag.ingest_rows("machines.csv", mapping="tables.yaml")
```

| Column rule | Meaning of a cell |
| --- | --- |
| `{attribute: a}` | A value of the thing in this row. |
| `{relation: R, type: T}` | The name of another thing that is linked with the thing in this row. |
| `{relation: R, type: T, attribute: a}` | A value of another thing. This thing is named after the column, or after `name`. |

| Table field | Meaning | Default |
| --- | --- | --- |
| `file` | The file name. | |
| `sheet` | The sheet of a spreadsheet. | The first sheet |
| `header` | The row with the headers, counted from 1. | `1` |
| `layout` | Use `columns` if the table has one thing in each column. | `rows` |
| `delimiter` | The character between the cells of a CSV file. | Found in the header |

The rows are also stored as chunks, so you can search them. A column with an empty
header, or with a header that exists twice, is not clear. runic does not guess its
meaning. The report names the column, and its values are not written as facts.

A cell that only has a dash or dots counts as empty. A thing keeps the description from
a text if a table only repeats its name.

CSV files need no further package. For `.xlsx` files, install the extra
`runic-rag[tables]`. runic reads the stored result of a formula, and a merged cell
counts for all cells that it covers.

---

## Questions

With an ontology file, the mode `auto` first asks the model for a plan. The model
chooses the kind of the question and the types and relations that fit, and it can
only choose names from the file.

- **A question for a fact** is answered from the best chunks. The model also reads
  the facts along the chosen relations and the chunks around the best hits.
- **A question for a list or a count** is answered from the graph. Code collects all
  things of the chosen types, compares exact values and counts. The model only
  chooses the lines that fit and joins two spellings of one thing. Then it reads 30
  chunks, adds things that the graph does not have, and checks the finished list.
  Entries that probably do not belong there, e.g. a general term, are not deleted. You
  find them in `answer.doubtful` and at the end of the text under "Not certain".
- **A question for the documents that fit** is answered document by document. The model
  reads the best chunks of each document and decides if the document fits. A document
  without a hit gets a search of its own, so none is skipped without notice. This is
  also used if every document describes one thing and the question asks which of these
  things fit, e.g. "Which machines have an emergency stop?".

```python
answer = rag.query("Which machines stand in hall 7?")
for item in answer.items or []:
    print(item.name, item.values, item.documents, item.quote)
```

`values` holds the attributes of the thing, `quote` the words from which it was read, and
`answer.items` is `None` for a fact. Use `mode="list"` if you know that you need a
complete list. Set `RUNIC_RAG_RETRIEVAL__PLAN_QUESTIONS=false` to save the additional model call.
See [Retrieval & answers](./retrieval.md) for the other modes.

A list needs several model calls, because the model reads all things of a type in
parts of 40 lines, and every part twice. For documents, it reads four documents in
one call. `RUNIC_RAG_RETRIEVAL__MAX_LISTED` limits the number of things or documents. If there are
more, runic keeps the ones that fit the question best and logs a warning, so the list can
then be incomplete.

---

## Corrections by hand

A person finds single facts that are wrong or missing. Write each correction as one
line into a file:

```json
{"id": "c0001", "action": "add", "new": {"relation": "r02", "from": {"type": "t01", "name": "P-3"}, "to": {"type": "t05", "name": "hall 7"}}, "reason": "The pump was moved in May."}
```

```python
corrections = rag.apply_corrections("corrections.jsonl")
```

Call it after you have ingested or removed documents. Types and relations are named
by their `id`, so a new name in the ontology file changes no entry.

| Action | Effect |
| --- | --- |
| `add` | Writes the thing or relation in `new`. |
| `change` | Replaces `old` with `new`, e.g. another name, type or value. |
| `remove` | Removes the thing or relation in `old`. It stays away after a new ingestion. |
| `confirm` | Keeps a fact, even if a later ingestion does not find it. |
| `merge` | Joins the two things in `old`. The thing in `new` is the one that stays. |
| `keep_apart` | Says that the two things in `old` are different although their names are similar. |
| `withdraw` | Takes back the entry that `withdraws` names. |

`source` says where the fact stands: `document`, `page` and `quote`. The document can
be the path, the file name or the title.

Some entries need a decision, e.g. if the document has a new value and the person had
corrected the old one. runic then keeps the value of the person and lists the entry in
`corrections.questions`. An entry that cannot be applied changes nothing. It is listed in
`corrections.left_out`.

If you take an entry back, runic deletes the things and relations that the entry changed.
`corrections.read_again` names all documents that support them, also documents that you
ingested after the correction. Ingest these documents again to restore what they say, and
then apply the corrections again.

---

## Limits

- The typed graph is tested with FalkorDB, Neo4j, Memgraph, ArcadeDB, Apache AGE and
  RelateDB, but not with the two Neptune backends. Apache AGE stores only one label
  for each node, so a thing there has the label `Entity` and its type in the property
  `type`. A query with `{type: 'Pump'}` works on all of them.
- An existing graph with `RELATES_TO` edges is not converted. Ingest the documents
  again into a new graph.

## Next steps

::: info See also

- [Ingesting documents](./ingestion.md): the pipeline without an ontology file.
- [Retrieval & answers](./retrieval.md): the modes and the settings of the search.
- [Configuration & deployment](./configuration.md): all settings and the command line.
- [Writing custom ports](./custom-ports.md): use your own reader, extractor or embedder.
:::
