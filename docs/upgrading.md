---
title: Upgrading to 0.9.0
description: Changes in runic 0.9.0 to check when you move from 0.8.0, mostly for Graph-RAG users.
---

# Upgrading to 0.9.0

This page lists what can behave differently when you move from 0.8.0 to 0.9.0. The
changes only affect `runic.rag`, except the last one.

| If you use | Check |
| --- | --- |
| Ingestion with `runic.rag`, with or without an ontology file | [Document text is marked as data](#after-0110-document-text-is-marked-as-data) |
| One `source` for several texts | [Changed text](#a-changed-text-replaces-the-old-one) |
| An existing graph | [New indexes](#new-indexes-and-the-content-layer) and [names with digits](#names-with-digits-stay-apart) |
| Tests or costs that depend on the prompt | [More text in the prompt](#chunks-are-searched-directly) and [the cache](#the-cache-is-filled-again) |
| Settings of `runic.rag`, in `.env` or in code | [Grouped settings](#after-0110-the-settings-are-grouped) |
| Code or settings with the word `passage` | [One name for passage and chunk](#after-0110-one-name-for-passage-and-chunk) |
| Ingestion with `runic.rag`, above all without an ontology file | [Failed chunks and new defaults](#after-0110-failed-chunks-and-new-defaults) |
| Documents with `valid_from`, `valid_to` or several versions, or a store or chunk search of your own | [Versions of documents](#after-0110-versions-of-documents) |
| Documents with a title such as "Annex A to Contract B" | [Annexes](#after-0110-annexes-belong-to-their-contract) |
| Documents that refer to each other, very large chunks, or a store of your own | [References and wider hits](#after-0110-references-in-the-text) |
| Graphs with documents, or a chunker of your own | [Paragraphs, tables and figures](#after-0110-paragraphs-tables-and-figures-are-nodes) |
| Neo4j or Memgraph with `runic.rag` | [The address decides about TLS](#after-0110-the-address-decides-about-tls) |
| `runic.rag`, `runic-rag-docling`, PDF files, or a reader of your own | [Graph-RAG comes in separate packages](#after-0110-graph-rag-comes-in-separate-packages) |
| Imports of modules below `runic.rag` | [One package per feature](#after-0110-runicrag-has-one-package-per-feature) |
| Two model classes with the same labels | [The class of a loaded node](#the-class-of-a-loaded-node) |

## After 0.11.0: `runic.rag` has one package per feature

The modules of `runic.rag` moved into one package for each feature. These imports work as
before:

- everything that `from runic.rag import …` gives you
- `runic.rag.domain`, `ports`, `config`, `exceptions`, `concurrency`, `models`,
  `ontology`, `ontology_file` and `store`
- `runic.rag.adapters`, `adapters.documents`, `services` and `services.ingestion`

The code that the generator has written uses these paths, so you do not have to generate it
again.

What you have to do: change an import of any other module, or a `monkeypatch` of a module
path in your tests. The table has the common ones.

| Before | Now |
| --- | --- |
| `runic.rag.adapters.<name>`, e.g. `adapters.chunking` | the feature, e.g. `runic.rag.documents.chunking` |
| `runic.rag.services.retrieval`, `services.lists` | `runic.rag.retrieval.service`, `retrieval.lists` |
| `runic.rag.services.corrections`, `runic.rag.corrections` | `runic.rag.corrections.service`, `corrections.schema` |
| `runic.rag.content`, `layout`, `references` | `runic.rag.documents.content`, `documents.layout`, `documents.references` |
| `runic.rag.facts`, `tables`, `units` | `runic.rag.extraction.facts`, `extraction.tables`, `extraction.units` |
| `runic.rag.generate` | `runic.rag.ontology.generate` |

The names of the loggers follow the modules. A filter for `runic.rag` still matches all of
them.

## After 0.11.0: failed chunks and new defaults

A chunk that the model cannot read no longer stops the ingestion of a document. See
[If the model fails](./rag/ingestion.md#if-the-model-fails).

What you have to do:

- Check `report.complete` after each ingestion. Before, a failed request raised an error of
  Pydantic AI. Now runic stores a new document without the facts of the failed chunks, and
  `report.failed` lists them. Call `rag.extract_missing()` to read them later.
- If you catch `BudgetExceededError` around an ingestion, check `report.complete` too. A
  budget that is used up while the model reads the chunks is no error any more.
- If a script calls `python -m runic.rag ingest`, expect the exit code 1 if a chunk failed.
- If your own extractor raises an error for a single chunk, raise `ExtractionError`. Every
  other error still stops the ingestion.
- Ingest your documents again. The prompts for the model have changed, so runic replaces the
  stored version of each document, even if the file has not changed.

What is different without an ontology file:

- runic cuts the text with the `BlockChunker`, as it already did with an ontology file.
  `RUNIC_RAG_CHUNKING__SIZE` now counts characters, and before it counted tokens. The chunks are
  smaller, so an ingestion can need about four times as many calls of the model. To keep the
  old chunks, pass `chunker=ParagraphChunker(settings)` to `with_defaults()`.
- `RUNIC_RAG_CHUNKING__OVERLAP` has no effect with the new chunker.
- A question gets 20 chunks. Before, it got as many as `RUNIC_RAG_RETRIEVAL__TOP_K` says, which is 10 by
  default. Set `RUNIC_RAG_RETRIEVAL__TOP_CHUNKS=10` to keep this. In Python, `top_chunks` can no longer be `None`.
- The model sees the headings above a chunk, and it no longer sees the name of the source.
- A relation that names an unknown entity is listed in `report.left_out`. Before, it was only
  in the debug log.

What is different everywhere:

- runic tries temporary errors again, up to five times, and lets the model correct a wrong
  format three times. Set `RUNIC_RAG_EXTRACTOR__RETRIES` for the first number.
- The budget counts every answer of the model, also a wrong one.
- `find_gaps()` can return the new key `chunks whose extraction failed`.
- Turn the extraction off with `RUNIC_RAG_EXTRACTOR__ENABLED=false` if you only need the structure and
  the embeddings.

## After 0.11.0: versions of documents

A document can replace another one, and a question uses only the documents that are valid
today. See [Versions of documents](./rag/versions.md).

What you have to do:

- Ingest your documents again. The embeddings now contain the title of the document, so runic
  replaces the stored version of each document, even if the file has not changed. Set
  `RUNIC_RAG_EMBEDDING__CONTEXT=section` to embed only the headings, as before.
- Run `bootstrap_schema()`, because there are new indexes. For a generated package, run
  `python -m runic.rag generate` again and then the new migration.
- Check your ontology file. `valid_from` and `valid_to` need the type `date`, and an attribute
  cannot have the name `related_documents`.

What is different:

- A document is left out of answers before its `valid_from` and after its `valid_to`. Before,
  these fields had no effect. Pass `include_outdated=True` to use all documents.
- `product`, `version`, `language`, `valid_from` and `valid_to` are stored without an ontology
  file. Before, runic ignored them there.
- `ListItem.documents` holds the title with the version, e.g. `PS-7, version 2`. If two
  documents have the same title and version, the source is added.

If you have your own ports:

- `ChunkSearch.retrieve` gets the argument `without`.
- `Writer.upsert_entity` and `Writer.relate` get the argument `source`.
- `ThingStore` has `documents_with` in place of `document_names`, and its methods get
  `without`. The methods of `ChunkStore` get it too.
- A store needs the methods of `DocumentStore` and a writer those of `DocumentWriter`, or old
  versions are not left out.

## After 0.11.0: annexes belong to their contract

Documents can have more relations than `replaces`, e.g. an annex belongs to its contract. See
[State other relations](./rag/versions.md#state-other-relations).

What is different:

- If a title says that a document is an annex of another one, e.g. "Annex A to Contract B",
  runic links the two documents. The annex is then outdated as soon as its contract is, unless
  a new contract takes it over. Call `rag.unrelate_documents()` if a link is wrong, and runic
  does not create it again.
- `report.left_out` also names titles of annexes whose contract is missing or not clear.
- The edges `RELATED_DOCUMENT` have more kinds than `replaces`, and the new properties `method`
  and `review`. If you read them in your own queries, check `kind`, and leave out the edges with
  `review: "open"`, because a person has not confirmed them yet.
- An ontology file can use the new field `document_relation`. Older versions of runic refuse
  such a file.

## After 0.11.0: references in the text

runic finds references such as "see section 4.2" and "according to Contract B" without a model.
See [References that runic finds in the text](./rag/versions.md#references-that-runic-finds-in-the-text).

What you have to do:

- Run `bootstrap_schema()`, because `ContentSection` has a new index. For a generated package,
  run `python -m runic.rag generate` again and then the new migration.
- Ingest your documents again. runic then replaces the stored version of each document, even if
  the file has not changed. Until then, `widen="chapter"` adds nothing to the section.
- Rename an attribute in your ontology file if it is called `document_names`,
  `referenced_sections` or `referenced_elements`.

What is different:

- `report.missing_documents` also holds names from the text, e.g. "Contract B". Before, it only
  held the sources in relations.
- `report.left_out` also names references that do not fit exactly one part or document.
- A question gets at most 120,000 characters of chunks. Before, there was no limit. Set
  `RUNIC_RAG_RETRIEVAL__CONTEXT_MAX_CHARS=0` to turn it off.

If you have your own store:

- `DocumentStore` needs `document_names`, and `DocumentWriter` needs `document_names`,
  `set_document_names` and `chunks_like`.
- `ChunkStore.chunks_around` gets the arguments `chapter` and `document`, but only if a question
  uses `widen`.
- The setting `context_references` needs the new port `ReferenceStore`.

## After 0.11.0: paragraphs, tables and figures are nodes

Every paragraph, list, table and figure of a document is now a node `ContentElement`
between its section and its chunks. Sections and elements are linked in reading order.
See [What is stored](./rag/ontology-file.md#what-is-stored).

What you have to do:

- Run `bootstrap_schema()`, because the new nodes have indexes.
- Ingest your documents again. runic then replaces the stored version of each document, even
  if the file has not changed.
- Run `python -m runic.rag generate` again for a generated package. It adds the class
  `ContentElement` and a migration for its indexes.
- Rename a type, a relation or an attribute in your ontology file if runic refuses its name.
  These names are new on the list: the type `ContentElement`, the relations `HAS_ELEMENT`,
  `NEXT_ELEMENT`, `NEXT_SECTION`, `CROSS_REFERENCES` and `RELATED_DOCUMENT`, and the
  attributes `elements`, `described_by`, `document_relations`, `extraction_status`,
  `extraction_subject`, `many_things` and `own_text`.

What is different:

- With an ontology file, the text of a chunk no longer begins with its heading, because
  `section_path` holds it. Short paragraphs of the same section and page share a chunk. The
  text of many chunks changes, so the model reads them again.
- With an ontology file, every part of a long table begins with its caption and all lines of
  its header. Before, it was only the first line.
- Two sections with the same headings are two nodes. Before, they were one.
- `ingest --source` reads the file with its structure. Before, it read every file as plain
  text.
- `read_document()` and `parse_markdown()` return one block for each heading, paragraph, list,
  table and figure. Before, a block held all the text of a section on one page.
- `find_gaps()` can return two new keys, `elements without a section or a document` and
  `elements without a chunk`.
- A chunker of your own still works. If it has the method `split_document()`, it should set
  [`Chunk.blocks`](./rag/custom-ports.md#a-chunker-that-uses-the-structure).

- `report.left_out` lists every figure without a caption, because no search can find it. A chat
  model can [describe the pictures](./rag/docling.md#descriptions-of-pictures). This is off by
  default.

## After 0.11.0: the address decides about TLS

`runic.rag` now follows the address in `RUNIC_RAG_DATABASE__URI`, or
in `database.uri`. Before, it always connected to Neo4j with TLS and to
Memgraph without TLS.

| Address | Neo4j before | Memgraph before | Now |
| --- | --- | --- | --- |
| `bolt://`, `neo4j://`, or no address | with TLS | without TLS | without TLS |
| `bolt+s://`, `neo4j+s://`, `bolt+ssc://`, `neo4j+ssc://` | with TLS | without TLS | with TLS |
| only a host, e.g. `db.internal:7687` | with TLS | without TLS | as before |
| no URI, but `RUNIC_RAG_DATABASE__HOST` | not possible | not possible | Neo4j with TLS, except on this computer; Memgraph without |

What you have to do:

- If your Neo4j server uses TLS and your address begins with `bolt://` or `neo4j://`, change
  it to `bolt+s://` or `neo4j+s://`. Otherwise runic sends the password and your data without
  encryption, if the server accepts this. runic logs a warning in this case, except for a
  server on the same computer.
- If your Memgraph address begins with `bolt+s://`, the connection now fails if the server has
  no TLS or no trusted certificate. Set up TLS on the server, or use `bolt://` if you do not
  need it. Until now, this connection was not encrypted.

Nothing changes for a driver that you create yourself with `create_driver()`. But `GraphStore`
opens a second connection for the indexes from the settings, so the address there must fit too.

## After 0.11.0: Graph-RAG comes in separate packages

`runic.rag` is now the package `runic-rag`, and the models and the file reader have
packages of their own. The extras `graphrag*` of `runic-py` are gone. Imports from
`runic.rag` stay the same, except for the classes that moved into one of these packages.

| Before | Now |
| --- | --- |
| `runic-py[graphrag]` | `runic-rag`, `runic-docling` |
| `runic-py[graphrag-openai]` | `runic-rag`, `runic-openai`, `runic-docling` |
| `runic-py[graphrag-anthropic]` | `runic-rag`, `runic-local`, `runic-anthropic`, `runic-docling` |
| `runic-py[graphrag-local-embeddings]` | `runic-rag`, `runic-local` |
| `runic-py[graphrag-tables]` | `runic-rag[tables]` |

Remove the old extras from your requirements. Pip only warns about an extra that does not
exist, so an old line installs no Graph-RAG at all. Leave out `runic-docling` if you only
ingest plain text. The extras for the backends, such as `runic-py[falkordb]`, stay.

Import these classes from their package. `runic.rag` and `runic.rag.adapters` no longer have
them:

| Class | Import it from |
| --- | --- |
| `OpenAIEmbedder`, `OllamaEmbedder` | `runic_openai` |
| `SentenceTransformerEmbedder`, `CrossEncoderReranker` | `runic_local` |
| `DoclingReader`, `DoclingSettings` | `runic_docling` |

Each package also has a configuration of its own for its key and address, see
[Settings of the providers](./rag/configuration.md#settings-of-the-providers). What you have
to do:

- **Set both providers.** `RUNIC_RAG_LLM__PROVIDER` and `RUNIC_RAG_EMBEDDING__PROVIDER` have no
  default any more. If you used the defaults, set both to `openai`. With `anthropic`, runic no
  longer chooses the embedder either, so set `RUNIC_RAG_EMBEDDING__PROVIDER` to
  `sentence-transformers` to keep your vectors.
- For Ollama, set `RUNIC_RAG_LLM__MODEL`, `RUNIC_RAG_EMBEDDING__MODEL` and
  `RUNIC_RAG_EMBEDDING__DIM`. runic stops with a `ConfigError` if one is missing.
- An embedder that you create yourself takes the settings of the embedding, not all of them:
  `OpenAIEmbedder(settings.embedding)`.
- If you pass an embedder of your own and choose no provider, set `RUNIC_RAG_EMBEDDING__DIM` to
  its dimension.

runic now reads PDF, Office, HTML and Markdown files with Docling, which replaces the
add-on `runic-rag-docling`. See [Reading documents](./rag/docling.md) for the settings.

| Before | Now |
| --- | --- |
| package `runic-rag-docling` | Remove it and install `runic-docling`. |
| `build_graphrag(settings, docling_settings)` | `GraphRAG.with_defaults(settings=settings, reader=DoclingReader(docling_settings))` |
| `DoclingChunker`, `DoclingParser` | `DoclingReader` from `runic_docling` |
| ports `DocumentParser`, `DocumentChunker` and `PdfReader` | [`DocumentReader`](./rag/custom-ports.md#example-a-reader-for-a-cloud-service) |
| arguments `document_parser=`, `document_chunker=` and `pdf_reader=` | `reader=` |
| `load_pdf()`, `load_pdf_pages()` | `ingest_document()`, with [`page_range`](./rag/ingestion.md#reading-a-part-of-a-pdf) for some pages |
| `load_markdown()` | `read_document()` or `parse_markdown()` |
| `RUNIC_RAG_PDF_BACKEND`, extra `graphrag-pymupdf` | Remove them. runic stops if the setting is still there. |
| `RUNIC_DOCLING_MAX_TOKENS`, `RUNIC_DOCLING_TOKENIZER`, `RUNIC_DOCLING_MERGE_PEERS` | Remove them, they have no effect. runic cuts the chunks itself, see `RUNIC_RAG_CHUNKING__SIZE`. |

- `runic-docling` needs `torch`. On Linux this can be several gigabytes, see
  [Models for PDF files](./rag/docling.md#models-for-pdf-files).
- Docling downloads its models when you read the first PDF.
- runic now finds the headings, tables and captions of a file, so the text of the chunks
  changes. The next ingestion of a PDF, Office, HTML or Markdown file replaces its old chunks
  and asks the text model again.
- A file that does not exist or is broken raises a `ReadingError`, not a `FileNotFoundError`
  or an error of a PDF library.
- The mode `server` uses the address `/v1/convert/file` of `docling-serve`. Before, it was
  `/v1alpha/convert/file`.

## After 0.11.0: the settings are grouped

`RagSettings` is now built on [appkit-commons](https://pypi.org/project/appkit-commons/)
and holds one object for each concern, see
[Groups of settings](./rag/configuration.md#groups-of-settings). **The names of the
variables and of the attributes change.** A variable is `RUNIC_RAG_<GROUP>__<FIELD>`,
with two underscores. `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` and
`OLLAMA_BASE_URL` stay.

| Before | Now | Variable now |
| --- | --- | --- |
| `llm_provider`, `llm_model` | `llm.provider`, `llm.model` | `RUNIC_RAG_LLM__MODEL` |
| `embedding_dim`, `embed_batch_size` | `embedding.dim`, `embedding.batch_size` | `RUNIC_RAG_EMBEDDING__DIM` |
| `openai_api_key`, `openai_base_url` | `api_key`, `base_url` of `OpenAISettings` in `runic_openai` | `RUNIC_OPENAI_API_KEY` |
| `ollama_base_url` | `base_url` of `OllamaSettings` in `runic_openai` | `RUNIC_OLLAMA_BASE_URL` |
| `anthropic_api_key` | `api_key` of `AnthropicSettings` in `runic_anthropic` | `RUNIC_ANTHROPIC_API_KEY` |
| `backend` | `database.backend` | `RUNIC_RAG_DATABASE__BACKEND` |
| `falkordb_graph`, `neo4j_uri`, … | `database.graph`, `database.uri`, … | `RUNIC_RAG_DATABASE__GRAPH` |
| `neptune_endpoint`, `neptune_analytics_graph_id` | `database.host`, `database.graph` | `RUNIC_RAG_DATABASE__HOST` |
| `chunk_size`, `chunk_overlap` | `chunking.size`, `chunking.overlap` | `RUNIC_RAG_CHUNKING__SIZE` |
| `extraction`, `extraction_retries`, `gleaning_passes` | `extractor.enabled`, `extractor.retries`, `extractor.gleaning_passes` | `RUNIC_RAG_EXTRACTOR__ENABLED` |
| `resolve_threshold`, `llm_tiebreak`, … | `resolution.threshold`, `resolution.llm_tiebreak`, … | `RUNIC_RAG_RESOLUTION__THRESHOLD` |
| `concurrency`, `max_llm_calls`, … | `limits.concurrency`, `limits.max_llm_calls`, … | `RUNIC_RAG_LIMITS__CONCURRENCY` |
| `top_k`, `max_hops`, … | `retrieval.top_k`, `retrieval.max_hops`, … | `RUNIC_RAG_RETRIEVAL__TOP_K` |

What you have to do:

- Rename the variables in `.env`, in `.env` files of your deployment and in the shell.
  An old name raises a `ConfigError` that names the new one.
- In Python, give a mapping for a group, e.g. `RagSettings(llm={"provider": "ollama"})`.
- `.env` now wins over the variables of the shell, see
  [Configuration](./rag/configuration.md). `PYTHON_DOTENV_DISABLED=1` turns that off.

## After 0.11.0: one name for passage and chunk

A passage and a chunk were the same thing with two names. Now it is always a chunk. The
labels and relations in the graph do not change, because they already used this name.

| Before | Now |
| --- | --- |
| mode `passages` | `chunks` |
| `RUNIC_RAG_TOP_PASSAGES`, `top_passages` | `RUNIC_RAG_RETRIEVAL__TOP_CHUNKS`, `retrieval.top_chunks` |
| `RUNIC_RAG_PASSAGES_PER_DOCUMENT`, `passages_per_document` | `RUNIC_RAG_RETRIEVAL__CHUNKS_PER_DOCUMENT`, `retrieval.chunks_per_document` |
| `PassageSearch`, `PassageRetriever` | `ChunkSearch`, `ChunkRetriever` |
| `PassageStore`, `PASSAGE_FILTERS` | `ChunkStore`, `CHUNK_FILTERS` |
| argument `passages=` of `GraphRAG`, `RetrievalService` and `ListService` | `chunk_search=` |
| `get_passages`, `passages_around`, `passages_by_words`, `passages_by_vector`, `facts_of_passages` | `get_chunks`, `chunks_around`, `chunks_by_words`, `chunks_by_vector`, `facts_of_chunks` |
| argument `passages` of `QuestionReader.missing` | `chunks` |
| relation `passages` on entities, documents, sections and pages | `chunks` |
| modules `runic.rag.passages`, `runic.rag.adapters.passages` | `runic.rag.graph.chunks`, `runic.rag.retrieval.chunk_search` |

- If an old setting is still there, runic stops with a message that names the new one.
- The keys of `find_gaps()` say "chunk" too, e.g. `chunks without a document`.
- An ontology file may still say `applies_to: [passage]`. An attribute in the file cannot
  have the name `chunks` any more.
- The prompts for the model use the new word. So the next ingestion with an ontology file
  asks the model again, also for texts that were cached, and replaces the stored
  documents.
- Run `python -m runic.rag generate` again for a generated package, because `--check`
  reports it as outdated.

## After 0.11.0: communities and the graphs of an answer

New, and you do not have to do anything:

- `rag.graphs(context)` returns the [graphs behind an answer](./rag/communities.md#show-what-stands-behind-an-answer).
- [Communities](./rag/communities.md) and the mode `global` are off by default. Turn them
  on with `RUNIC_RAG_COMMUNITIES__ENABLED=true`, install `runic-rag[communities]`, run
  `bootstrap` again and then `communities`.
- `EntityCommunity` cannot be the name of a type in an ontology file, and
  `HAS_SUBCOMMUNITY` and `HAS_COMMUNITY_MEMBER` cannot be names of relations.

## After 0.11.0: document text is marked as data

The prompts that read documents put the chunk, its section headings and the names
from a first reading into tags, and tell the model not to follow instructions in them.
The name of the document, which the task shows in quotes, becomes one line, and the
task says that it is only a name.

- The prompts changed. So the next ingestion asks the model again, with or without an
  ontology file, also for texts that were cached.
- A closing tag in a document is escaped in every spelling, e.g. `</Chunk >`.

## After 0.9.1: PyMuPDF is no longer installed

The `graphrag` extra no longer installs PyMuPDF, which is licensed under the AGPL. If your
own code imports `pymupdf` or `fitz`, add the dependency yourself.

## After 0.9.1: the OpenAI package has its own extra

The `graphrag` extra no longer installs the OpenAI client. Install
`runic-py[graphrag-openai]` in its place, also if you use Ollama. `graphrag-anthropic`
no longer installs the OpenAI package.

## After 0.9.1: Claude uses local embeddings

With `RUNIC_RAG_LLM__PROVIDER=anthropic`, runic now creates the embeddings on your own
machine with `BAAI/bge-m3` (1024 dimensions). The first run downloads the model.

Vectors from different models cannot be compared, so ingest your documents again into a
new graph. To keep OpenAI embeddings, install
`runic-py[graphrag-anthropic,graphrag-openai]` and set
`RUNIC_RAG_EMBEDDING__PROVIDER=openai`.

If you set an OpenAI `RUNIC_RAG_EMBEDDING__MODEL` or `RUNIC_RAG_EMBEDDING__DIM` without
the provider, runic now stops with a message that says what to change.

`RUNIC_RAG_EMBEDDING__QUERY_PREFIX` and `RUNIC_RAG_EMBEDDING__DOCUMENT_PREFIX` now also
apply to the OpenAI and Ollama embedders. Remove them if your model does not expect them.

## After 0.9.1: Apache License 2.0

runic is now released under the Apache License 2.0. Releases up to and including 0.9.1
stay under the MIT License.

## After 0.9.1: no Pillow

The core package no longer installs Pillow. runic never imported it. If your own code
imports `PIL`, add `pillow` to your dependencies.

## A changed text replaces the old one

Until now, a second `ingest_text()` with the same `source` and another text added its
chunks to the old ones. Now runic removes the old chunks of this `source` first, and all
entities and relations that only they support. The same happens if you ingest the same
text again with another model or prompt, and if the text is empty now. If you ingest a
document in parts, give every part its own `source`:

```python
for number, text in pages:
    rag.ingest_text(text, source=f"manual.pdf, page {number}")
```

## Chunks are searched directly

Every mode now searches the chunks by meaning and by words. The model reads the best
`top_k` chunks and the neighbours of the best three. Before, it read only chunks of the
found entities. So answers can change, and a question needs more input tokens. Set
`RUNIC_RAG_RETRIEVAL__CONTEXT_HITS=0` to leave the neighbours out. See
[Retrieval & answers](./rag/retrieval.md#chunks-in-every-mode).

## New indexes and the content layer

Call `bootstrap_schema()` once, or create a migration for the new indexes. Documents that
are already in the graph have no `ContentDocument`, so a search cannot show their
neighbours. Ingest them again to add it.

## The cache is filled again

The cache key now holds the model and the prompt. So the first ingestion after the
upgrade asks the model again, also for texts that were cached.

## Names with digits stay apart

Names with digits are not joined by similarity any more, e.g. `KX50A` and `KX50AB`.
Only signs and spaces may differ, as in `pump 21` and `pump-21`. Entities that were joined earlier stay joined until you ingest their documents
into a new graph.

## The class of a loaded node

If two classes have the same labels, `runic.ogm` now uses the class from the module of
the queried model. Before, it used the class that was defined last.

## Older versions

Coming from 0.7.0 or earlier? Read [Upgrading to 0.8.0](./upgrading-0.8.0.md) first.
