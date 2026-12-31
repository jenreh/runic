# Retrieval & answers

Once the graph is built, `runic.rag` answers questions by retrieving evidence
from it and synthesizing a cited answer. You call one method — `query()` — and
pick a *mode* that decides how widely the retriever fans out. Every answer comes
back as an `Answer` object carrying the synthesized text, the citations that
ground it, and the full retrieval context.

This page explains the retrieval modes, how `hybrid` fuses several
strategies with Reciprocal Rank Fusion, the shape of the `Answer` object, and how
to pick a mode and tune it. For how the graph is populated in the first place,
see [ingestion](./ingestion.md); for the underlying ideas, see
[concepts](./concepts.md).

```python
from runic.rag import GraphRAG, RagSettings

rag = GraphRAG.with_defaults(settings=RagSettings())
answer = rag.query("Who founded Helios Energy?")
print(answer.text)
```

`query()` takes the question and an optional `mode` keyword:

```text
rag.query(
    q, *, mode="auto", only=None, as_of=None, include_outdated=False, include_related=False,
    widen=None,
)
# mode in {"auto", "local", "hybrid", "chunks", "list", "global"}
```

`rag.retrieve()` takes the same arguments and returns only the context, without
asking the model for an answer.

::: info
Any other mode raises `ValueError`. The mode `list` needs an
[ontology file](./ontology-file.md) and raises `ConfigError` without one.
:::

---

## Chunks in every mode

Every mode searches the chunks directly, by meaning and by words, and joins both
results. These chunks are the text that the model reads. The graph then adds what
stands around them:

