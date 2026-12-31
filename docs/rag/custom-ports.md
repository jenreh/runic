# Writing custom ports

Every stage of the `runic.rag` pipeline is a **port** — a `typing.Protocol`
describing one collaborator the services depend on. The chunker, the extractor,
the embedder, the retrievers, the reranker, the synthesizer, and the graph store
are all ports, and each ships with a default adapter. Because the services
depend on the *protocol* and never on a concrete class (the Dependency Inversion
Principle), you can replace any stage with your own implementation without
touching the rest of the pipeline. This page is the how-to: what a port is, how
to implement one correctly, how to wire it in, and — most importantly — what to
keep in mind so your adapter behaves like the one it replaces.

The constructor of [`GraphRAG`](./api.md#graphrag-facade) is the **extension
seam**: every collaborator is an injected argument. `with_defaults()` is just
the batteries-included path that builds the production adapters for you. To swap
a stage, pass your own port to `with_defaults()` or to the constructor, or register it in the
[service registry](./configuration.md#in-an-appkit-application) of appkit-commons.

---

![ingest and query call the SDK services, which depend on ports that adapters implement on top of runic.ogm](../public/diagrams/ports-architecture.svg)

The picture shows the main ports only. The sections below cover the others, such as the reader for files.

## The ten ports

All ports live in `runic.rag.ports` and are exported from `runic.rag`. Each is
`@runtime_checkable`, so `isinstance(obj, Chunker)` works as a coarse sanity
check (it tests for method *presence*, not signatures).

| Port | Method(s) | Swap it to… |
| --- | --- | --- |
| `Chunker` | `split(text, *, source) -> list[Chunk]` | change how documents are segmented (headings, fixed windows, semantic splits) |
| `Extractor` | `extract(chunk, *, entity_types) -> Extraction` | use a different model, prompt, or a rules-based extractor |
| `Embedder` | `dimension`; `embed(text)`; `embed_batch(texts)` | a different embedding provider or a local model |
| `EntityResolver` | `canonical_key(entity)`; `find_duplicate(entity, embedding, store)` | change how surface variants collapse onto one node |
| `Retriever` | `retrieve(query, *, top_k) -> RetrievalContext` | a new retrieval strategy (registered under a name) |
| `Reranker` | `rerank(query, contexts, *, top_k) -> RetrievalContext` | a different fusion/scoring scheme |
| `Synthesizer` | `synthesize(query, context) -> Answer` | change the answer prompt, model, or format |
| `GraphStore` | `bootstrap_schema()`, `writer()`, `vector_search()`, `fulltext_search()`, `get_entities()`, `expand()`, `chunks_for_entities()` | an entirely different persistence layer (rarely needed) |
| `Writer` | `add_chunk()`, `upsert_entity()`, `relate()`, `mention()` | the unit-of-work yielded by a custom `GraphStore` |
| `DocumentReader` | `supports(source)`; `read(path) -> DocumentLayout`; `fingerprint` | another library or service that reads files in `ingest_document` |

The full method signatures and the value objects they exchange are in the
[API reference](./api.md#ports). It also lists the smaller ports, e.g. `ChunkSearch`, or
`FigureDescriber` for [descriptions of pictures](./docling.md#descriptions-of-pictures).

The `DocumentReader` works only for files, so `ingest_text(text, *, source)` never uses it.
If your reader does not support a file type, the installed reader reads the file, or the
one that `settings.reader` names. If it does not know the type either, runic reads the file as plain text.

---

## How a port works

A port is a **structural** protocol, so implementing one is deliberately
low-ceremony:

- **No base class to inherit.** You don't subclass anything. An object satisfies
  `Chunker` the moment it has a `split(self, text, *, source)` method with a
  matching shape — that is all the type checker and the facade require.
  Inheriting the protocol (`class HeadingChunker(Chunker): ...`) is *allowed* and
  documents intent, but it is optional.
- **No registry.** There is no decorator and nothing to register. You construct
  your adapter yourself and hand it to the `GraphRAG` constructor.
- **The domain value objects are the contract currency.** Ports exchange the
  frozen pydantic models in `runic.rag.domain` — `Chunk`, `Extraction`,
  `RetrievalContext`, `Answer`, and friends. Your `split` returns real `Chunk`
  objects; your `synthesize` returns a real `Answer`. Match those types exactly.
- **You own construction.** The facade never builds your adapter — it only calls
  its methods. So your `__init__` can take whatever dependencies you like
  (settings, a client, a model handle); inject them when you wire it in.

::: tip
Match the signature *precisely*, including keyword-only arguments. `split` takes
`source` after a `*`, so it must be passed by keyword — `split(text,
source=src)`, never `split(text, src)`. The services always call ports with the
documented keyword arguments.
:::

---

## Example: a custom chunker

`Chunker` is the simplest port — it has one method, no external dependencies, and
returns plain domain objects. Here is a chunker that splits Markdown into one
chunk per heading section instead of the default paragraph-packing strategy:

```python
import hashlib
import re

from runic.rag import Chunk

_HEADING = re.compile(r"^#{1,6}\s", re.MULTILINE)
_ID_TEXT_PREFIX = 64


class HeadingChunker:
    """Split Markdown into one Chunk per heading section."""

    def split(self, text: str, *, source: str) -> list[Chunk]:
        sections = self._split_on_headings(text)
        return [
            Chunk(id=_chunk_id(source, seq, body), text=body, seq=seq, source=source)
            for seq, body in enumerate(sections)
        ]

    @staticmethod
    def _split_on_headings(text: str) -> list[str]:
        starts = [match.start() for match in _HEADING.finditer(text)]
        if not starts:
            stripped = text.strip()
            return [stripped] if stripped else []
        bounds = [*starts, len(text)]
        sections = (text[bounds[i] : bounds[i + 1]].strip() for i in range(len(starts)))
        return [section for section in sections if section]


def _chunk_id(source: str, seq: int, text: str) -> str:
    """A deterministic, content-addressed chunk id (mirrors the default)."""
    payload = f"{source}|{seq}|{text[:_ID_TEXT_PREFIX]}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
```

The single most important detail here is the **stable, content-addressed id**.
Ingestion writes every node with `MERGE`, so re-ingesting the same document must
produce the same chunk ids — otherwise each run creates *new* chunk nodes and
the graph fills with duplicates. Derive the id from the content (and `source` +
`seq`), never from a counter that resets or anything random.

::: warning
A chunker that emits very large sections can hand text to the embedder that
exceeds the embedding model's token limit. The default `BlockChunker`
respects `chunk_size` for exactly this reason. If your strategy can produce big
chunks, cap their size or split oversized sections further.
:::

### A chunker that uses the structure

A chunker with the method `split` gets the whole text of a document, with its headings and
captions. runic then looks for the text of each chunk in the document to find its sections
and pages. If your chunker changes the text, e.g. shortens it, runic may not find the right
place.

Add the method `split_document` to get the [blocks](./api.md#parseddocument-and-block) of the
document instead. runic uses this method if it exists. Name the blocks of each chunk in
`blocks`:

```python
from runic.rag import Chunk, ParsedDocument


class BlockByBlock(HeadingChunker):
    """Make one chunk from each paragraph and each table."""

    def split_document(self, document: ParsedDocument) -> list[Chunk]:
        return [
            Chunk(
                id=_chunk_id(document.source, position, block.full_text),
                text=block.full_text,
                seq=position,
                source=document.source,
                title=document.title,
                headings=block.headings,
                page=block.page,
                kind=block.kind,
                blocks=(position,),
            )
            for position, block in enumerate(document.blocks)
            if block.kind != "heading" and block.full_text
        ]
```

`full_text` is the text of a block with its caption above it. It does not contain
`block.description`, which a model wrote about a picture. If you add this text to a chunk, set
`own_text` to the text without it. runic then takes no facts from the words of the model. A
chunker with only the method `split` never gets the descriptions. The default `BlockChunker`
works the same way. It joins short paragraphs of the same
section and page, and repeats the header of a long table.

---

## Example: a custom synthesizer

`Synthesizer` is the retrieval-side counterpart: it turns the assembled
`RetrievalContext` into a cited `Answer`. This one is *extractive* — it returns
the top source chunks verbatim with citations and never calls an LLM, which
makes it fully deterministic and offline:

```python
from runic.rag import Answer, Citation, RetrievalContext


class ExtractiveSynthesizer:
    """Return the top source chunks verbatim, with citations. No LLM."""

    def __init__(self, *, max_chunks: int = 3) -> None:
        self._max_chunks = max_chunks

    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        chunks = context.chunks[: self._max_chunks]
        text = "\n\n".join(chunk.text for chunk in chunks) or "No relevant context."
        citations = [
            Citation(chunk_id=chunk.id, source=chunk.source, text=chunk.text)
            for chunk in chunks
        ]
        return Answer(text=text, citations=citations, context=context)
```

Two contract points to copy: build `Citation` objects from the chunks you
actually used (that is what makes the answer traceable), and pass the `context`
back on the `Answer` so callers can inspect the evidence.

If your synthesizer *does* call an LLM, remember it runs **outside** the
ingestion cache and rate limiter — those wrap only extraction and embedding. You
are responsible for your own budgeting. Accept the shared `BudgetGuard` and gate
the call the way `HighLevelRetriever` does:

```python
def synthesize(self, query: str, context: RetrievalContext) -> Answer:
    if self._budget is not None:
        self._budget.check()              # raises BudgetExceededError if over cap
    result = self._agent.run_sync(...)    # your LLM call
    if self._budget is not None:
        self._budget.record(llm_calls=1, tokens=estimate_tokens(query))
    ...
```

---

## Example: a reader for a cloud service

A `DocumentReader` turns a file into a [`DocumentLayout`](./api.md#documentlayout-and-layoutitem),
which is a list of items such as a heading or a table. It only says what it found. runic
decides for every reader in the same way what becomes a section, a caption or a table, see
[From a file to blocks](./docling.md#from-a-file-to-blocks). So a new reader needs no change
in the rest of runic.

This example shows the shape of a reader for a service that works with jobs. `client` stands
for the library of the service:

```python
import time
from pathlib import Path
from typing import Any

from runic.rag import DocumentLayout, LayoutItem, ReadingError

_ROLES = {"sectionHeading": "heading", "pageHeader": "page_header"}


class CloudReader:
    """Reads PDF files with a cloud service. Implements DocumentReader."""

    def __init__(self, client: Any, *, model: str = "layout-2") -> None:
        self._client = client
        self._model = model

    @property
    def fingerprint(self) -> str:
        return f"cloud|{self._model}"  # a new model reads the files again

    def supports(self, source: str) -> bool:
        return source.lower().endswith(".pdf")

    def read(self, path: str | Path) -> DocumentLayout:
        try:
            job = self._client.start(Path(path).read_bytes(), model=self._model)
            while not job.done():
                time.sleep(1)
            paragraphs = job.result().paragraphs
        except Exception as error:
            raise ReadingError(path, str(error)) from error
        return DocumentLayout(
            media_type="application/pdf",
            items=[
                LayoutItem(
                    role=_ROLES.get(paragraph.role, "paragraph"),
                    text=paragraph.content,
                    page=paragraph.page,
                )
                for paragraph in paragraphs
            ],
        )
```

Pass it to the default stack or to the constructor:

```python
rag = GraphRAG.with_defaults(settings=settings, reader=CloudReader(client))
```

Keep these rules in mind:

- Return the items in reading order and the complete document. If a page is missing, raise a
  `ReadingError`.
- Leave a field empty if the service does not provide it, and do not guess. runic takes a
  missing heading level from the number of the heading and looks for a missing caption beside
  the table.
- Give positions as shares of the page from 0 to 1, because each service uses its own units.
- Change `fingerprint` when the version or an option changes the result. Never put a key in it.
- Import the library only in your adapter, and keep keys as `SecretStr` in settings of your own.
- runic uses a reader that sends files to a provider only if your application names it. Check
  that your documents may leave your machine.

The neutral items fit other services too. This table shows where the values come from. The
names of the two cloud services are from their documentation, and runic has no adapter for
them:

| Neutral item | Docling | Azure Document Intelligence | Amazon Textract |
| --- | --- | --- | --- |
| `heading` | `SectionHeaderItem` with a level | paragraph role `title` or `sectionHeading`, nested in `sections` | `LAYOUT_TITLE`, `LAYOUT_SECTION_HEADER`, no level found |
| `page_header`, `page_footer` | content layer `furniture` | `pageHeader`, `pageFooter`, `pageNumber` | `LAYOUT_HEADER`, `LAYOUT_FOOTER`, `LAYOUT_PAGE_NUMBER` |
| `header_rows` | `column_header` of a cell | cell kind `columnHeader` | cell type `COLUMN_HEADER` |
| `figure` | `PictureItem`, `caption_text()` | `figures` with `caption` | `LAYOUT_FIGURE`, no caption found |
| File types | PDF, Office, HTML, Markdown, pictures | PDF, Office, HTML, pictures | PDF, pictures |

If your application already has the text with its headings and pages, you do not need a
reader. Pass a [`ParsedDocument`](./api.md#parseddocument-and-block) to `ingest_parsed()`.

---

## Wiring custom ports in

The explicit constructor takes the **whole** set of ports — there is no
partial-override helper. To swap one or two stages, reproduce the
`with_defaults()` wiring and substitute your adapters. The scaffold below mirrors
the production stack exactly, swapping in the two custom ports from above:

```python
from runic.ogm import create_driver
from runic.rag import (
    FulltextRetriever,
    GraphRAG,
    GraphStoreAdapter,
    HighLevelRetriever,
    LocalRetriever,
    Ontology,
    PydanticAIExtractor,
    RagSettings,
    RRFReranker,
    TwoStageResolver,
    VectorRetriever,
)
from runic.rag.concurrency import BudgetGuard
from runic_openai import OpenAIEmbedder

settings = RagSettings(database={"graph": "custom_demo"})
ontology = Ontology.default()

# Build the store once and share it with every retriever.
driver = create_driver("falkordb", **settings.database.connection())
store = GraphStoreAdapter(driver, settings, schema_models=ontology.schema_models())
embedder = OpenAIEmbedder(settings.embedding)

# One budget spans ingestion AND the query path (see below).
budget = BudgetGuard(max_llm_calls=settings.limits.max_llm_calls, max_tokens=settings.limits.max_tokens)

rag = GraphRAG(
    store,
    ontology=ontology,
    chunker=HeadingChunker(),                       # ← custom
    extractor=PydanticAIExtractor(settings),
    embedder=embedder,
    resolver=TwoStageResolver(settings),
    retrievers={
        "vector": VectorRetriever(store, embedder, settings),
        "fulltext": FulltextRetriever(store, settings),
        "local": LocalRetriever(store, embedder, settings),
        "highlevel": HighLevelRetriever(store, settings, budget=budget),
    },
    reranker=RRFReranker(),
    synthesizer=ExtractiveSynthesizer(),            # ← custom
    settings=settings,
    budget=budget,
)
rag.bootstrap_schema()
```

A few things this scaffold makes explicit:

- **Build the store yourself** (`GraphStoreAdapter`, the exported alias of
  `runic.rag.store.GraphStore`) so the retrievers can share the same handle. You
  *could* pass the bare driver as the first argument and let the facade wrap it,
  but then you have no store reference to give the retrievers.
- **Share one `BudgetGuard`** across ingestion and the query path so
  `limits.max_llm_calls` / `limits.max_tokens` cap the whole run rather than each component in
  isolation — exactly what `with_defaults()` does internally.
- Everything you don't customize is the stock adapter, constructed the same way
  `with_defaults()` constructs it.

---

## Ship an adapter as a plugin

A chat model, an embedder or a reader can also live in a package of its own. runic finds it
through an entry point, and users choose it by its name in the settings. `runic-openai`,
`runic-anthropic`, `runic-local` and `runic-docling` work this way.

| Group of the entry point | Setting | Object |
| --- | --- | --- |
| `runic.rag.chat_models` | `llm.provider` | `ChatPlugin` |
| `runic.rag.embedders` | `embedding.provider` | `EmbedderPlugin` |
| `runic.rag.readers` | `reader` | a function `(*, pictures: bool) -> DocumentReader` |

The package also owns the configuration of its adapter. Make it an appkit-commons section with
variables of its own. `injected` returns the section if an application has registered one:

```python
# acme_rag/configuration.py
from appkit_commons.configuration.base import BaseConfig
from pydantic import SecretStr
from pydantic_settings import SettingsConfigDict
from runic.rag.config import environment_field
from runic.rag.core.injection import injected


class AcmeSettings(BaseConfig):
    model_config = SettingsConfigDict(env_prefix="ACME_RAG_", env_file=".env", extra="ignore")

    api_key: SecretStr | None = environment_field("ACME_API_KEY", SecretStr)
    region: str = "eu"


def acme_settings() -> AcmeSettings:
    return injected(AcmeSettings) or AcmeSettings()
```

Describe the plugin in another module:

```python
# acme_rag/plugin.py
from runic.rag import Embedder
from runic.rag.config import EmbeddingSettings
from runic.rag.core.plugins import EmbedderPlugin


def _build(embedding: EmbeddingSettings) -> Embedder:
    from acme_rag.configuration import acme_settings
    from acme_rag.embedder import AcmeEmbedder

    return AcmeEmbedder(embedding.model, embedding.dim, acme_settings())


EMBEDDER = EmbedderPlugin(model="acme-embed-1", dim=768, build=_build)
```

Then name it in `pyproject.toml`:

```toml
[project.entry-points."runic.rag.embedders"]
acme = "acme_rag.plugin:EMBEDDER"
```

After the installation, `RUNIC_RAG_EMBEDDING__PROVIDER=acme` uses it. runic has no list of
providers, so nothing else has to change.

- `model` and `dim` are the defaults. Users change them with `RUNIC_RAG_EMBEDDING__MODEL` and
  `RUNIC_RAG_EMBEDDING__DIM`, as for every provider.
- runic does not know your section. Users set `ACME_RAG_REGION=us`, or put `AcmeSettings` next to
  `RagSettings` in the [configuration of their application](./configuration.md#in-an-appkit-application).
- `environment_field` reads another variable if the field has no value. Use it for the variable
  that the client of your provider knows.
- A `ChatPlugin` works in the same way: `build` gets the `LLMSettings`. Its `output_form` can
  change how the model is asked for a structured answer.
- Read your section inside `build` and not when the module is imported, because the
  application registers it later.
- Import large libraries inside `build`, as above. runic already loads the module when it
  reads the settings.

---

## Custom retrievers and the mode planner

`Retriever` is special because the `RetrievalService` looks retrievers up **by
name** in the `retrievers` dict. The planner only ever runs four keys —
`"vector"`, `"fulltext"`, `"local"`, and `"highlevel"` — and a name it does not
recognise is silently skipped:

- **To replace a strategy**, register your adapter under an existing key. A
  custom retriever wired in as `"vector"` is run wherever the built-in vector
  retriever would have run (hybrid mode and the auto-classifier's hybrid branch).
- **Adding a brand-new key alone does nothing** — no built-in mode references it,
  so it never runs. Hook a new strategy in by registering it under one of the
  four planned keys (or by composing it into one).

The chunks do not come from these retrievers. `RetrievalService` takes them from its
`ChunkSearch`, which `with_defaults` fills with `ChunkRetriever`. If you call the
constructor without `chunk_search`, the chunks of the found entities are used, as before.
With an ontology file, `auto` does not run the four retrievers but follows the planned
relations.

A retriever reads exclusively through the injected `GraphStore` — it never
touches a backend directly. The store gives you `vector_search` and
`fulltext_search` (returning `ScoredKey`s with normalised `[0, 1]` scores),
`get_entities` to hydrate them, `expand` to walk the neighbourhood, and
`chunks_for_entities` to attach provenance. Build a `RetrievalContext` from those
and return it; the reranker fuses your context with the others by **rank**, so
exact score magnitudes matter less than their order — but keep scores normalised
so a swapped-in reranker still behaves.

---

## Replacing the graph store

`GraphStore` and `Writer` are the only **backend-aware** ports — they hide the
dialect differences between FalkorDB, Neo4j, and the other drivers. You almost
never need to reimplement them: the store is *already* swappable by changing
`RUNIC_RAG_DATABASE__BACKEND` or passing a different driver, which gives you all five
supported backends for free. See [configuration](./configuration.md#switching-backends).

Reimplement `GraphStore` only to target persistence the OGM does not cover. If
you do, honour these contracts so the ingestion pipeline keeps working:

- **`writer()` is a unit of work.** It returns a context manager yielding a
  `Writer`. Every `add_chunk` / `upsert_entity` / `relate` / `mention` stages a
  change; commit them when the context exits cleanly and roll back on exception.
  Ingestion wraps a whole document in one writer.
- **Store who states a description.** `upsert_entity` and `relate` get the `source` of the
  document. Without it, a description from an [old version](./versions.md) can reach an
  answer.
- **Know the documents.** Old versions are left out only if the store also implements
  `DocumentStore`, and [relations between documents](./versions.md#state-other-relations) only
  work if the writer implements `DocumentWriter`. Without `DocumentStore`, every question uses
  all documents, and `as_of`, `include_outdated`, `include_related`, `replaces=` and
  `relations=` raise a `ConfigError`.
- **Know the structure.** `chunks_around` of `ChunkStore` gets `chapter=True` or `document=True`
  if a question [widens its hits](./retrieval.md#show-the-text-around-a-hit). The setting
  `retrieval.context_references` needs a store that implements `ReferenceStore`.
- **Writes are idempotent.** Re-ingesting the same content must not duplicate
  nodes or edges — implement upserts as `MERGE`-equivalent operations keyed on
  the canonical key / id.
- **Honour the score conventions.** `vector_search` and `fulltext_search` return
  normalised `[0, 1]` similarity; `get_entities` may hydrate with a placeholder
  score that retrievers overlay with the real seed score.
- **`bootstrap_schema()` is idempotent** and must size the vector index to the
  real `embedding.dim`.
- **Quote the `label` and `prop` you are handed.** Both are interpolated into
  Cypher, so a graph whose embedding property is called `count` — or whose label
  is `Match` — must still work. The built-in store backtick-quotes them for
  identifier positions and passes them through
  `runic.cypher.escape_string()` where a procedure takes them as a string
  literal. Apache AGE reads an unquoted `n.count` as the aggregate function and
  rejects the whole statement.

---

## What to keep in mind

The checklist that separates a drop-in port from a subtly-broken one:

- **Honour the contract, not just the signature.** Matching the method shape is
  necessary but not sufficient. Reproduce the *behaviour*: `Chunker` returns
  chunks in reading order; `Embedder.embed_batch` returns vectors in the **same
  order** as its input; retrieval scores are normalised `[0, 1]`.
- **Keep ids deterministic.** Content-address chunk ids and canonical keys so the
  idempotent `MERGE` writes never duplicate on re-ingest. Random or sequential
  ids defeat the cache and the dedup.
- **Match the embedder dimension.** A custom `Embedder` must return vectors whose
  length equals `settings.embedding.dim`, and its `dimension` property must agree
  — the vector index is sized to that number at bootstrap. A mismatch surfaces as
  a vector error at query time.
- **Mind the cross-cutting concerns.** The services wrap extraction and embedding
  with the cache, rate limiter, and `BudgetGuard`. A port that makes its own
  LLM/network calls (a custom synthesizer or an LLM-driven retriever) runs
  *outside* that machinery — budget and rate-limit it yourself, sharing the
  injected `BudgetGuard`.
- **Make the extractor thread-safe.** Extraction runs concurrently across chunks
  in a thread pool (`parallel_map`), so `Extractor.extract` must hold no shared
  mutable state. The other stages run single-threaded.
- **Depend on the narrowest port (ISP).** Ask only for what you use. The
  `FulltextRetriever` takes no embedder; the resolver depends on the slim
  `VectorSearcher` slice of the store, not the whole surface. Narrow ports are
  easier to fake and harder to misuse.
- **Leave out old versions in a chunk search.** `ChunkSearch.retrieve` gets `without`, the
  sources of the documents that a question must not use. Remove them before you take the
  best `top_k`, or a question gets too few chunks. A `Retriever` does not get them. runic
  asks it for twice as many hits and removes what only these documents state.
- **Let the extractor say why it fails.** Raise an `ExtractionError` with the reason if it
  cannot read one chunk. runic then stores the document without the facts of this chunk
  and [reports it](./ingestion.md#if-the-model-fails). Raise a `BudgetExceededError` if no
  more calls are possible, and a `ConfigError` if a person must change a setting. Every
  other error stops the ingestion, and nothing is stored. Try temporary errors again in
  your extractor, because runic calls it only once for each chunk.
- **Raise typed errors.** Surface failures as `RagError` (or `ConfigError` /
  `BudgetExceededError`) and wrap provider exceptions —
  `raise RagError(...) from exc` — the way the built-in adapters do. Don't
  swallow errors into empty results.
- **Keep backend knowledge in the store.** Only `GraphStore` / `Writer` know
  dialects. Every other port reaches the graph *through* the injected store.
- **Match house style.** Type-annotate every method, default logs to
  `logger.debug`, and never use f-strings in logger calls — your adapter should
  read like the ones it sits beside.

---

## Testing custom ports

Because ports are protocols, a custom adapter is unit-testable in isolation and
you can fake the rest of the pipeline. Test the port directly against its
contract, and use the fakes in `tests/runic/rag/fakes.py` to exercise it inside
the services without a live backend or network.

```python
from runic.rag import Chunk
from runic.rag.ports import Chunker


def test_heading_chunker_is_a_chunker_and_is_stable():
    chunker = HeadingChunker()
    assert isinstance(chunker, Chunker)  # structural sanity check

    text = "# A\nalpha\n\n## B\nbeta"
    first = chunker.split(text, source="doc")
    second = chunker.split(text, source="doc")

    assert [c.text for c in first] == ["# A\nalpha", "## B\nbeta"]
    assert all(isinstance(c, Chunk) for c in first)
    # Deterministic ids → idempotent re-ingest.
    assert [c.id for c in first] == [c.id for c in second]
```

::: info
`isinstance(obj, SomePort)` only checks that the methods *exist* — it does not
verify their signatures or behaviour. Treat it as a smoke test; the real
guarantee comes from asserting the contract, as above.
:::

---

## Next steps

::: info See also

- [API Reference](./api.md#ports) — every port's exact signature and the value objects they exchange.
- [Reading documents](./docling.md) — what the default reader finds in a file, and its settings.
- [Ingesting documents](./ingestion.md) — how the chunker, extractor, embedder, and resolver compose at ingest time.
- [Retrieval & answers](./retrieval.md) — how the retrievers, reranker, and synthesizer compose at query time.
- [Configuration & deployment](./configuration.md) — swapping providers and backends without writing a port at all.

:::

## Communities

`CommunityDetector.detect(edges, *, max_size)` gets one `(key, key, weight)` tuple for
each pair of related entities and returns `Cluster`s with `members`, `level` and the
position of their `parent`. `CommunitySummarizer.summarize(facts)` returns a
`CommunitySummary`. Give it a `fingerprint` that changes when its answers would, because
the cache uses it. The facts hold text from documents, so treat it as data in a prompt.

```python
from runic.rag import CommunityFacts, CommunitySummary, GraphRAG


class FirstNames:
    fingerprint = "first-names|1"

    def summarize(self, facts: CommunityFacts) -> CommunitySummary:
        names = ", ".join(line.split(" (")[0] for line in facts.entities)
        return CommunitySummary(title=names, summary=names)


rag = GraphRAG.with_defaults(summarizer=FirstNames())
```
