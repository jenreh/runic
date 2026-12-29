---
title: Upgrading to 0.9.0
description: Changes in runic 0.9.0 to check when you move from 0.8.0, mostly for Graph-RAG users.
---

# Upgrading to 0.9.0

This page lists what can behave differently when you move from 0.8.0 to 0.9.0. The
changes only affect `runic.rag`, except the last one.

| If you use | Check |
| --- | --- |
| One `source` for several texts | [Changed text](#a-changed-text-replaces-the-old-one) |
| An existing graph | [New indexes](#new-indexes-and-the-content-layer) and [names with digits](#names-with-digits-stay-apart) |
| Tests or costs that depend on the prompt | [More text in the prompt](#chunks-are-searched-directly) and [the cache](#the-cache-is-filled-again) |
| Code or settings with the word `passage` | [One name for passage and chunk](#after-0110-one-name-for-passage-and-chunk) |
| Two model classes with the same labels | [The class of a loaded node](#the-class-of-a-loaded-node) |

## After 0.11.0: one name for passage and chunk

A passage and a chunk were the same thing with two names. Now it is always a chunk. The
labels and relations in the graph do not change, because they already used this name.

| Before | Now |
| --- | --- |
| mode `passages` | `chunks` |
| `RUNIC_RAG_TOP_PASSAGES`, `top_passages` | `RUNIC_RAG_TOP_CHUNKS`, `top_chunks` |
| `RUNIC_RAG_PASSAGES_PER_DOCUMENT`, `passages_per_document` | `RUNIC_RAG_CHUNKS_PER_DOCUMENT`, `chunks_per_document` |
| `PassageSearch`, `PassageRetriever` | `ChunkSearch`, `ChunkRetriever` |
| `PassageStore`, `PASSAGE_FILTERS` | `ChunkStore`, `CHUNK_FILTERS` |
| argument `passages=` of `GraphRAG`, `RetrievalService` and `ListService` | `chunk_search=` |
| `get_passages`, `passages_around`, `passages_by_words`, `passages_by_vector`, `facts_of_passages` | `get_chunks`, `chunks_around`, `chunks_by_words`, `chunks_by_vector`, `facts_of_chunks` |
| argument `passages` of `QuestionReader.missing` | `chunks` |
| relation `passages` on entities, documents, sections and pages | `chunks` |
| modules `runic.rag.passages`, `runic.rag.adapters.passages` | `runic.rag.chunks`, `runic.rag.adapters.chunks` |

- If an old setting is still there, runic stops with a message that names the new one.
- The keys of `find_gaps()` say "chunk" too, e.g. `chunks without a document`.
- An ontology file may still say `applies_to: [passage]`. An attribute in the file cannot
  have the name `chunks` any more.
- The prompts for the model use the new word. So the next ingestion with an ontology file
  asks the model again, also for texts that were cached, and replaces the stored
  documents.
- Run `python -m runic.rag generate` again for a generated package, because `--check`
  reports it as outdated.

## After 0.9.1: another PDF reader

The `graphrag` extra no longer installs PyMuPDF, which is licensed under the AGPL.
runic now reads PDF files with pypdfium2.

- If your own code imports `pymupdf` or `fitz`, add the dependency yourself.
- To keep PyMuPDF as the reader, install `runic-py[graphrag-openai,graphrag-pymupdf]` and set
  `RUNIC_RAG_PDF_BACKEND=pymupdf`.
- The two libraries do not return exactly the same text. If you ingest a PDF again with
  pypdfium2, runic sees a changed text, replaces the old chunks and asks the model
  again.

## After 0.9.1: the OpenAI package has its own extra

The `graphrag` extra no longer installs the OpenAI client. Install
`runic-py[graphrag-openai]` in its place, also if you use Ollama. `graphrag-anthropic`
no longer installs the OpenAI package.

`runic-rag-docling` no longer picks a provider. Add its `openai` or `anthropic` extra,
for example `runic-rag-docling[local,openai]`.

## After 0.9.1: Claude uses local embeddings

With `RUNIC_RAG_LLM_PROVIDER=anthropic`, runic now creates the embeddings on your own
machine with `BAAI/bge-m3` (1024 dimensions). The first run downloads the model.

Vectors from different models cannot be compared, so ingest your documents again into a
new graph. To keep OpenAI embeddings, install
`runic-py[graphrag-anthropic,graphrag-openai]` and set
`RUNIC_RAG_EMBEDDING_PROVIDER=openai`.

If you set an OpenAI `RUNIC_RAG_EMBEDDING_MODEL` or `RUNIC_RAG_EMBEDDING_DIM` without
the provider, runic now stops with a message that says what to change.

`RUNIC_RAG_EMBEDDING_QUERY_PREFIX` and `RUNIC_RAG_EMBEDDING_DOCUMENT_PREFIX` now also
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
`RUNIC_RAG_CONTEXT_HITS=0` to leave the neighbours out. See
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
