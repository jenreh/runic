# Ingesting documents

Ingestion is how `runic.rag` turns raw text into a knowledge graph. Each
document is chunked, the chunks are mined for entities and relations, those
entities are deduplicated against what is already in the graph, and the whole
result is written in one writer session. New data is written with `MERGE`, so
re-ingesting the same text never creates duplicates and shared entities collapse
onto one canonical node — even across documents.

This page covers the pipeline, the two ingest verbs (`ingest_text()` vs
`ingest_document()`), building one graph from many documents, loading bounded
PDF page ranges, what happens if the model fails, and the cost/performance knobs that
keep large runs affordable.

---

## The ingestion pipeline

`ingest_text()` and `ingest_document()` both run the same four-stage write
pipeline. Stages 1–3 fan out and are cached/budgeted; stage 4 writes
everything in a single writer session.

![Text is chunked, extracted, resolved and written to the knowledge graph](../public/diagrams/ingest.svg)

1. **Chunk.** Short paragraphs of the same section and page are joined into chunks of
   about `chunk_size` characters. Tables get chunks of their own. Each chunk keeps its
   `source` tag and a sequence number.
2. **Extract.** The chunk texts are embedded in batches, each together with the title of its
   document and its headings. Then every chunk is sent to the
   LLM in parallel, together with its headings, to extract entities and relations. The
   [ontology](./ontologies.md) says which entity types are allowed.
3. **Resolve.** Each extracted entity is mapped to a canonical key — a
   deterministic key plus vector dedup against the store — so surface variants
   ("Ada Lovelace", "Lovelace") collapse onto one node.
4. **Write.** In one `GraphStore.writer()` session the service first removes the stored
   version of the document, if its text, metadata, model or ontology has changed. Then it
   writes `Chunk` nodes (with embeddings), upserts `Entity` nodes, creates `RELATES_TO`
   edges between entities, and records `Chunk-[:MENTIONS]->Entity` provenance.
   These writes are `MERGE` statements, which is what makes ingestion idempotent.

With an [ontology file](./ontology-file.md), step 2 may only use the types and
relations of the file, step 3 uses fixed rules for the identity of a thing, and step 4
writes each relation with its own edge type.