1. **Neighbours.** The best three hits are shown together with the chunk before and
   the chunk after them. You can also show [more of the document](#show-the-text-around-a-hit).
2. **Facts.** The relations that were read in the found chunks are added.
3. **Place.** Each chunk is shown with its document, its section and its page.

If a question names no document, every document gets its best chunk first. So a
question about all documents does not only find one of them.

The mode decides which entities and relations are added to that.

| Variable | Meaning | Default |
| --- | --- | --- |
| `retrieval.top_chunks` | Chunks for the model. | `20` |
| `retrieval.chunks_per_document` | Chunks that every document gets first if the question names none. `0` turns it off. | `1` |
| `retrieval.context_hits` | How many of the best hits are shown with the text around them. | `3` |
| `retrieval.context_before`, `retrieval.context_after` | Chunks before and after such a hit. | `1`, `1` |
| `retrieval.context_page`, `retrieval.context_section` | Show the whole page or section of such a hit. | `false` |
| `retrieval.widen` | How far such a hit is widened: `none`, `section`, `chapter` or `document`. | `none` |
| `retrieval.context_references` | Also show what such a hit refers to. | `false` |
| `retrieval.context_max_chars` | Characters of all chunks for the model. `0` means unlimited. | `120000` |
| `retrieval.max_facts` | Relations for the model. | `60` |

### Show the text around a hit

A chunk is often too short to answer a question. With `widen`, the model also reads the section,
the chapter or the whole document of the best hits:

```python
rag.query("How is the oil changed?", widen="chapter")
```

Each step has everything of the one before. The first one adds to the neighbours:

| Step | What the model reads |
| --- | --- |
| `none` | the hit and its neighbours |
| `section` | also all chunks under the same heading |
| `chapter` | also all chunks of the chapter |
| `document` | also all chunks of the document |

A chapter is a heading of the first level with everything below it. If the whole document has
one heading at the top, as in most Markdown files, the headings below it are the chapters. If a
document has no headings, only `document` adds something.

`widen` works for the best hits, whose number is in `retrieval.context_hits`. Without the
argument, the setting `retrieval.widen` counts.

The chunks around one hit are in reading order, and no chunk is shown twice. All of them together
have at most `retrieval.context_max_chars` characters. runic adds the hits first, then their
neighbours, the targets of their references and the wider steps, and in each step the closest
chunks first. It stops at the first chunk that does not fit, and never cuts one.

A text can refer to another part, e.g. "see section 4.2" or "Table 3". runic stores this as an
edge `CROSS_REFERENCES` if exactly one part fits, and otherwise names the case in
`report.left_out`. With `retrieval.context_references`, the model also reads this part. For a
[reference to another document](./versions.md#references-that-runic-finds-in-the-text), it reads
the first chunk. A question with `only=` stays in the documents that it found, and a document that
is not valid is never added.

### Search only in some documents

`only` keeps the chunks whose fields have exactly these values. You can use `source`, the
[values that every document can have](./versions.md#values-without-an-ontology-file), e.g.
`product`, and every metadata field of the [ontology file](./ontology-file.md#metadata)
that applies to chunks:

```python
rag.query("How often is the guard checked?", only={"source": "manual.pdf"})
```

With `include_related=True`, the question also covers what belongs to this document, e.g. the
annexes of a contract. See
[Ask about a document and what belongs to it](./versions.md#ask-about-a-document-and-what-belongs-to-it).

An entity can belong to several documents. So with a filter, runic does not search for
entities, and every relation comes from one of the found chunks.

### Old versions are left out

A question uses only the documents that are valid today. `as_of` asks about another day, and
`include_outdated=True` uses all documents. See
[Ask about old versions](./versions.md#ask-about-old-versions).

---

## The modes

Each mode adds different entities and relations to the chunks. They trade precision
and cost against recall, in increasing breadth.

![Every mode searches the chunks; local, hybrid and list add different things, auto chooses](../public/diagrams/rag-modes.svg)

**`chunks`** adds nothing else. It needs no model call before the answer, so it is
the cheapest mode and fits simple questions.

**`local`** runs a single neighbourhood walk. It embeds the query, seeds a KNN
vector search over the `Entity` index, then expands the entity neighbourhood up
to `retrieval.max_hops` — pulling in neighbour entities, the relations traversed between
them, and the chunks for the whole set. It is precise and cheap (one embedding,
no extra LLM call), but recall is limited to whatever the nearest entities
happen to mention.

**`hybrid`** fans out across three complementary strategies and fuses them with
Reciprocal Rank Fusion (RRF):

- **vector** — semantic similarity over entity embeddings (finds related material).
- **fulltext** — exact lexical / keyword matches (finds the precise term a vector walk ranks lower).
- **highlevel** — an LLM extracts theme keywords from the question, then expands a thematic subgraph around the entities they match.

Because an item ranked highly by *any* of the three bubbles up in the fused
result, hybrid recovers lexical and thematic evidence a pure-vector walk misses —
higher recall, at the cost of one extra LLM call for the keyword step.

**`auto`** is the default. A light, dependency-free heuristic inspects the query
and routes it to `local` for short, entity-pointed questions or to `hybrid` for
broader, thematic ones — so you only pay for hybrid's breadth when the question
needs it. The rule is:

> A query is treated as **local** when it has **8 tokens or fewer AND contains no
> broad-cue word**. Otherwise it is treated as **hybrid**.

The broad-cue words (matched case-insensitively, with trailing `?`, `.`, or `,`
stripped) are:

```text
all, across, compare, overall, themes, trends,
summarize, summary, relationship, relationships, everything
```

So `"Who founded Helios Energy?"` (four tokens, no cue) routes to `local`, while
`"Compare the SOLARK-9000 with the overall storage market."` routes to `hybrid`
on the cue word `compare`.

If you turn the extraction off with `RUNIC_RAG_EXTRACTOR__ENABLED=false`, `auto` only searches the
chunks and does not ask a model to plan the question.

| Mode | Retrievers | Best for | Cost |
| --- | --- | --- | --- |
| `local` | neighbourhood walk | focused, entity-pointed questions | cheapest |
| `hybrid` | vector + fulltext + highlevel, RRF-fused | broad, relational, thematic questions | +1 LLM call |
| `auto` | `local` or `hybrid` per the heuristic | mixed workloads (the default) | varies |
| `chunks` | none, only the chunk search | simple questions about the text | cheapest |
| `list` | all things of the chosen types | complete lists and counts, with an ontology file | several LLM calls |
| `global` | summaries of [communities](./communities.md) | questions about a whole collection | a build before the questions |

`auto` never chooses `global`, so you pass it yourself.

### `auto` and `list` with an ontology file

With an [ontology file](./ontology-file.md), `auto` does not use the heuristic. The
model first says whether the question asks for a fact, a list or a count, and which
relations fit. runic then follows only these relations from the things that the
question names, and the relations that fit the question best come first. The model also
gives search words in the languages of the documents, and the chunks are searched with
these words too. A list or a count is answered from the graph, see
[Questions](./ontology-file.md#questions). `mode="list"` always does the latter.

If the model finds no valid plan or nothing in the graph fits, the chunks answer the
question. Set `RUNIC_RAG_RETRIEVAL__PLAN_QUESTIONS=false` to use the heuristic again.

---

## How hybrid fuses results (RRF)

In `hybrid` mode each of the three retrievers returns its own ranked context.
The default `RRFReranker` fuses them with Reciprocal Rank Fusion: every item's
fused score is the sum of `1 / (k0 + rank + 1)` over each context it appears in,
where *rank* is its position in that context and `k0` is a constant (60 by
default). Entities are fused by `canonical_key`, chunks by `id`, and relations
are unioned by identity. The merged context is then sorted by descending fused
score and trimmed to `retrieval.top_k`.

The practical effect: an item that any single retriever ranks highly rises in the
fused list, and an item that several retrievers agree on rises further. That is
how hybrid recovers a lexical match (a precise product code) or a thematic hit
(a topic keyword) that a vector-only walk would have ranked too low to surface.
RRF is deterministic and needs no model, which is why it is wired by default.

::: info
`CrossEncoderReranker` from `runic_local` (package `runic-local`) re-scores each
`(query, text)` pair with a sentence-transformers model. It is **not** wired by
`with_defaults` — see [configuration](./configuration.md) to swap it in. The RRF
idea is covered in [concepts](./concepts.md).
:::

---

## Running each mode

The clearest way to see the modes diverge is to run the same query through all
three and inspect the retrieved context. The fused `score` on each hit is exposed,
so you can watch RRF reorder and widen the results. Always guard `context` for
`None` before reading it.

```python
from runic.rag import GraphRAG, RagSettings

rag = GraphRAG.with_defaults(settings=RagSettings())

query = "Compare the SOLARK-9000 product with the overall energy storage market."

for mode in ("local", "hybrid", "auto"):
    answer = rag.query(query, mode=mode)
    context = answer.context
    if context is None:
        print(f"{mode}: (no retrieval context)")
        continue

    print(f"\n--- mode={mode!r} ---")
    for entity in context.entities:
        print(f"  entity: {entity.name} ({entity.type})  score={entity.score:.5f}")
    for chunk in context.chunks:
        snippet = chunk.text.replace("\n", " ").strip()[:72]
        print(f"  chunk:  [{chunk.source}] score={chunk.score:.5f}  {snippet}")
    print(f"  answer: {answer.text}")
```

For this broad query, `hybrid` typically surfaces at least as many entities and
chunks as `local`, and `auto` matches `hybrid` because the cue word `compare`
trips the heuristic. Swap in a short, entity-pointed query such as
`"Who founded Helios Energy?"` and `auto` instead matches `local`, staying cheap.

The full, runnable side-by-side comparison lives in
[`examples/rag/05_hybrid_retrieval.py`](https://github.com/jenreh/runic/blob/main/examples/rag/05_hybrid_retrieval.py).

---

## The Answer object

`query()` returns a frozen `Answer`:

```python
answer = rag.query("How is Ada Lovelace connected to the Analytical Engine?")

print(answer.text)              # str — the synthesized, grounded answer
for citation in answer.citations:
    print(citation.source, citation.chunk_id)
    print(citation.text)        # the exact source chunk text backing the answer

context = answer.context        # RetrievalContext | None
```

`Answer` has five fields:

- `text: str` — the synthesized answer.
- `citations: list[Citation]` — the source chunks that support the answer. Each
  `Citation` carries `chunk_id`, `source`, `text`, and `document`, which is the title with
  the version.
- `context: RetrievalContext | None` — the evidence retrieval assembled. May be
  `None`, so guard it.
- `items: list[ListItem] | None` — the entries of a complete list, each with `name`,
  `values`, `documents` and `quote`. It is `None` for all other answers.
- `doubtful: list[ListItem]` — entries that were found for the list but probably do not
  belong there.

The `RetrievalContext` holds the fused evidence behind the answer:

- `entities: list[EntityHit]` — each with `canonical_key`, `name`, `type`,
  `description`, `score`, and `attributes`.
- `chunks: list[ChunkHit]` — each with `id`, `text`, `source`, `score`, and its place:
  `seq`, `title`, `section`, and `page`.
- `relations: list[RelationHit]` — each with `source_key`, `target_key`,
  `rel_type`, `description`, the names and types of both ends, and `documents`.
- `documents: list[StoredDocument]` — the documents behind the chunks and relations, each
  with `name`, `valid`, `replaced_by`, and `links`, which says what it is for other documents.

### Grounding with citations

Use `citations` to verify or display *where* an answer came from. Each citation
points at a real source chunk, so you can show provenance to the user or check
that a claim is backed by ingested text rather than invented. Because chunks keep
their `source` tag through ingestion, citations for a cross-document answer span
multiple sources:

```python
answer = rag.query(
    "How is Ada Lovelace connected to the Analytical Engine and Alan Turing?",
    mode="hybrid",
)
print(answer.text)

sources_seen: set[str] = set()
for citation in answer.citations:
    sources_seen.add(citation.source)
    snippet = citation.text.replace("\n", " ").strip()[:80]
    print(f"  - [{citation.source}] {snippet}")
print(f"distinct sources cited: {len(sources_seen)}")
```

You can also walk `context.relations` to show how the entities are linked in the
graph:

```python
context = answer.context
if context is not None:
    for relation in context.relations:
        print(f"{relation.source_key} -[{relation.rel_type}]-> {relation.target_key}")
```

::: info
Full field tables for `Answer`, `Citation`, `RetrievalContext`, `EntityHit`,
`ChunkHit`, and `RelationHit` live in the [API reference](./api.md).
:::

---

## Choosing a mode and tuning

Pick the mode to match the question:

- **Short, entity-pointed questions** ("Who founded X?", "When was Y released?")
  → `local`. The answer lives in one entity's neighbourhood, so the cheap walk is
  enough.
- **Broad, relational, or thematic questions** ("Compare A and B", "What are the
  trends across these documents?") → `hybrid`. You need recall across the whole
  graph, and the fulltext + theme strategies pull in evidence a vector walk
  misses.
- **Mixed workloads** → leave it on `auto` and let the heuristic decide
  per-query. Reach for an explicit mode only when you want to force the cheaper or
  the broader path.

Two more settings shape the entities and relations:

| Variable | Meaning | Default |
| --- | --- | --- |
| `retrieval.top_k` | How many entities each retriever returns and how many survive the fuse. Without an ontology file it is also the number of chunks. Higher widens recall but admits weaker hits, lowering precision. | `10` |
| `retrieval.max_hops` | How far `local` and the thematic walk expand the entity neighbourhood. Higher reaches more related entities and relations (more recall) but pulls in more loosely-connected noise. | `2` |

Raising `retrieval.top_k` broadens what reaches synthesis; raising `retrieval.max_hops` deepens the
neighbourhood each seed explores. Both trade recall for precision, so tune them
against your own questions rather than guessing. Defer the actual defaults and how
to override them to [configuration](./configuration.md), and measure the trade-off
empirically with [evaluation](./evaluation.md).

---

## Next steps

::: info See also

- [Ingesting documents](./ingestion.md) — how the graph retrieval reads from is built.
- [Versions of documents](./versions.md) — ask about old versions and earlier days.
- [Designing & optimizing ontologies](./ontologies.md) — shape the entity vocabulary so retrieval has the right targets.
- [Evaluating quality](./evaluation.md) — measure faithfulness, recall, and precision to tune `retrieval.top_k` / `retrieval.max_hops`.
- [Configuration & deployment](./configuration.md) — set retrieval knobs, swap the reranker, and choose a backend.
- [API Reference](./api.md) — full field tables for `Answer`, `Citation`, and `RetrievalContext`.
- [`examples/rag/05_hybrid_retrieval.py`](https://github.com/jenreh/runic/blob/main/examples/rag/05_hybrid_retrieval.py) — the runnable local vs hybrid vs auto comparison.
:::
