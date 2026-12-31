# API Reference

> **Note:** This is a manually-maintained API reference. For the authoritative API, read the [source on GitHub](https://github.com/jenreh/runic/tree/main/runic/rag).

`runic.rag` is a thin Graph-RAG SDK layered on [`runic.ogm`](../ogm/api.md): it adds
entity/relation extraction, embeddings, graph storage, and hybrid (vector +
fulltext + graph-expansion) retrieval. The public surface is the `GraphRAG`
facade plus the domain value objects, configuration, ontology, OGM models,
default adapters, and ports needed to extend or test the pipeline. Everything
imports from `runic.rag`. For the end-to-end workflow, start with the
[quickstart](./quickstart.md); this page is the reference.

```python
from runic.rag import GraphRAG, Ontology, RagSettings
```

---

## GraphRAG facade

`runic.rag.facade.GraphRAG`

The single entry point. It hides all wiring: given a driver (or a prebuilt
store) plus its ports, it composes an ingestion service and a retrieval service
and exposes the verbs in the table [below](#verbs). Construct it with `with_defaults()` for the
batteries-included path, or call the constructor directly to swap any stage.

### `with_defaults`

```python
@classmethod
def with_defaults(
    cls,
    driver: Any = None,
    *,
    settings: RagSettings | None = None,
    ontology: Ontology | None = None,
    chunker: Chunker | None = None,
    extractor: Extractor | None = None,
    embedder: Embedder | None = None,
    synthesizer: Synthesizer | None = None,
    subject_of: Callable[[ParsedDocument], Subject] | None = None,
    questions: QuestionReader | None = None,
    reader: DocumentReader | None = None,
    describer: FigureDescriber | None = None,
    detector: CommunityDetector | None = None,
    summarizer: CommunitySummarizer | None = None,
) -> GraphRAG: ...
```

Build a fully-wired `GraphRAG` with the production adapters. All arguments are
optional — the driverless form is the documented default:

- `driver` — `None` builds a driver from `settings.database.backend` (FalkorDB on
  localhost by default, otherwise Neo4j/Memgraph/ArcadeDB/AGE/Neptune/RelateDB).
- `settings` — `None` calls `load_settings()` (reads the environment + `.env`).
- `ontology` — `None` uses the file in `settings.ontology_file`, or
  `Ontology.default()` without one.
- `chunker`, `extractor`, `embedder`, `synthesizer`, `questions` — replace the default
  adapter of that name.
- `reader` — reads the files in `ingest_document`. `None` uses `settings.reader`, which
  is [Docling](./docling.md). Docling also reads the files that `reader` does not support.
- `describer` — describes the pictures of a document. `None` uses the chat model if
  `settings.figures.describe` is on. Otherwise
  [no picture is described](./docling.md#descriptions-of-pictures).
- `detector`, `summarizer` — find and summarize the [communities](./communities.md), if
  `settings.communities.enabled` is on. `None` uses Leiden and the chat model.
- `subject_of` — says what a document is about, for documents that are ingested
  without `subject`. It is only used with an [ontology file](./ontology-file.md).

```python
from runic.rag import GraphRAG, RagSettings

rag = GraphRAG.with_defaults(settings=RagSettings())
```

::: info
To select and configure a backend explicitly (e.g. build a driver with
`create_driver(...)`), see [configuration](./configuration.md).
:::

### Constructor (extension seam)

```python
def __init__(
    self,
    driver_or_store: Any,
    *,
    ontology: Ontology,
    chunker: Chunker,
    extractor: Extractor,
    embedder: Embedder,
    resolver: EntityResolver,
    retrievers: dict[str, Retriever],
    reranker: Reranker,
    synthesizer: Synthesizer,
    settings: RagSettings,
    budget: BudgetGuard | None = None,
    reader: DocumentReader | None = None,
    describer: FigureDescriber | None = None,
) -> None: ...
```

Every collaborator is an injected port, so the whole pipeline is swappable and
unit-testable with fakes. `driver_or_store` may be an OGM driver (wrapped in a
`GraphStore`) or an already-built store. `retrievers` maps a retriever name to a
`Retriever`; the planner expects the keys `"vector"`, `"fulltext"`, `"local"`,
and `"highlevel"`. `reader` reads the files in `ingest_document`
and is Docling by default. Without a `describer` no picture is described.

### Verbs

| Method | Signature | Description |
|---|---|---|
| `bootstrap_schema` | `bootstrap_schema() -> None` | Create the entity types and indexes for the ontology. Idempotent. |
| `ingest_text` | `ingest_text(text: str, *, source: str, metadata: dict \| None = None, relations: Sequence[DocumentRelation] = (), replaces: str \| Path \| None = None) -> IngestionReport` | Ingest `text` tagged with the required `source`; return the report. |
| `ingest_document` | `ingest_document(path: str \| Path, *, source: str \| None = None, subject: Subject \| None = None, metadata: dict \| None = None, relations: Sequence[DocumentRelation] = (), replaces: str \| Path \| None = None) -> IngestionReport` | Read a file with its structure and ingest it; return the report. `source` is the path by default. `replaces` names the [old version](./versions.md), and `relations` holds [other relations](./versions.md#state-other-relations). |
| `ingest_parsed` | `ingest_parsed(document: ParsedDocument, *, subject: Subject \| None = None, relations: Sequence[DocumentRelation] = (), replaces: str \| Path \| None = None) -> IngestionReport` | Ingest a document that your own reader has already read. |
| `ingest_rows` | `ingest_rows(path: str \| Path, *, mapping: str \| Path, metadata: dict \| None = None, relations: Sequence[DocumentRelation] = (), replaces: str \| Path \| None = None) -> IngestionReport` | Ingest the tables of a CSV file or a spreadsheet without a model. Needs an ontology file. |
| `extract_missing` | `extract_missing() -> IngestionReport` | Read the stored chunks that [have no entities yet](./ingestion.md#if-the-model-fails). The files are not needed. |
| `remove_document` | `remove_document(source: str) -> int` | Remove a document and everything that only it supports; return the number of removed chunks. |
| `apply_corrections` | `apply_corrections(path: str \| Path) -> CorrectionReport` | Apply the [corrections](./ontology-file.md#corrections-by-hand) of a person. Needs an ontology file. |
| `build_communities` | `build_communities(*, dry_run: bool = False) -> CommunityBuildReport` | Group the entities and summarize each group, see [Communities](./communities.md). Needs `communities.enabled`. |
| `graphs` | `graphs(context: RetrievalContext) -> PromptGraphs` | The [two graphs](./communities.md#show-what-stands-behind-an-answer) behind an answer. |
| `find_gaps` | `find_gaps() -> dict[str, int]` | Count things, relations, elements and chunks without their connection, and chunks whose extraction failed. |
| `query` | `query(q: str, *, mode: str = "auto", only: Mapping \| None = None, as_of: date \| str \| None = None, include_outdated: bool = False, include_related: bool \| Collection[str] = False, widen: str \| None = None) -> Answer` | Answer `q` using the configured retrievers; return a cited `Answer`. Only [valid documents](./versions.md#which-documents-are-valid) are used. `include_related` adds [what belongs to a document](./versions.md#ask-about-a-document-and-what-belongs-to-it). |
| `retrieve` | `retrieve(q: str, *, mode: str = "auto", only: Mapping \| None = None, as_of: date \| str \| None = None, include_outdated: bool = False, include_related: bool \| Collection[str] = False, widen: str \| None = None) -> RetrievalContext` | Return the context for `q` without an answer. |
| `list_documents` | `list_documents(*, as_of: date \| str \| None = None) -> list[StoredDocument]` | Return all documents with their metadata, relations and annexes, and whether they are valid. |
| `relate_documents` | `relate_documents(source: str, kind: str, target: str) -> bool` | State or confirm a [relation](./versions.md#state-other-relations) without an ingestion. `False` means that `target` is not in the graph yet. |
| `unrelate_documents` | `unrelate_documents(source: str, kind: str, target: str) -> bool` | Take a relation back or reject a [suggestion](./versions.md#suggestions-from-an-ontology-file). `False` means that there was none. |

`mode` is one of `"auto"`, `"local"`, `"hybrid"`, `"chunks"`, `"list"`, or `"global"`; any
other value raises `ValueError`. With an ontology file, `auto` lets the model plan the
question. Without one it is a cheap heuristic (not an LLM classifier): it picks
`local` when the query has 8 or fewer tokens and contains no broad-cue word
(`all`, `across`, `compare`, `overall`, `themes`, `trends`, `summarize`,
`summary`, `relationship`, `relationships`, `everything`), and `hybrid`
otherwise. See [retrieval](./retrieval.md) for what each mode does.

::: warning
`bootstrap_schema()` raises `ValueError` when `embedding_dim <= 0` — the vector
index needs a real dimension. Keep `RUNIC_RAG_EMBEDDING__DIM` aligned with your
embedding model (1536 for `text-embedding-3-small`).
:::

---

## Ontology

`runic.rag.ontology.Ontology`

Bundles the entity-type vocabulary with its backing OGM `Entity` subclasses.
The ontology drives both schema bootstrap and which types the extractor is
allowed to emit.

```python
def __init__(self, entity_models: list[type[Entity]] | None = None) -> None: ...
```

Construct directly with explicit `Entity` subclasses, or use the two factories.

| Member | Signature | Description |
|---|---|---|
| `default` | `Ontology.default() -> Ontology` | The generic built-in subtypes: `Person`, `Organization`, `Location`, `Concept`, `Product`, `Event`. |
| `from_types` | `Ontology.from_types(type_names: list[str]) -> Ontology` | Build a tuned vocabulary; reuses built-in subtypes by name, else generates one dynamically. |
| `entity_types` | `entity_types() -> list[str]` | Ordered list of entity-type names in this ontology. |
| `from_file` | `Ontology.from_file(path: str \| Path) -> Ontology` | Read an [ontology file](./ontology-file.md). The checked file is in `spec`. |
| `from_spec` | `Ontology.from_spec(spec: OntologyFile, *, models=None, content_models=None) -> Ontology` | Use a checked file, with your own or with generated classes. |
| `subtype_for` | `subtype_for(type: str) -> type[Entity]` | The `Entity` subclass for `type`; falls back to the base `Entity` for unknown names. |
| `schema_models` | `schema_models() -> list[type]` | All OGM models needed to bootstrap: base `Entity`, every subtype, `Chunk`, and `RelationEdge` (deduped, base-first). |

```python
from runic.rag import Ontology

generic = Ontology.default()
tuned = Ontology.from_types(["Company", "Executive", "Industry", "FinancialMetric", "Market"])
```

See [ontologies](./ontologies.md) for tuning guidance and custom subclasses.

---

## RagSettings & load_settings

`runic.rag.config.RagSettings`, `runic.rag.config.load_settings`

Strongly-typed runtime configuration, built on appkit-commons. A field is read from the
variable `RUNIC_RAG_<GROUP>__<FIELD>`.

```python
class RagSettings(BaseConfig):
    ontology_file: str | None
    reader: str | None
    cache_dir: str
    llm: LLMSettings
    embedding: EmbeddingSettings
    database: DatabaseSettings
    chunking: ChunkingSettings
    extractor: ExtractionSettings
    figures: FigureSettings
    resolution: ResolutionSettings
    limits: LimitSettings
    retrieval: RetrievalSettings

def load_settings() -> RagSettings: ...
```

`load_settings()` returns the `RagSettings` that the application has registered with
appkit-commons. Without one, it reads `.env` and the environment. `llm.provider` and
`embedding.provider` have no default. The package of the provider brings the default model and
a section of its own for the key and the address, e.g. `OpenAISettings`. The groups and the full environment table are
in [configuration](./configuration.md).

---

## Domain value objects

`runic.rag.domain`

All domain value objects are **frozen pydantic v2 models** — immutable and
deliberately decoupled from the OGM node models (e.g. the domain `Chunk` is
distinct from the OGM `Chunk` node).

### Ingestion side

#### `Chunk`

A contiguous slice of source text produced by a chunker.

| Field | Type | Description |
|---|---|---|
| `id` | `str` | Stable chunk identifier. |
| `text` | `str` | The chunk text. |
| `seq` | `int` | Ordinal position within the source. |
| `source` | `str` | Origin tag (file path or caller-supplied source). |
| `title`, `headings`, `page`, `kind`, `language` | | Where the chunk stands in its document. |
| `blocks` | `tuple[int, ...]` | The positions of its blocks in `ParsedDocument.blocks`. If it is empty, runic looks for the text of the chunk in the blocks. |
| `own_text` | `str \| None` | What the document itself says, if `text` also has words of a model, e.g. the description of a picture. Only this text gives facts. |

#### `DocumentLayout` and `LayoutItem`

What a [reader](./docling.md) found in a file. `DocumentLayout` has the `items` in reading
order, the `language` and the `media_type`. A `LayoutItem` has these fields. A reader leaves
a field empty if the file does not provide the value.

| Field | Meaning |
| --- | --- |
| `role` | `title`, `heading`, `paragraph`, `list`, `table`, `figure`, `caption`, `page_header` or `page_footer` |
| `text` | The text. An item of a list includes its sign or number. |
| `level` | The level of a heading below the title, from 1 down |
| `page` | The page, counted from 1 |
| `bbox` | The left, top, right and bottom edge as shares of the page from 0 to 1, counted from the top left corner |
| `caption` | The caption of a table or figure |
| `rows`, `header_rows` | The cells of a table, and how many of the first rows are its header |
| `image`, `image_type` | The picture and its media type |
| `description`, `described_by` | A text that a model wrote about the picture, and the name of the model |

#### `ParsedDocument` and `Block`

A document that was read, before it is cut into chunks. A `ParsedDocument` has `source`,
`title`, `blocks`, `language`, `media_type`, `metadata` and `relations`. The `relations` are
a list of [`DocumentRelation`](#documentrelation). A `Block` is a part of the document, e.g. a paragraph. Only `text` is required:

| Field | Meaning |
| --- | --- |
| `text` | The text. A row of a table is one line. |
| `kind` | `text` (default), `heading`, `table` or `figure` |
| `headings` | The headings above it, from the chapter down. A block of the kind `heading` begins a new section and is the last of its own `headings`. |
| `page` | The page, counted from 1 |
| `caption` | The caption of a table or figure |
| `header_lines` | How many of the first lines of a table are repeated in each of its chunks, `1` by default |
| `bbox` | The place on the page, as in `LayoutItem` |
| `description`, `described_by` | A text about a picture, and the model that wrote it |
| `image`, `image_type` | The picture and its media type. runic never stores the picture. |

You can leave out the `heading` blocks. Blocks with the same `headings` then share one
section.

#### `Subject`

What a document describes: `name`, `aliases`, and `many` for a document about many
things.

#### `ExtractedEntity`

An entity surfaced by the extractor from a chunk.

| Field | Type | Description |
|---|---|---|
| `name` | `str` | Surface name as extracted. |
| `type` | `str` | Entity-type name (from the ontology vocabulary). |
| `description` | `str` | Optional one-line description (default `""`). |

#### `ExtractedRelation`

A directed relation between two extracted entities (by name).

| Field | Type | Description |
|---|---|---|
| `source` | `str` | Source entity name. |
| `target` | `str` | Target entity name. |
| `rel_type` | `str` | Relation type label. |
| `description` | `str` | Optional description (default `""`). |
| `confidence` | `float` | Extractor confidence in `[0, 1]` (default `1.0`). |

#### `Extraction`

The full set of entities and relations extracted from one chunk.

| Field | Type | Description |
|---|---|---|
| `entities` | `list[ExtractedEntity]` | Extracted entities (default empty). |
| `relations` | `list[ExtractedRelation]` | Extracted relations (default empty). |
| `requests` | `int` | How often the model has answered for this chunk, for the budget. An extractor that does not count leaves it at `0`. |

#### `IngestionReport`

`runic.rag.services.ingestion.IngestionReport`

Returned by every `ingest_*` method and by `extract_missing()` — frozen counts of what
was written this run.

| Field | Type | Description |
|---|---|---|
| `chunks` | `int` | Chunks persisted. |
| `entities` | `int` | Distinct entities upserted. |
| `relations` | `int` | Relation edges created. |
| `mentions` | `int` | Chunk→entity mention links created. |
| `left_out` | `list[LeftOut]` | What was read but not written, each with `reason`, `item` and `chunk_id`. |
| `facts` | `list[ReadFact]` | The values and relations that were written, only with an ontology file. |
| `failed` | `list[FailedChunk]` | The chunks that the model could not read, each with `chunk_id`, `source` and `reason`. |
| `old_version_kept` | `bool` | `True` if nothing was written, because a chunk failed and a complete old version is in the graph, or because the new version has only pictures and none could be described. |
| `missing_documents` | `list[str]` | The documents that this one names in a relation or in its text and that are not in the graph yet. |
| `complete` | `bool` (property) | `True` if `failed` is empty. |

See [If the model fails](./ingestion.md#if-the-model-fails) for what to do with failed chunks.

`report.sample(24)` returns random facts, so that you can compare them with the
document.

### Retrieval side

#### `ScoredKey`

| Field | Type | Description |
|---|---|---|
| `key` | `str` | Canonical entity/chunk key. |
| `score` | `float` | Normalized similarity score in `[0, 1]`. |

#### `EntityHit`

An entity returned by retrieval, with its relevance score.

| Field | Type | Description |
|---|---|---|
| `canonical_key` | `str` | Canonical entity key. |
| `name` | `str` | Entity name. |
| `type` | `str` | Entity-type name. |
| `description` | `str` | Entity description. |
| `score` | `float` | Relevance score. |
| `attributes` | `dict[str, str]` | Values with their units, only with an ontology file. |

#### `ChunkHit`

A source chunk returned by retrieval, with its relevance score.

| Field | Type | Description |
|---|---|---|
| `id` | `str` | Chunk id. |
| `text` | `str` | Chunk text. |
| `source` | `str` | Origin tag. |
| `score` | `float` | Relevance score. |
| `own_text` | `str \| None` | What the document itself says, if `text` also has words of a model, e.g. the description of a picture. |

`document_text` returns the text without the words of a model.

#### `RelationHit`

A relation edge discovered while expanding the entity neighbourhood.

| Field | Type | Description |
|---|---|---|
| `source_key` | `str` | Source entity key. |
| `target_key` | `str` | Target entity key. |
| `rel_type` | `str` | Relation type label. |
| `description` | `str` | Relation description. |

#### `RetrievalContext`

The assembled evidence for a query.

| Field | Type | Description |
|---|---|---|
| `query` | `str` | The originating query string. |
| `entities` | `list[EntityHit]` | Retrieved entities (default empty). |
| `chunks` | `list[ChunkHit]` | Retrieved source chunks (default empty). |
| `relations` | `list[RelationHit]` | Expanded relations (default empty). |
| `documents` | `list[StoredDocument]` | The documents behind the chunks and relations, and those that have replaced them. |
| `communities` | `list[CommunityHit]` | Communities of the mode `global`, each with `id`, `level`, `title`, `summary`, `sources` and `outdated`. |

#### `PromptGraphs`

`structure` and `ontology` are each a `SmallGraph` with `nodes` (`GraphNode`: `id`,
`kind`, `name`, `properties`) and `edges` (`GraphEdge`: `source`, `target`, `type`,
`properties`). `missing` lists chunk ids of the context that are not in the graph any more.

#### `CommunityBuildReport`

`communities` (count by level), `model_calls`, `unconnected` entities, `failed_chunks`,
`failed_summaries` and `dry_run`.

#### `StoredDocument`

A document in the graph. `list_documents()` returns it too.

| Field | Type | Description |
|---|---|---|
| `source` | `str` | What identifies the document. |
| `title` | `str` | The title. |
| `metadata` | `dict[str, Any]` | The stored values, e.g. `version`. In a `RetrievalContext`, only the version and the dates. |
| `relations` | `list[DocumentRelation]` | The confirmed relations to other documents. |
| `suggestions` | `list[DocumentRelation]` | The relations that a person still has to confirm. |
| `rejected` | `list[DocumentRelation]` | The relations that a person has taken back. |
| `annexes` | `list[Annex]` | Only filled by `list_documents()`. Each `Annex` has its `source`, and `taken_over_from` with the older version for which it was stated. |
| `missing` | `list[str]` | Only filled by `list_documents()`. The documents that this one names and that are not in the graph. |
| `valid` | `bool` | Whether it is valid on the day in question. |
| `replaced_by` | `str \| None` | The source of the newest version that has replaced it. |
| `outdated_with` | `list[str]` | The sources of its contracts, if it is only outdated because none of them is valid. |
| `dropped_by` | `list[str]` | The sources of its contracts, if it is only outdated because all of them have dropped it. |
| `links` | `list[str]` | What it is for other documents in words, e.g. `annex of Contract B, taken over from Contract A`. |
| `name` | `str` (property) | The title with the version. |
| `note` | `str` (property) | Why the document is not valid, e.g. `replaced by v2.pdf`. Empty if it is valid. |

#### `DocumentRelation`

What a document is for another one. To state a relation, you only need `kind` and `target`.

| Field | Type | Description |
|---|---|---|
| `kind` | `str` | `replaces`, `annex_of`, `amends`, `drops`, `references` or a kind of your own. |
| `target` | `str` | The source of the other document. |
| `method` | `str` | Who found it: `stated` by the application, `title`, `text` or `model`. A relation that you pass is always `stated`. |
| `review` | `str` | `confirmed`, `open` for a suggestion, or `rejected`. You cannot pass an `open` one. |
| `quotes` | `list[str]` | The places in the text that say it. Your own quotes stay until runic finds some in the text. |
| `sources` | `list[str]` | The ids of the chunks with these quotes. |

### Answer side

#### `Citation`

A reference to a source chunk supporting an answer.

| Field | Type | Description |
|---|---|---|
| `chunk_id` | `str` | Id of the cited chunk. |
| `source` | `str` | Origin tag of the cited chunk. |
| `text` | `str` | The cited chunk text. |
| `document` | `str` | The title of the document with its version. |

#### `Answer`

The result of `query()`: a synthesized answer with its supporting evidence.

| Field | Type | Description |
|---|---|---|
| `text` | `str` | The synthesized answer text. |
| `citations` | `list[Citation]` | Supporting citations (default empty). |
| `context` | `RetrievalContext \| None` | The evidence used, or `None`. |
| `items` | `list[ListItem] \| None` | The entries of a complete list, each with `name`, `values`, `documents` and `quote`. `None` for other answers. |
| `doubtful` | `list[ListItem]` | Entries that were found for the list but probably do not belong there. |

::: info
`Answer.context` may be `None` — always guard for it before reading
`context.chunks` or `context.entities`.
:::

---

## OGM models

`runic.rag.models`

These map directly onto graph nodes and edges via [`runic.ogm`](../ogm/api.md).
Embedding fields are typed `Vector | None`, which drives `vecf32()` on FalkorDB
so the KNN index works.

### `Entity`

`Entity(Node, labels=["Entity"], primary_label="Entity")` — a canonical
knowledge-graph entity.

| Field | Declaration | Description |
|---|---|---|
| `canonical_key` | `Field(primary_key=True)` | Primary key. |
| `name` | `Field(index_type="FULLTEXT")` | Fulltext-indexed surface name. |
| `type` | `Field(index=True)` | Indexed entity-type name (in addition to the subtype label). |
| `description` | `Field(default="", index_type="FULLTEXT")` | Fulltext-indexed description. |
| `embedding` | `Field(default=None, index_type="VECTOR")` | `Vector \| None`; backs the vector index. |
| `related` | `Relation(relationship="RELATES_TO", direction="OUTGOING", target="Entity", edge_model=RelationEdge)` | Outgoing relations to other entities. |

**Subtypes** — `Person`, `Organization`, `Location`, `Concept`, `Product`,
`Event`. Each is an `Entity` subclass labelled `["Entity", "<Subtype>"]` with
`primary_label="Entity"`.

### `ChunkNode`

The OGM `Chunk` node, re-exported as `ChunkNode` to disambiguate it from the
frozen domain `Chunk`. A persisted source-text chunk and the entities it
mentions.

| Field | Declaration | Description |
|---|---|---|
| `id` | `Field(primary_key=True)` | Primary key. |
| `text` | `Field(index_type="FULLTEXT")` | Fulltext-indexed chunk text. |
| `source` | `Field(index=True)` | Indexed origin tag. |
| `seq` | `Field(default=0)` | Ordinal position. |
| `embedding` | `Field(default=None, index_type="VECTOR")` | `Vector \| None`; backs the vector index. |
| `extraction_status` | `Field(default=None)` | `done`, `failed` or `off`, see [If the model fails](./ingestion.md#if-the-model-fails). |
| `own_text` | `Field(default=None)` | The text without the description of a picture, only if there is one. |
| `mentions` | `Relation(relationship="MENTIONS", direction="OUTGOING", target="Entity")` | Entities this chunk mentions. |

```python
from runic.rag import ChunkNode  # OGM node
from runic.rag import Chunk      # frozen domain value object
```

### `RelationEdge`

`RelationEdge(Edge, type="RELATES_TO")` — the property model for a typed
relation between two entities.

| Field | Declaration | Description |
|---|---|---|
| `rel_type` | `Field(index=True)` | Indexed relation type label. |
| `description` | `Field(default="")` | Relation description. |
| `confidence` | `Field(default=1.0)` | Extractor confidence. |
| `source_chunk` | `Field(default="")` | Id of the chunk the relation came from. |
| `documents` | `list[str] \| None` | The sources of the documents that have this relation. |
| `value_sources` | `list[str] \| None` | Which document states which description. |

### `FactEdge`

`FactEdge(Edge)` — the base class of all relations from an
[ontology file](./ontology-file.md). It has `sources`, `quotes` and `documents` for
the origin of the fact, and `method`, `model`, `confidence`, `review`,
`ontology_version`, `corrections` and `value_sources`.

### `EntityCommunity`

A community of entities: `community_id`, `level`, `title`, `summary`, `embedding`,
`chunk_ids`, `sources`, `ready` and `stale`. `HAS_COMMUNITY_MEMBER` leads to its
entities and `HAS_SUBCOMMUNITY` to its parts. Its index exists only with
`communities.enabled`.

### The content layer

`ContentDocument`, `ContentSection`, `ContentElement` and `ContentPage` are the nodes that
hold the structure of a document. See
[What is stored](./ontology-file.md#what-is-stored) for their fields and edges. In Python
you follow the edges with these relations:

| Node | Relations |
| --- | --- |
| `ContentDocument` | `sections`, `elements`, `pages`, `chunks`, `related_documents` (the documents to which this one has a relation, also a suggested one) |
| `ContentSection` | `sections`, `elements`, `chunks`, `following`, `previous` |
| `ContentElement` | `chunks`, `following`, `previous` |
| `ContentPage` | `chunks` |

---

## Ports

`runic.rag.ports`

Every collaborator the services depend on is a `typing.Protocol` (all
`@runtime_checkable`), enabling constructor injection and trivial fakes in
tests. Pass your own implementation through the `GraphRAG` constructor to swap a
stage — see [Writing custom ports](./custom-ports.md) for the how-to and the
contract each port must honour.

| Port | Method | Description |
|---|---|---|
| `Chunker` | `split(text: str, *, source: str) -> list[Chunk]` | Split raw text into ordered domain chunks. |
| `DocumentReader` | `supports(source: str) -> bool`; `read(path: str \| Path) -> DocumentLayout`; `fingerprint -> str` (property) | Find the headings, paragraphs, tables and figures in a file. |
| `FigureDescriber` | `describe(image: bytes, media_type: str, caption: str, headings: tuple[str, ...]) -> str`; `model: str` (attribute); `fingerprint -> str` (property) | Say what a picture shows. It is only used if you [turn it on](./docling.md#descriptions-of-pictures). It raises the same errors as an `Extractor` and must be thread-safe. |
| `Extractor` | `extract(chunk: Chunk, *, entity_types: list[str]) -> Extraction` | Extract entities and relations from one chunk. |
| `Embedder` | `dimension -> int` (property); `embed(text: str) -> list[float]`; `embed_batch(texts: list[str]) -> list[list[float]]` | Turn text into dense vectors; batch order matches input. |
| `EntityResolver` | `canonical_key(entity: ExtractedEntity) -> str`; `find_duplicate(entity, embedding, store) -> str \| None` | Decide canonical identity and detect existing duplicates. |
| `Retriever` | `retrieve(query: str, *, top_k: int) -> RetrievalContext` | Build a retrieval context for a query. |
| `Reranker` | `rerank(query: str, contexts: list[RetrievalContext], *, top_k: int) -> RetrievalContext` | Fuse, reorder, and trim contexts into one. |
| `Synthesizer` | `synthesize(query: str, context: RetrievalContext) -> Answer` | Produce a cited answer from context. |
| `Writer` | `add_chunk(chunk_node)`; `upsert_entity(key, name, type, description, embedding, *, source="")`; `relate(src_key, rel_type, dst_key, description, confidence, *, source_chunk, source="")`; `mention(chunk_id, entity_key)` | One graph unit-of-work; changes commit when the context manager exits. |
| `SubjectExtractor` | `extract_about(chunk: Chunk, subject: Subject) -> Extraction` | Optional for an extractor that wants to know what the document is about. |
| `ChunkSearch` | `retrieve(query: str, *, top_k: int, only=None, without=()) -> RetrievalContext` | Search the chunks directly, in every mode. `without` holds the sources of the documents that the question leaves out. |
| `DocumentStore` | `documents(fields=...) -> list[StoredDocument]`; `leave_out(context, without) -> RetrievalContext`; `document_names() -> dict[str, list[DocumentName]]` | Optional for a store. Without it, every question uses all documents. |
| `DocumentWriter` | `documents(fields=...) -> list[StoredDocument]`; `document_relations(source) -> list[DocumentRelation]`; `set_document_relations(source, relations)`; `document_statements(kinds) -> list[DocumentStatement]`; `link_documents(links)`; `document_names()`; `set_document_names(source, names)`; `chunks_like(title) -> dict[str, dict[str, str]]` | Optional for a writer. It stores what the documents are for each other. |
| `ReferenceStore` | `referenced_chunks(ids, *, without=()) -> dict[str, list[str]]` | Optional for a store. The setting `retrieval.context_references` needs it. |
| `QuestionReader` | `plan(...)`; `fitting(...)`; `choose(...)`; `group(...)`; `missing(...)`; `misfits(...)` | The model that plans a question and reads the lines of a list. |
| `GraphStore` | `bootstrap_schema()`; `writer() -> AbstractContextManager[Writer]`; `vector_search(...)`; `fulltext_search(...)`; `get_entities(keys)`; `expand(keys, *, max_hops)`; `chunks_for_entities(keys, *, limit)` | The backend-isolating graph port; hides dialect differences. |

| `CommunityDetector` | `detect(edges, *, max_size) -> list[Cluster]` | Find groups in weighted edges. The same edges must give the same groups. |
| `CommunitySummarizer` | `summarize(facts: CommunityFacts) -> CommunitySummary`; `fingerprint` (attribute) | Write title and summary of a community. It must be thread-safe. |
| `CommunityStore` | `community_things`, `community_relations`, `replace_communities`, `stored_communities`, `mark_communities_outdated`, … | Optional for a store. Communities need it. |
| `PromptStore` | `structure_graph(ids)`; `thing_graph(...)` | Optional for a store. `graphs()` needs it. |

Only `ingest_document` uses the `DocumentReader`. `ingest_text` and `ingest_parsed` need
none. A reader raises a `ReadingError` for every failure.

The concrete `GraphStore` adapter is also exported as `GraphStoreAdapter`
(`= runic.rag.store.GraphStore`) for advanced wiring.

---

## Default adapters

`runic.rag.adapters`

`with_defaults()` wires this production stack. Pass alternatives through the
constructor to override any of them.

| Port | Default adapter |
|---|---|
| `Chunker` | `BlockChunker` |
| `Extractor` | `PydanticAIExtractor` |
| `DocumentReader` | the reader of the plugin that `reader` names: `DoclingReader` from `runic_docling` |
| `FigureDescriber` | none, or `PydanticAIFigureDescriber` with `settings.figures.describe` |
| `Embedder` | the embedder of the plugin that `embedding.provider` names: `OpenAIEmbedder` from `runic_openai` |
| `EntityResolver` | `TwoStageResolver` |
| `Retriever` (`"vector"`) | `VectorRetriever` |
| `Retriever` (`"fulltext"`) | `FulltextRetriever` |
| `Retriever` (`"local"`) | `LocalRetriever` |
| `Retriever` (`"highlevel"`) | `HighLevelRetriever` |
| `Reranker` | `RRFReranker` |
| `Synthesizer` | `PydanticAISynthesizer` |
| `ChunkSearch` | `ChunkRetriever` |
| `GraphStore` | `store.GraphStore` (exported as `GraphStoreAdapter`) |
| `CommunityDetector` | `LeidenDetector`, with `communities.enabled` |
| `CommunitySummarizer` | `PydanticAICommunitySummarizer`, with `communities.enabled` |

With an [ontology file](./ontology-file.md), the default extractor is `OntologyExtractor`,
and `OntologyQuestions` is the `QuestionReader`.

::: info
`ParagraphChunker` is an exported alternative. More come with the packages: `OllamaEmbedder`
in `runic_openai`, and `CrossEncoderReranker` and `SentenceTransformerEmbedder` in
`runic_local`. Pass them to the constructor, or choose the embedder with
`RUNIC_RAG_EMBEDDING__PROVIDER`, e.g. `ollama` or `sentence-transformers`.
:::

---

## Exceptions

`runic.rag.exceptions`

| Exception | Base | Raised when |
|---|---|---|
| `RagError` | `Exception` | Base class for all `runic.rag` errors. |
| `BudgetExceededError` | `RagError` | A cost budget (LLM calls or tokens) or the quota of a provider is used up. |
| `ConfigError` | `RagError` | Configuration is missing or invalid, e.g. a wrong key or an unknown model. |
| `ExtractionError` | `RagError` | An extractor cannot read one chunk, or a describer cannot read one picture. An ingestion catches it and lists the chunk in `failed` or the picture in `left_out`. |
| `ReadingError` | `RagError` | A file cannot be read. The text names the file and the reason. |
| `OntologyError` | `RagError` | An ontology file or a table mapping is wrong. The text names every problem. |
| `CorrectionError` | `RagError` | A file with corrections is wrong. The text names the line. |

---

## Next steps

::: info See also
- [Quickstart](./quickstart.md) — the smallest end-to-end loop.
- [Ingesting documents](./ingestion.md) — how the graph is built.
- [Retrieval & answers](./retrieval.md) — how questions are answered, mode by mode.
- [Designing & optimizing ontologies](./ontologies.md) — tune the entity vocabulary.
- [Configuration & deployment](./configuration.md) — the full `RUNIC_RAG_*` table and backend selection.
:::