::: warning Not one transaction on every backend
On a backend with transactions (see the [feature matrix](../ogm/drivers.md#feature-matrix)),
step 4 is stored as a whole or not at all. FalkorDB, the default, and Neptune Analytics
have none: each statement takes effect at once. If step 4 fails there, the graph holds a
mix of the old and the new version. Ingest the document again to complete the new one.
The result can still differ from a clean ingestion, because entities of the old version
can remain. `rag.find_gaps()` counts those that no chunk mentions.
:::

### The content layer

runic also stores the structure of every document. A `ContentDocument` has sections, and
a `ContentSection` has elements. A `ContentElement` is a paragraph, a list, a table or a
figure. If the document has pages, each page is a `ContentPage`. Every `Chunk` belongs to
these nodes and leads to the next chunk through `NEXT_CHUNK`. A search uses these edges to
show the text around a hit. See [What is stored](./ontology-file.md#what-is-stored) for all
nodes and edges.

If a text refers to another part of its document, e.g. "see section 4.2", the chunk leads to this
part through `CROSS_REFERENCES`.

A figure is found by its caption. A chat model can also
[describe the pictures](./docling.md#descriptions-of-pictures), which is off by default.

![A document has sections and pages, a section has elements, elements have chunks, chunks mention entities and entities relate to each other](../public/diagrams/rag-graph-model.svg)

The `MENTIONS` edge is the provenance backbone: it records which chunk (and
therefore which `source`) mentioned each entity, so an answer can cite the
original document even after entities have been merged. See
[concepts](./concepts.md) for why the graph is built this way, and
[ontologies](./ontologies.md) for tuning what the extractor pulls out.

::: info
The vector index used during extraction and dedup is created by
`bootstrap_schema()`, which is idempotent. Call it once on startup before your
first ingest — it raises `ValueError` if `embedding_dim <= 0`.
:::

---

## `ingest_text` vs `ingest_document`

Use `ingest_text()` for strings you already hold in memory; use
`ingest_document()` to load a file from disk.

`ingest_text(text, *, source)` ingests a raw string. The `source` keyword is
**required** — it is the provenance tag that ends up on every chunk and in every
citation, so make it meaningful.

```python
from runic.rag import GraphRAG, Ontology, RagSettings

rag = GraphRAG.with_defaults(settings=RagSettings())
rag.bootstrap_schema()

report = rag.ingest_text(
    "Ada Lovelace worked with Charles Babbage on the Analytical Engine.",
    source="inline-demo",
)
print(
    f"Ingested: {report.chunks} chunks, {report.entities} entities, "
    f"{report.relations} relations, {report.mentions} mentions"
)
```

`ingest_document(path)` reads a file with its headings, tables and pages before it runs the
same pipeline. It reads PDF, Office, HTML and Markdown files with Docling, and every other
file as plain text. `source` is the string form of `path`, unless you pass another one, e.g.
for an upload with a temporary name.

```python
report = rag.ingest_document("docs/whitepaper.pdf")
report = rag.ingest_document("/tmp/upload-7f3a.pdf", source="whitepaper.pdf")
```

`source` identifies the document. If you ingest a changed text with the same `source`, runic
deletes the old text. To keep the old version, give the new one a `source` of its own and
state what it replaces. See [Versions and relations of documents](./versions.md).

[Reading documents](./docling.md) lists the file types and the settings.

`metadata` holds values that are not in the text, e.g. the version and the dates of a
document:

```python
report = rag.ingest_document(
    "manual-v2.pdf",
    metadata={"version": "2", "valid_from": "2026-05-01"},
    replaces="manual-v1.pdf",
)
```

Every document can have [some of these values](./versions.md#values-without-an-ontology-file)
without an ontology file. An [ontology file](./ontology-file.md#metadata) can add others, e.g.
the customer. With an ontology file you can also pass `subject`, which says what the
document is about.

If your own reader already knows the sections, pages and tables of a document, pass
them as [blocks](./api.md#parseddocument-and-block). runic then stores the right section and
page for every chunk. Each block becomes one element, so use one block for each paragraph:

```python
from runic.rag import Block, ParsedDocument

document = ParsedDocument(
    source="manual.pdf",
    title="Gearbox GB-7",
    blocks=[
        Block(text="The guard is made of S235JR.", headings=("2 Parts",), page=4),
        Block(
            text="Tag | Hall\nGB-7 | hall 7",
            caption="Table 1: Machines",
            headings=("3 Site",),
            page=5,
            kind="table",
        ),
    ],
)
report = rag.ingest_parsed(document)
```

To read tables without a model, use `rag.ingest_rows()`. See
[Tables without a model](./ontology-file.md#tables-without-a-model).

Every verb returns an `IngestionReport` — a frozen value object with the counts
written this run:

| Field | Meaning |
| --- | --- |
| `chunks` | `Chunk` nodes persisted |
| `entities` | distinct entities upserted (after resolution) |
| `relations` | `RELATES_TO` edges created |
| `mentions` | `Chunk-[:MENTIONS]->Entity` provenance edges |
| `left_out` | what was read but not written, with the reason |
| `facts` | the values and relations that were written, only with an ontology file |
| `complete` | `True` if the model has read every chunk |
| `failed` | the chunks that the model could not read, with the reason |
| `old_version_kept` | `True` if nothing was written, because a chunk or all pictures failed and an old version is in the graph |
| `missing_documents` | documents that this one names in a [relation](./versions.md#state-other-relations) or in its [text](./versions.md#references-that-runic-finds-in-the-text) and that are not in the graph yet |

Because every write is a `MERGE`, the report counts *distinct* graph elements,
not raw operations. Re-ingesting identical text yields identical counts and adds
nothing to the graph.

If the text of a `source`, the model or the prompt has changed, runic replaces the old
chunks and all entities and relations that only they support. If the text is empty now,
runic removes the old version. `rag.remove_document(source)` does the same without a new
ingestion.

If you use an ontology file later, ingest the same files again. The typed entities then
replace the generic ones.

::: info
`with_defaults(settings=...)` is the driverless form: it builds a FalkorDB
driver on `localhost:6379` from `settings.database.backend`. To target a different
backend or an existing driver, see [configuration](./configuration.md).
:::

---

## If the model fails

runic treats an error of the model by its kind:

| Error | What runic does |
| --- | --- |
| A temporary error, e.g. a rate limit or a timeout | It tries again with growing waits, up to `RUNIC_RAG_EXTRACTOR__RETRIES` times. If the provider asks for a wait of more than 90 seconds, the chunk fails. |
| An answer in the wrong format | It sends the error to the model, up to three times. |
| A chunk or an answer that is too long | It reads the chunk in two halves. |
| A relation that names an entity which is not in the answer | It asks once more. If the entity is still missing, the relation is listed in `left_out`. |
| A wrong key or an unknown model | It raises a `ConfigError` and stores nothing. |
| A used up budget or quota | It makes no more calls. The remaining chunks count as failed. |

A chunk that fails in the end does not stop the others. runic stores a new document with
its structure, its embeddings and everything that the model has read. Check the report:

```python
report = rag.ingest_document("manual.pdf")
if not report.complete:
    for chunk in report.failed:
        print(f"{chunk.source}, chunk {chunk.chunk_id}: {chunk.reason}")
```

Read the missing chunks later. This works without the files, because runic takes the text
from the graph:

```python
report = rag.extract_missing()
```

- `extract_missing()` reads the missing chunks of all documents. The command
  `python -m runic.rag extract` does the same.
- `report.failed` then lists every chunk that is still missing.
- If you change the version of your ontology file, ingest an incomplete document again.
  `extract_missing()` leaves it out, because one document must not mix two versions.
- With [corrections by hand](./ontology-file.md#corrections-by-hand), call
  `rag.apply_corrections()` afterwards, as after each ingestion.

runic never replaces a complete document with an incomplete one. If a chunk of a changed
document fails, the old version stays and `report.old_version_kept` is `True`. Ingest the
file again in this case. The cache holds the chunks that were read, so the model only
gets the failed ones. The same happens if the new version has only pictures and
[none could be described](./docling.md#descriptions-of-pictures).

Each chunk in the graph has the field `extraction_status`, which is `done`, `failed` or
`off`. `rag.find_gaps()` counts the failed ones.

If the model finds no entity in a whole document, runic logs a warning. Some small models
cannot answer in the format that the extraction needs.

### Without entities

Set `RUNIC_RAG_EXTRACTOR__ENABLED=false` to store only the structure and the embeddings. runic then
calls no chat model during an ingestion, except for the
[descriptions of pictures](./docling.md#descriptions-of-pictures) if you turned them on, and the mode `auto` only searches the chunks.

You can add the entities at any time with `rag.extract_missing()`. It also works while the
setting is `false`. Set it back to `true` afterwards, so that questions use the entities.

::: warning
An ingestion without the extraction replaces a document whose text, model or ontology has
changed. The new version then has no entities until you call `extract_missing()`.
:::

---

## Ingesting multiple documents

To build one graph from several documents, call `ingest_text()` once per
document with a distinct `source`. Entities that recur across documents `MERGE`
onto a single canonical node (entity resolution); their mentions stay attributed
to the document each came from. This is what separates a *graph* RAG from a flat
vector store.

```python
CORPUS: dict[str, str] = {
    "lovelace_biography.txt": DOC_BIOGRAPHY,
    "analytical_engine.txt": DOC_MACHINE,
    "lovelace_legacy.txt": DOC_LEGACY,
    "modern_pioneers.txt": DOC_MODERN,
}

for source, text in CORPUS.items():
    report = rag.ingest_text(text, source=source)
    print(
        f"  {source:<24} "
        f"chunks={report.chunks}  entities={report.entities}  "
        f"relations={report.relations}  mentions={report.mentions}"
    )
```

To *prove* the dedup worked, inspect `answer.context` after a query. The
retrieval context exposes the canonical entities behind the answer: an entity
reached from several documents appears exactly **once** in `context.entities`,
while the citations span multiple sources.

```python
answer = rag.query(
    "How is Ada Lovelace connected to the Analytical Engine and Alan Turing?",
    mode="hybrid",
)

# Each canonical entity shows up once, no matter how many docs mentioned it.
context = answer.context
if context is not None:
    for entity in context.entities:
        print(
            f"  - {entity.name} ({entity.type}) "
            f"key={entity.canonical_key} score={entity.score:.4f}"
        )

# Provenance lives on the citations, which span the source documents.
sources_seen = {citation.source for citation in answer.citations}
print(f"distinct sources cited: {len(sources_seen)} of {len(CORPUS)}")
```

Each `EntityHit` carries `name`, `type`, `canonical_key`, `description`, and a
`score`; `RelationHit` exposes `source_key`, `target_key`, `rel_type`, and
`description` for the edges traversed in the graph. Always guard `answer.context`
for `None` — it is populated on retrieval but may be absent.

::: info
The full runnable version is
[examples/rag/03_multiple_documents.py](https://github.com/jenreh/runic/blob/main/examples/rag/03_multiple_documents.py).
:::

---

## Reading a part of a PDF

To keep a run cheap, read only some pages of a large PDF. The reader has an option for it:

```python
from runic.rag import GraphRAG, RagSettings
from runic_docling import DoclingReader, DoclingSettings

reader = DoclingReader(DoclingSettings(page_range=(1, 8)))
rag = GraphRAG.with_defaults(settings=RagSettings(), reader=reader)
report = rag.ingest_document("BusinessMagazin.pdf")
```

Both numbers belong to the range, and the first page is 1. For all options see
[Reading documents](./docling.md#settings).

::: info
The PDF walkthrough is
[examples/rag/04_manager_magazin_pdf.py](https://github.com/jenreh/runic/blob/main/examples/rag/04_manager_magazin_pdf.py),
which ingests the same pages under two ontologies and compares the results.
:::

---

## Controlling cost & performance

Ingestion calls the LLM once per chunk and the embedder in batches, so a large
corpus can be expensive. `RagSettings` exposes four levers. Change the group that
holds them with `model_copy`, then pass the settings to `with_defaults`:

```python
from runic.rag import GraphRAG, load_settings

settings = load_settings()
limits = settings.limits.model_copy(
    update={
        "max_llm_calls": 300,  # hard cap on LLM calls (0 = unlimited)
        "max_tokens": 0,  # hard cap on estimated tokens (0 = unlimited)
        "concurrency": 8,
        "requests_per_minute": 0,
    }
)
embedding = settings.embedding.model_copy(update={"batch_size": 128})
settings = settings.model_copy(
    update={"limits": limits, "embedding": embedding, "cache_dir": ".cache/runic-rag"}
)
rag = GraphRAG.with_defaults(settings=settings)
```

**`BudgetGuard` (`limits.max_llm_calls` / `limits.max_tokens`).** A hard ceiling on spend.
`with_defaults` builds **one shared** `BudgetGuard` that spans ingestion *and*
the query path, so the caps cover the whole run rather than each component in
isolation. The guard checks *before* each request and counts every answer of the
model, also one in the wrong format. `0` means unlimited. Tokens are a tiktoken
estimate, not a provider's billed usage.

**Content cache (`cache_dir`).** Extractions and embeddings are memoised in a
content-addressed cache keyed by content hash. Re-ingesting unchanged text — or
a corpus that overlaps a previous run — skips the LLM and embedder entirely.
Point `cache_dir` at a persistent path to make re-ingestion nearly free. The key also
holds what decides the result. For an extraction this is the provider, the model,
the prompt and the ontology. For an embedding it is the model, the endpoint and the
document prefix, and for a local model also the dimension. runic logs a warning if
the graph holds chunks that another embedding model wrote.

**Batched embeddings (`embedding.batch_size`).** Chunk and entity texts are embedded
in one `embed_batch` request per group of `embedding.batch_size` texts instead of
one request per text, so a document with K distinct texts issues
`ceil(K / embed_batch_size)` requests. Each batch counts as a single budget /
rate-limit unit.

**Concurrency & throttling (`limits.concurrency` / `limits.requests_per_minute`).**
Per-chunk extraction runs in parallel across `limits.concurrency` workers.
`limits.requests_per_minute` rate-limits every LLM/embedder request (`0` disables the
limit) — raise concurrency for speed, set a rate limit to stay under a provider
quota.

::: warning
If `limits.max_llm_calls` or `limits.max_tokens` is reached while the model reads the chunks, the
remaining chunks [count as failed](#if-the-model-fails). If it is reached before, the
ingestion raises `BudgetExceededError` and stores nothing. A cap can be passed by a few
calls, because the chunks that are read at the same time still finish and the names of
the entities found so far are embedded.
:::

The full environment-variable table (`RUNIC_RAG_*`) lives in
[configuration](./configuration.md).

---

## Recommendations

::: tip

- **Tag a meaningful `source` per document.** It is what shows up in citations
  (`Citation.source`) and on every `MENTIONS` edge — a stable, human-readable id
  pays off when you trace an answer back to its origin.
- **Cap cost on big PDFs.** Set `limits.max_llm_calls` before ingesting a large
  document, so that the extraction stops there instead of draining your quota.
- **Check `report.complete` after each ingestion.** If it is `False`, call
  `rag.extract_missing()` later.
- **Make re-ingestion cheap.** Set `RUNIC_RAG_CACHE_DIR` (or `cache_dir`) to a
  persistent path; repeated and overlapping ingests then skip the LLM and
  embedder via the content cache.
- **Ingest related documents into ONE graph.** Shared entities `MERGE` onto a
  single canonical node, so cross-document questions traverse a connected graph
  instead of isolated islands.
:::

---

## Next steps

::: info See also

- [Retrieval & answers](./retrieval.md) — how questions are answered, retrieval modes, and `answer.context`
- [Document parsing with Docling](./docling.md) — structure-aware parsing of complex PDFs, tables, and scans
- [Designing & optimizing ontologies](./ontologies.md) — tune what the extractor pulls out of each chunk
- [Configuration & deployment](./configuration.md) — the full `RUNIC_RAG_*` settings reference
- [API Reference](./api.md) — `IngestionReport`, `DoclingReader`, and the rest of the surface
- [examples/rag/03_multiple_documents.py](https://github.com/jenreh/runic/blob/main/examples/rag/03_multiple_documents.py) — multi-document ingestion + dedup proof
- [examples/rag/04_manager_magazin_pdf.py](https://github.com/jenreh/runic/blob/main/examples/rag/04_manager_magazin_pdf.py) — bounded PDF ingestion with a cost budget
:::
