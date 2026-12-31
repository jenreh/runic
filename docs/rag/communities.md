---
title: Communities and graphs
---

# Communities and graphs

Some questions are about a whole collection, e.g. "Which topics do these documents
cover?". No single chunk answers them. For such questions runic groups the things
that have many relations among each other and lets the model summarize each group.
Such a group is a community.

Communities need [entities](./ingestion.md), so they do not work with the extraction
turned off.

## Turn them on

```bash
uv add "runic-rag[communities]"
```

```bash
export RUNIC_RAG_COMMUNITIES__ENABLED=true
python -m runic.rag bootstrap      # creates the index
```

The extra installs `graspologic-native`, which finds the groups without a model.

## Build them

Ingestion never builds communities. Run the build when you have added documents,
e.g. once a night:

```python
report = rag.build_communities(dry_run=True)
print(report.communities, report.model_calls)  # per level, and the most calls

report = rag.build_communities()
```

```bash
python -m runic.rag communities --dry-run
python -m runic.rag communities
```

The build reads only the graph:

1. It takes all entities and relations. Outdated documents are left out. A relation
   weighs as much as the number of chunks that support it.
2. It finds groups and splits a large one into smaller ones, which gives levels.
   Level 0 is the highest. An entity without a relation belongs to no community.
3. The model writes a title and a summary for each community, from the smallest up.
   A large community is summarized from the summaries of its parts.
4. The new communities become visible together. Until then questions use the old ones.
   If two builds overlap, the one that finishes first counts, and the other one logs a
   warning.

If the model cannot summarize a community, runic leaves it out, logs the reason and
counts it in `report.failed_summaries`. The next build asks for it again. If no community
gets a summary, the build raises `ExtractionError` and the old ones stay.

The same graph gives the same communities.

### What it costs

The model is asked once for each community, and each summary is embedded. A dry run
tells you the number before you pay for it. The answers are cached: a second build
asks only about communities whose facts have changed, and a build that stopped, e.g.
because the budget was used up, continues where it was. The
[limits](./configuration.md#cost-budget) of an ingestion apply too.

## Ask about the whole collection

```python
answer = rag.query("Which topics do these documents cover?", mode="global")

for community in answer.context.communities:
    print(community.level, community.title, community.outdated)
for citation in answer.citations:
    print(citation.source, citation.text)  # chunks, never summaries
```

runic searches the summaries by meaning and by words and gives the best
`retrieval.top_communities` to the model, together with some of the chunks behind them.

A summary can mix several documents. So `mode="global"` cannot be used with `only=`,
`as_of=`, `include_outdated` or `include_related`, and raises `ValueError` then.

## When the documents change

- A new document, a correction or a changed relation between documents marks all
  communities as outdated, also if it happens during a build. They are still used, a
  warning is logged, and `community.outdated` is `True`. Build again.
- `remove_document` deletes each community whose summary uses the document. So does
  an ingestion that replaces the text of a document. This also holds while a build runs:
  no summary with the removed text stays, and the build may then keep the old communities
  and log a warning.
- A community that uses a document which is not valid any more is left out.

## Settings

| Setting | Meaning | Default |
| --- | --- | --- |
| `communities.enabled` | Turn communities on. | `false` |
| `communities.max_size` | A community with more entities is split, if it can be. | `10` |
| `communities.min_size` | A smaller community gets no summary. | `3` |
| `retrieval.top_communities` | Communities for the model in the mode `global`. | `10` |

## Show what stands behind an answer

`rag.graphs()` returns two small graphs for a context, so a page can draw them. It
works for every mode and does not need communities.

```python
answer = rag.query("Who repairs the pump?")
stored = answer.context.model_dump_json()  # keep it with the question

# later
graphs = rag.graphs(RetrievalContext.model_validate_json(stored))
for node in graphs.structure.nodes:
    print(node.kind, node.name)
for edge in graphs.ontology.edges:
    print(edge.source, edge.type, edge.target)
```

| Graph | What it holds |
| --- | --- |
| `structure` | The used chunks with their neighbours and referenced parts, the elements, sections and documents above them, and related documents. |
| `ontology` | The entities and relations of the answer, their types and parent types, chunks that support them, and the used communities. |

Both are plain models with `nodes` and `edges`. A chunk of the answer has
`properties["used"]`. If a document was ingested again since, the ids of its old chunks
are in `graphs.missing`. If the extraction was off, `ontology` is empty.

## Use your own parts

`GraphRAG.with_defaults` takes a `detector` (`CommunityDetector`) and a `summarizer`
(`CommunitySummarizer`), see [custom ports](./custom-ports.md).
