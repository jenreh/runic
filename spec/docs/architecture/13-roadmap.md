---
title: Roadmap
sources:
  - spec/14-rag-document-structure-concept.md
  - spec/15-rag-document-structure-implementation-plan.md
---

# Roadmap: automatic document structure

> [!IMPORTANT]
> Phases 1 to 10 are on the branch but not released. The evaluation and release of phase 11 and all of phase 12 are open. The plan file holds the current state.

The concept was approved on 2026-12-29 (`spec/14-rag-document-structure-concept.md`). The goal is that the graph holds what the author wrote: sections, paragraphs, tables, figures and the relations between documents.

## Phases

| Phase | Content | State |
| --- | --- | --- |
| 1 | One name, "chunk", for passage and chunk | Committed, not released |
| 2 | `DocumentReader` port and Docling adapter | Committed, not released |
| 3 | Blocks, elements, next links and table headers | Committed, not released |
| 4 | Extraction that survives failed chunks | Committed, not released |
| 5 | Embedding text, metadata and versions | Committed, not released |
| 6 | Annexes and document relations | Committed, not released |
| 7 | References inside and between documents, widening a hit | Committed, not released |
| 8 | Figures and their descriptions | On the branch, not released |
| 9 | Graphs for the prompt | On the branch, not released |
| 10 | Communities and a `global` retrieval mode | On the branch, not released |
| 11 | Evaluation and release, removal of the add-on package | Open |
| 12 | Changes in the Runewright application | Open |

## Target graph model

The committed content layer has documents, sections, elements, pages and chunks, with their reading order. Edges lead from a document to its older version, its contract or another related document, and from a chunk to the part that its text refers to. Communities exist only after `build_communities()`:

```text
ContentDocument -HAS_SECTION-> ContentSection -HAS_SECTION-> ContentSection
ContentSection  -HAS_ELEMENT-> ContentElement   (kind: text, table, figure)
ContentElement  -HAS_CHUNK->   Chunk            (embedding)
Chunk           -MENTIONS->    Entity -[relation]-> Entity

ContentSection -NEXT_SECTION->  ContentSection
ContentElement -NEXT_ELEMENT->  ContentElement
Chunk          -NEXT_CHUNK->    Chunk
Chunk          -CROSS_REFERENCES {quote}-> ContentSection or ContentElement
ContentDocument -RELATED_DOCUMENT {kind}-> ContentDocument   (kind: replaces, annex_of, amends, drops, references or an own one)
EntityCommunity -HAS_SUBCOMMUNITY->    EntityCommunity
EntityCommunity -HAS_COMMUNITY_MEMBER-> Entity
```

The decisions behind these items are [0027](09-decisions/0027-elements-as-nodes.md) to [0032](09-decisions/0032-communities-as-own-step.md).

## Not planned here

Other reader adapters, an administration interface, building ontologies inside runic and applying unconfirmed suggestions are out of scope of the concept.
