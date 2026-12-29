# Automatic document structure in runic, with Docling and an optional ontology

> Status: approved on 2026-12-29, not implemented yet. This concept is also the prompt for the implementation.
> It extends `spec/runic-graph-rag-concept.md` and replaces `spec/runic-graph-rag-docling-concept.md`. The decisions are in ADR-026 to ADR-032 of the first document.

## Context

A search in a graph should do two things. It should find a chunk and widen it step by step up to the whole document, and it should answer exact questions with the help of an ontology. Today runic can widen a hit only to its neighbours, its page or its section.

runic already writes a part of the wanted structure for every document (`runic/rag/content.py`): `ContentDocument`, nested `ContentSection`, `ContentPage`, `Chunk` and `NEXT_CHUNK`. The following is missing:

- Paragraphs, tables and figures are not nodes. The built-in readers find no headings in PDF files and no tables at all. Only the separate add-on `runic-rag-docling` reads this structure, and it loses most of it when it returns finished chunks.
- Sections have no link to the next section. Two sections with the same heading path are merged into one.
- The document title is not in the embedding text. References such as "see section 4.2" are only text.
- Without an ontology file, all metadata is thrown away (`_checked_metadata` in `services/ingestion.py`). An outdated manual can answer.
- Documents have no relations with each other. If a new version has the same source, runic deletes the old one. If it has another source, both versions answer side by side. An annex does not know its contract.
- The same node has two names. The graph says `Chunk`, and the search, the settings and the docs say "passage".
- The extraction of entities and relations is fragile. If the model fails for one chunk, runic does not store the document at all. Without an ontology file, it also drops a relation without a message if one of its entities is missing in the answer.
- runic has no communities. It cannot group entities and summarize the groups, so it answers questions about a whole collection poorly, e.g. "What are the main topics?". The spec planned this as phase 3.

The result should be one structure graph for every document, without any setup. On top of it, runic always builds the entity graph. It uses the ontology that Runewright builds, or generic types such as Person and Organization if the application passes none. A separate step can then build communities from the entities, if the application turns it on. An admin page can later show both graphs for one prompt.

## Decisions

Decided by the user:

- **Docling is required** for `runic.rag`, because it reads documents better than the built-in readers.
- **Docling sits behind an adapter port.** Another service can be added later, e.g. Azure Document Intelligence or Amazon Textract, without a change to the rest of runic.
- **A passage and a chunk are the same.** Both words name the text that the search finds. Only "chunk" stays.
- **Entities and relations are always extracted**, also without an ontology. This replaces the first idea to build only the structure in this case. An application can still turn the extraction off.
- **Documents can have relations.** One document can replace another, and the old one stays available. One document can belong to another, e.g. "Annex A to Contract B". If the text of a document mentions another document, they have at least the relation `references`.
- **A new contract takes over the annexes of the old one**, except those that it replaces or drops.
- **Communities are part of this work.** They are off by default, and building them is a step of its own that can run alone.

Chosen while planning and approved with this concept:

1. **One package.** The code of `runic-rag-docling` moves into `runic.rag`. The old PDF readers and the ports `DocumentParser`, `DocumentChunker` and `PdfReader` go away. The add-on gets one last release that only points to `runic-py`.
2. **Only the extra `graphrag` brings Docling.** People who use runic for models and migrations still install a small package. Everyone who uses `runic.rag` installs torch too, which can take several gigabytes on Linux. This is also true if they use another reader.
3. **This work builds only the Docling adapter.** A second reader exists only in the tests. It behaves like a cloud service and proves that the port does not depend on Docling.
4. **Paragraph and chunk are many to many.** Short paragraphs of one section share a chunk of about 1,200 characters. In the tests with three document sets, 20 chunks of 1,200 characters held the answer to 169 of 181 questions, and 30 chunks of 800 characters held 166.
5. **A model describes pictures only if the application turns it on.** It costs money and can send pictures to a provider. Captions are always searchable.
6. **One way to cut the text.** Without an ontology file, runic cuts a document into chunks of up to 1,200 tokens today. In future it uses about 1,200 characters everywhere, so every document gets the same structure. Without an ontology file, this can mean about four times as many model calls for the extraction.
7. **A document is outdated** only by its dates or by a stated successor. runic never guesses from version numbers, because a wrong guess would hide a valid document. An annex is outdated if no valid contract uses it any more. A document that amends a contract is not taken over by the next version, because that version usually contains the change already.
8. **References to pages** ("see page 12") are not linked in this version, because the printed number often differs from the position in the file.
9. **A build of communities writes all summaries at once.** The spec planned to write them only when a question needs them. With a separate step, the cost is known before it starts, and questions stay fast.
10. **The mode `auto` does not use communities.** The application asks for them with the mode `global`, until the evaluation shows that `auto` can choose well.
11. **The rule for annexes is part of runic, and the words of a contract are part of the ontology.** runic needs the rule without an ontology too, because it only deals with documents. The ontology says which statements in a text mean such a relation, e.g. that "Anlage C entfällt" means `drops`. What a model reads there is only a suggestion until it is confirmed, because a wrong `replaces` or `drops` would hide a valid document.

---

## Task

Extend `runic.rag` so that each ingested document gets a complete structure graph. Docling reads the files, behind a port that other readers can implement. Always extract entities and relations too, with the types of an ontology or with generic ones, and link them to the same chunks. If the model fails for some chunks, runic must still store the document, report the failed chunks and be able to complete them later. Add an optional step that builds communities from the entities. Build on the content layer that exists. Do not replace it.

Implement the phases below, each as its own pull request. The decision records already exist. ADR-026 replaces ADR-019 to ADR-022 of `spec/runic-graph-rag-docling-concept.md`, which made Docling an optional add-on. ADR-032 replaces ADR-013 (library for communities) and the part of ADR-016 about late summaries. Set a record to `Accepted` when its phase is merged.

## Words

| Word | Meaning |
| --- | --- |
| Section | A chapter or subchapter with a heading |
| Element | What the author wrote: a paragraph, a table or a figure |
| Chunk | What the search finds: a text of about 1,200 characters with an embedding. It is made from one or more elements, or from a part of one |
| Reader | The adapter that turns a file into headings, paragraphs, tables and figures |
| Community | A group of entities that have many relations with each other. A large community is split into smaller ones, which gives several levels |

## Target model

```text
ContentDocument -HAS_SECTION-> ContentSection -HAS_SECTION-> ContentSection
ContentSection  -HAS_ELEMENT-> ContentElement (kind: text, table, figure)
ContentElement  -HAS_CHUNK->   Chunk (embedding)
Chunk           -MENTIONS->    Entity -[relation]-> Entity

ContentSection -NEXT_SECTION-> ContentSection   siblings under the same parent
ContentElement -NEXT_ELEMENT-> ContentElement   reading order of the document
Chunk          -NEXT_CHUNK->   Chunk            exists
Chunk -CROSS_REFERENCES {quote}-> ContentSection or ContentElement of the same document

ContentDocument -RELATED_DOCUMENT {kind}-> ContentDocument      kind: replaces, annex_of, amends, drops, references or an own one

EntityCommunity -HAS_SUBCOMMUNITY->     EntityCommunity              (only after a build)
EntityCommunity -HAS_COMMUNITY_MEMBER-> Entity
```

- Each "next" is one edge. "Previous" is the same edge read backwards, as `Chunk.previous` does today.
- Use one label `ContentElement` with a `kind`. Apache AGE stores one label per node, and a user's ontology may have a type "Table".
- An element without a heading above it hangs on the document.
- Keep the direct `HAS_CHUNK` edges from section, page and document. The search and `gaps.py` use them.

## How a file becomes chunks

```text
file -> DocumentReader (adapter) -> DocumentLayout -> layout.py -> ParsedDocument -> BlockChunker -> graph
        Docling, later others       neutral types     shared rules   exists            exists
```

Only the first step knows Docling. Everything after `DocumentLayout` is the same for each reader.

## Requirements

### A. One name: chunk

1. Rename everything that says "passage" to "chunk" in code, tests, docs, examples and messages. The public names are:

   | Today | New |
   | --- | --- |
   | mode `passages` | `chunks` |
   | `top_passages`, `passages_per_document` | `top_chunks`, `chunks_per_document` |
   | `PassageSearch`, `PassageStore`, `PassageRetriever`, `PASSAGE_FILTERS` | `ChunkSearch`, `ChunkStore`, `ChunkRetriever`, `CHUNK_FILTERS` |
   | `get_passages`, `passages_around`, `passages_by_words`, `passages_by_vector`, `facts_of_passages` | the same with `chunks` |
   | argument `passages=` of `GraphRAG` and `RetrievalService` | `chunk_search=` |
   | relation `passages` on the nodes in `models.py` | `chunks` |

2. The names in the graph do not change, because it already says `Chunk`, `HAS_CHUNK` and `NEXT_CHUNK`.
3. An ontology file may say `applies_to: [chunk]` or `applies_to: [passage]`, and both mean the same. Existing files and Runewright write `passage`, so do not break them.
4. `RagSettings` ignores unknown variables. Therefore raise a `ConfigError` with the new name if a removed variable is set, e.g. `RUNIC_RAG_TOP_PASSAGES`.
5. Do this rename in a pull request of its own, without any other change.

### B. The port for readers

6. Add the port `DocumentReader` to `ports.py`:
   - `supports(source) -> bool`
   - `read(path) -> DocumentLayout`. The call returns when the result is complete. An adapter for a service with jobs waits inside this method.
   - `fingerprint: str`, which changes with the version or the options of the reader.
7. Add the neutral types `DocumentLayout` and `LayoutItem` to `domain.py`. No type of Docling may appear in them.
   - The items are in reading order. Each has a role: `title`, `heading`, `paragraph`, `list`, `table`, `figure`, `caption`, `page_header` or `page_footer`.
   - Optional fields are the heading level, the page, the position, the caption, the picture and a description. A reader leaves a field empty if its source does not provide it, and never guesses.
   - A position is given as shares of the page from 0 to 1, from the top left corner, because each service uses its own units.
   - A table holds its cells as rows and the number of header rows.
8. Add a pure module `runic/rag/layout.py` that turns a `DocumentLayout` into the existing `ParsedDocument`. These rules are the same for every reader, so they must not be in the Docling adapter:
   - Leave out running heads, page numbers and the table of contents. Signal words such as "WARNUNG" and whole sentences are not headings. Take these rules from `document_blocks()` in Runewright's `components/runewright-core/src/runewright/reading/docling.py`.
   - If a heading has no level, take it from its number, e.g. "4.2" is level 2. Runewright does this in `_Levels` of the same file.
   - If a table or figure has no caption, use a short line such as "Table 1: Pressures" directly beside it.
9. Choose the reader with `reader=` in `GraphRAG` and `with_defaults`, or with the setting `RUNIC_RAG_READER` (default `docling`). A function `make_reader(name)` with a dictionary creates it, like `make_pdf_reader` does today. If the chosen reader does not support a file type, Docling reads the file.
10. `ingest_document` stores the `DocumentLayout` in the existing `ContentCache`, for every reader. The key is a hash of the file and the `fingerprint`. This saves time with Docling, and money with a paid service.
11. Remove `DocumentParser`, `DocumentChunker`, `PdfReader`, `adapters/pdf.py`, the `load_pdf*` functions, `pdf_backend` and the extra `graphrag-pymupdf`. An application that has its own way to read files can implement `DocumentReader`, or pass a `ParsedDocument` to `ingest_parsed`.
12. Plain text (`ingest_text`, `.txt`) needs no reader. Each paragraph becomes one block. `parse_markdown` keeps its signature and uses the Docling adapter.
13. Add `ReadingError` to `exceptions.py`. Each adapter raises it with the name of the file and the reason, so no error type of a library leaves the adapter.
14. Write one set of tests that every reader must pass, e.g. for reading order, header rows and positions from 0 to 1. Run it with Docling and with a second reader in the tests that returns headings without levels, no captions and no pictures.
15. Describe in `docs/rag/custom-ports.md` how to add a reader:
    - The library goes into its own extra and is imported only in the adapter. Keys are `SecretStr` in the settings of the adapter.
    - A reader that sends files to a provider is used only if the application names it.
    - This table shows that the neutral types fit. I took the names of the two services from their documentation and have not tried them.

    | Neutral | Docling | Azure Document Intelligence | Amazon Textract |
    | --- | --- | --- | --- |
    | heading | `SectionHeaderItem` with a level | paragraph role `title` or `sectionHeading`, nested in `sections` | `LAYOUT_TITLE`, `LAYOUT_SECTION_HEADER`, I found no level |
    | running head | content layer `furniture` | `pageHeader`, `pageFooter`, `pageNumber` | `LAYOUT_HEADER`, `LAYOUT_FOOTER`, `LAYOUT_PAGE_NUMBER` |
    | header row | `column_header` of a cell | cell kind `columnHeader` | cell type `COLUMN_HEADER` |
    | figure | `PictureItem`, `caption_text()` | `figures` with `caption` | `LAYOUT_FIGURE`, I found no caption |
    | file types | PDF, Office, HTML, Markdown, images | PDF, Office, HTML, images | PDF, images |

### C. The Docling adapter

16. Put the adapter into `runic/rag/adapters/readers/`. Move `_converters.py` and `settings.py` there from `packages/runic-rag-docling`. Keep the variables `RUNIC_DOCLING_*` and both modes: `local`, and `server` for a `docling-serve` instance. Remove `max_tokens`, `tokenizer` and `merge_peers`, because runic now cuts the chunks itself.
17. Add `docling>=2.159.2,<3` and `httpx` to the extra `graphrag`. I checked that all published extras resolve together with Docling. It brings OCR and OpenCV, which its table model needs. OCR stays off by default, as in the add-on.
18. Import Docling and torch only when a file is read. `import runic.rag`, a query and `ingest_text` must work without loading them. No module outside `adapters/readers/` may import Docling.
19. The adapter maps a `DoclingDocument` to a `DocumentLayout`:
    - Turn on `HeadingHierarchyOptions(enabled=True)`. Docling then finds the heading levels from bookmarks, numbers and font style. By default all headings of a PDF have level 1.
    - Join the pieces of a formatted paragraph. A paragraph with a bold word arrives in several parts.
    - In Markdown, the alt text of an image arrives as a separate text, so use it as the caption.
    - Convert the position with `to_top_left_origin()` and `normalized()`.
    - Do not load linked images. This is the default of Docling.
    - Offer `page_range` as an option of the adapter.
20. Change the repository itself:
    - Add `typer>=0.30.1,<0.31` to `override-dependencies`. Docling needs a `typer` below 0.28, but `pypress-toolkit` in the dev group needs 0.30.1. Users are not affected.
    - Add `torchvision` beside `torch` in `[tool.uv.sources]`, so that CI on Linux gets the CPU build of both.
    - The audit now covers Docling and its dependencies. Fix or document new findings.
    - After the last release of the add-on, remove its folder, its CI job, its release tasks, its steps in the audit, CodeQL and publish workflows, and its entry in `dependabot.yml`. The rules of the GitHub branch may require the CI job by name, so tell the user to change them.

### D. Blocks and chunks

21. Extend `Block` in `domain.py` with optional fields: `caption`, `header_lines` (how many lines of a table repeat), `bbox`, `description`, `described_by`, and `image` with `image_type`. Exclude `image` from serialization, and never store it in the graph. Existing calls of `Block` must keep working.
22. Add the kinds `heading` and `figure`. A heading block starts a new section, and its `headings` include itself. Thus two sections with the same title stay apart, and a heading without text still gets a node. Documents without heading blocks are grouped by heading path as today.
23. `BlockChunker` joins paragraphs of the same section and page up to `size`. Keep the rule that text up to 1.5 times the size stays whole. Tables and figures get chunks of their own. A chunk never crosses a section or a page.
24. Each part of a table starts with the caption and all header lines. If a table continues on the next page, that part stays a block of its own with its own page, and `layout.py` puts the header in front of it.
25. `Chunk` gets `blocks: tuple[int, ...]` with the positions of its blocks. `build_content` uses it for the section and for the `HAS_CHUNK` edges. For chunkers that only see text, `locate_chunks` finds the first and the last block of each chunk.
26. The heading line is no longer part of the chunk text, because `section_path` holds it. A chunker that only sees text still gets the headings in its input.
27. `ingest_table` writes one `ContentElement` of the kind `table` for each table.
28. `ingest_document` gets an optional `source`. The command `ingest --source` uses it, because today it reads the file as plain text and loses the structure.

### E. Extraction of entities and relations

29. Extract entities and relations from every document by default. With an ontology file, use its types and relations. Without one, use the generic types of `Ontology.default()`. Both work this way today, and `Ontology.from_types()` keeps working too.
30. An application can turn the extraction off with `RUNIC_RAG_EXTRACTION=false`. Then runic writes only the structure and the embeddings, and calls no text model during ingestion. The mode `auto` then only searches the chunks.
31. `BlockChunker` and `top_chunks` = 20 become the default without an ontology file too. `chunk_size` counts characters in `BlockChunker` and tokens in `ParagraphChunker`, and `chunk_overlap` has an effect only in `ParagraphChunker`. Document this.
32. Give the generic extractor the chapter path too. Today it only sees the chunk text, and the headings are no longer part of it (see D). Add the path to its cache key, as for the typed extractor.
33. Handle errors of the model by their kind. Pydantic AI has a class for each of them, e.g. `ModelRateLimitError`.
    - Temporary errors, e.g. a rate limit or a timeout: try again with growing waits, up to `RUNIC_RAG_EXTRACTION_RETRIES` times (default 5).
    - An answer in the wrong format: send the error back to the model, up to three times. The default of Pydantic AI is one.
    - An answer that was cut off because it is too long: read the chunk in two halves.
    - A wrong key or an unknown model: raise a `ConfigError` at once and store nothing, because a person must fix the settings.
    - A used up budget or quota: stop calling the model and treat the remaining chunks as failed.
34. A failed chunk does not stop the others. Store a new document with its structure, its embeddings and everything that was read. Each chunk gets an `extraction_status` with `done`, `failed` or `off`.
35. Never replace a complete version of a document with an incomplete one. If a chunk of a changed document fails, the old version stays, as today. The finished chunks are in the cache, so the next try only reads the failed ones.
36. Make failures visible. `IngestionReport` gets `complete` and a list of the failed chunks with the reason. The log has a warning, and the command `ingest` ends with an error code.
37. The extraction can also run by itself, with `rag.extract_missing()` and the command `extract`. It reads the chunks that are not `done` from the graph, so it needs no source files. It also completes a graph that was built with the extraction turned off. Store on the document what it is about (`extraction_subject`), so that the model gets the same input as during an ingestion.
38. A relation must name two entities of the same answer. If one is missing, the extractor asks the model once more. A relation that still has no entity goes to `left_out` with a reason. Today the generic extraction drops it with a debug message only.
39. Never cache a failed or cut off answer. If the model finds nothing in a whole document, log a warning, because the model may be unable to fill the format.
40. If an ontology is added later, a new ingestion of the same file replaces the generic entities with the typed ones. The version and the rules in `text_hash` already lead to this. Cover it with a test.
41. With an ontology file, corrections, tables, lists and generated packages work as today on top of the new structure. Chunks from `ingest_table` are `done`, because they need no model.

### F. Embedding text

42. Embed the title, the chapter path and the chunk text. Leave out a first heading that equals the title. The stored `text` stays the text of the document. This replaces the comment in `_embedded()` that leaves the title out.
43. Add the setting `embedding_context` with `title_and_section` (default), `section` (today's behavior) and `none`, so the effect can be measured.
44. Put this setting, a version number of the structure, and the kinds, headings and captions of the blocks into `text_hash`. Otherwise a new ingestion of an unchanged file keeps the old graph. Do not put the `fingerprint` in, because a new version of Docling with the same result should change nothing.

### G. Figures

45. Add the port `FigureDescriber` (`describe(image, media_type, caption, headings) -> str`). It is off by default. The adapter uses Pydantic AI with `BinaryContent` and goes through the existing cache, budget and rate limit. Only then does the reader return pictures (`generate_picture_images=True` in Docling).
46. If the reader has already described a picture (`picture.meta.description.text` in Docling), use that text.
47. Mark a description as written by a model, both in the chunk text and in `described_by`. The extractor and the check of quotes only see the caption. Otherwise a fact from a model would look like a fact from the document.
48. A figure without caption and description gets an element but no chunk, and the report lists it in `left_out`.

### H. References in the text

49. Add a pure module `references.py` that finds references in English and German without a model:
    - to sections, tables and figures, e.g. "siehe Abschnitt 4.2"
    - to other documents, e.g. "gemäß Vertrag B" or "siehe Anhang A", and every place that names the full title of a document in the graph
50. Store the number of a section in `ContentSection.number` and the number of a table or figure on its element, read from the heading or the caption.
51. Link a reference to a section, a table or a figure only inside the same document and only if exactly one target fits. Everything else goes to `left_out`, e.g. a reference to a standard.
52. A reference to another document creates one edge `RELATED_DOCUMENT` with the kind `references` from this document to the other one (see I):
    - The edge has `method: text`, the quotes and the ids of the chunks in which they are. A reference to a section of the other document leads to the document, and the quote names the section.
    - Create it at once and without a confirmation, because it hides no document.
    - Look up a short name such as "Anhang A" first among the annexes of this document, because the full title may be "Anhang A zu Vertrag B". Then compare it with the titles of all documents. A title of one word without a number, e.g. "Vertrag", only counts after a signal word such as "siehe". A document never references itself.
    - If several versions of one document have the title, take the version that is valid today. If different documents have it, create no edge and name the case in `left_out`.
    - If no document fits, keep the name. The report and `rag.list_documents()` show it as a missing document, and the edge is created when the document arrives. Also search the existing chunks for the title of each new document.
    - A new ingestion of a changed document replaces the references that were read in its old text.
53. `ContentLayer.link` and `write_content` must accept edge properties for the quote.
54. Do not use the name `REFERS_TO`, because an ontology in Runewright's `examples/` already has it.

### I. Metadata, versions and relations between documents

55. Accept `product`, `version`, `language`, `valid_from` and `valid_to` for every document without an ontology. Store them on the document and its chunks, and allow them in `only=`. If the ontology file declares one of these names, its declaration wins. The two dates must have the type `date`, otherwise raise an `OntologyError`.
56. `language` is already in `_RUNIC_FIELDS`. Do not add the other four names. Existing ontology files use `valid_from` and `version`, and runic would then reject them.
57. Metadata that runic does not know still goes to `left_out`.
58. Add one edge between documents, `RELATED_DOCUMENT` with a `kind`:
    - `replaces`: this document is the new version of the other one.
    - `annex_of`: this document belongs to the other one, e.g. "Annex A to Contract B".
    - `amends`: this document changes a part of the other one, and both stay valid.
    - `drops`: this document no longer uses the other one, e.g. an annex of the contract that it replaces.
    - `references`: this document mentions the other one. runic reads it from the text (see H). It does not change which documents are valid. If two documents already have another relation, this edge exists in addition.
    - An application can use its own kinds. runic stores and shows them, but they change nothing in the search.
59. An application states relations in two ways:
    - During an ingestion, with `relations=[DocumentRelation(kind="annex_of", target="contract-b.pdf")]` or the short form `replaces="manual-v1.pdf"`. All `ingest_*` methods accept them. The command `ingest` gets `--replaces`, `--annex-of` and `--drops`.
    - At any later time and without a new ingestion, with `rag.relate_documents()`, `rag.unrelate_documents()` and the command `relate`.
60. Store all relations of a document, stated or read from its text, also as its property `document_relations`, and create the edges from it. Then the order of ingestion does not matter:
    - A relation to a document that is not in the graph yet waits, and the report names it. The edge is created when that document arrives.
    - If the target is ingested again, runic deletes and writes its node. The edge must be there again afterwards.
    - If a document is ingested again without `relations=`, the relations that the application stated stay. They are not part of `text_hash`.
61. If the title of a document has the form "Anhang A zu Vertrag B" or "Annex A to Contract B", create `annex_of` by itself, but only if exactly one other document has the title after "zu" or "to". Mark this edge with `method: title`. Look again when a new document arrives, because the annex may come before the contract. If no document or several documents fit, e.g. two versions of the contract, create no edge and name the case in `left_out`. An edge that exists already stays. Never create `replaces` this way.
62. A new version needs a `source` of its own, because the source identifies a document. The same source with a changed text still deletes the old text, as today. Explain this difference in the docs, with an example for two files of the same name. A document that replaces itself or is its own annex, also over several steps, raises a `ValueError`.
63. A pure function computes the outdated sources for a day from the dates and the `replaces` edges. `valid_to` is the last valid day. A document without dates is valid. A successor counts only from its own `valid_from`. If the new document is removed, the old one is valid again.
64. A new version takes over the annexes of the version that it replaces. If B replaces A and C is an annex of A, then C is an annex of B too:

    | What is stated | Annexes of B |
    | --- | --- |
    | nothing about C | C |
    | C2 replaces C | C2 |
    | B drops C | none |
    | C2 replaces C, and C2 is valid from next year | C today, C2 next year |
    | D is an annex of B | C and D |

    - Compute this for a given day with a pure function, and do not store it as an edge. Then it is right again after each change of a relation. Start with the annexes that B states, and follow `replaces` back over all older versions. If a version on this way drops C, later versions do not take it over, unless one of them states it again.
    - The relations of a document count only from its own `valid_from`. Until then, A and C stay in force.
    - `replaces` holds for every contract that uses C. If only B gets a new annex, then B drops C, and C2 is an annex of B. Explain this in the docs.
    - An annex is outdated if no contract that uses it, directly or by this rule, is valid on this day. A dropped annex stays valid if another valid contract uses it. An annex is also valid if its contract is not in the graph.
    - `amends`, `drops`, `references` and own kinds are not taken over. A document that amends A is outdated together with A.
    - `only=` with an old contract uses the annexes that it had on its last valid day, so C and not C2.
65. An ontology can say that a relation between things also means a relation between documents. Add the optional field `document_relation` to `RelationType` in `ontology_file.py`, with one of the built-in kinds:
    - The typed extraction reads such a relation with its quote, as today, e.g. "Anlage C entfällt" in contract B. No further model call is needed.
    - A statement can be about the document itself or about two others, e.g. contract B says that C2 replaces C. runic looks for each named document, first among the annexes that B would take over and then among all documents. If exactly one title fits each name, it creates the edge with `review: open` and the quote. Otherwise the case goes to `left_out`, e.g. if C2 is missing or has the same title as C.
    - An open edge has no effect. Only `references` needs no confirmation. `rag.relate_documents()` confirms it, and `rag.unrelate_documents()` rejects it. A rejected edge does not come back with the next ingestion. Edges that the application states are confirmed from the start.
66. An old version stays complete in the graph, with its structure, chunks, entities and relations. Questions leave it out by default. It is found in three cases:
    - `include_outdated=True` (default false)
    - an earlier day in `as_of` (default today), on which it was valid
    - `only=` names its source
67. `query` and `retrieve` get both parameters. Outdated sources are left out in these places:
    - the chunk search and the neighbours
    - relations whose documents are all outdated, and entities that only such documents mention. A generic `RELATES_TO` edge names only its `source_chunk`, so use the source of that chunk.
    - lists and counts, also single values (`value_sources`)
68. Two versions often have the same title. Therefore show the version with the title in the context, the citations and the lists, or the source if there is no version. Lists compare documents by title today (`services/lists.py`), so change this to the source. Mark each chunk of an outdated document with its successor, so that the model does not mix both versions.
69. Use the relations in the search. The context names the relations of each document that it shows, e.g. "Annex C, annex of Contract B, taken over from Contract A". With `only={"source": "contract-b.pdf"}` and `include_related=True`, the search also covers the annexes of this document, also those that it took over, and the documents that amend it. For an annex, it covers its valid contracts. A list of kinds in place of `True` chooses other relations, e.g. `include_related=["references"]`. If a referenced document was replaced, the context also names its successor.
70. Add `rag.list_documents()`. It returns each document with its metadata, its relations, the annexes that it took over, the open suggestions with their quotes and whether it is outdated. An application can then offer old versions and let a person confirm the suggestions.

### J. Widening a hit

71. Add the setting and the query parameter `widen` with `none` (default), `section`, `chapter` and `document`. The steps build on each other and start with the existing neighbours. Add the setting `context_max_chars`, because runic has no limit for this text today. Stop at the limit, and never cut a chunk in the middle. The settings `context_hits`, `context_page` and `context_section` keep working.
72. Store `chapter_id` on each section. A single top heading that holds the whole document, as in most Markdown files, is not a chapter. Its children are. This also avoids paths of variable length, which not every backend handles alike.
73. Add `context_references` (default false), which adds the target of a reference to the context. For another document, this is its first chunk.

### K. Data for the later admin page

74. Add a read method on the facade that takes a stored `RetrievalContext` and returns two small graphs as plain Pydantic models with nodes and edges:
    - the structure graph, from the used chunks up to the document, with neighbours, references and related documents
    - the ontology graph, with the used entities and relations, their types and parent types, and the chunks that support them
75. The application stores the context for each prompt. If a chunk was replaced since then, return its id in `missing`. If the extraction was turned off, the second graph is empty.

### L. Everything that knows the list of labels

76. Update all of these together:
    - `_CONTENT_MODELS` in `ontology.py`, `models.py` and `_templates.py` (labels, indexes, migration)
    - the label list in `remove_document` in `content_store.py`
    - the exports in `runic/rag/__init__.py`
    - the queries in `gaps.py`, with new checks for elements without a parent, for elements without a chunk except figures without text, and for chunks whose extraction has `failed`
    - `_RUNIC_TYPES` (`ContentElement`), `_RUNIC_RELATIONS` (`HAS_ELEMENT`, `NEXT_ELEMENT`, `NEXT_SECTION`, `CROSS_REFERENCES`, `RELATED_DOCUMENT`) and `_RUNIC_FIELDS` (`chunks`, `document_relations`, `described_by`, `extraction_status`, `extraction_subject`) in `ontology_file.py`. Keep `passages` there.

### M. Communities (optional)

77. Add the setting `RUNIC_RAG_COMMUNITIES` (default false) and the extra `graphrag-communities`. Without the setting, runic creates no index for communities, and a build or the mode `global` raises a `ConfigError` that names the setting.
78. The build is a step of its own: `rag.build_communities()` and the command `communities`. It reads only the graph, so it needs no source files and no reader. It can run at any time, e.g. every night. An ingestion never starts it.
79. The build has these steps:
    1. Read all entities and the relations between them in batches, both `RELATES_TO` and the types of an ontology. Leave out outdated documents (see I). The weight of a relation is the number of chunks that support it.
    2. Find the communities and their levels. Entities without a relation belong to no community, and the report counts them.
    3. Let the text model write a title and a summary for each community, from the smallest level up. The smallest communities use their entities, relations and quotes. A larger one uses the summaries of its parts.
    4. Embed the summaries and store them as `EntityCommunity`, with `level`, `title`, `summary`, the ids of the supporting chunks and the sources of the documents.
80. Finding communities goes behind the port `CommunityDetector`, and writing summaries behind `CommunitySummarizer`. The default detector uses the Leiden algorithm from `graspologic-native`, without a text model. ADR-013 chose `graspologic`, but it cannot be installed from ready-made packages on Python 3.14. `graspologic-native` can, also together with Docling. I have not tried its functions, so check them first.
81. The same graph must lead to the same communities. Sort the input and use a fixed seed. The id of a community is a hash of its level and its members.
82. `build_communities(dry_run=True)` and `communities --dry-run` only do the first two steps. They report the number of communities for each level and the number of model calls. Settings limit the largest size of a community and the smallest size that gets a summary.
83. The model calls go through the existing cache, budget and rate limit. The cache key holds the facts of the community, so a new build only pays for communities that changed. If a build stops, e.g. because the budget is used up, the next one continues from the cache.
84. New communities become visible only when all of them are written. Then the old ones are deleted. Until then, questions use the old ones.
85. Handle changes of the graph after a build:
    - A new document and a correction mark the communities as outdated. The search still uses them, but it logs a warning and says so in the context.
    - `remove_document` deletes every community whose summary uses the document. Otherwise its content would stay in the graph. This also happens if a changed document is ingested again, because runic then removes the old version first. The remaining communities are marked as outdated.
    - The search leaves out a community that uses a document which is outdated by now.
86. Add the mode `global`. It searches the summaries by meaning and by words, and gives the best `top_communities` (default 10) to the model, together with some of the chunks that support them. `RetrievalContext` gets a list `communities`. Citations still name chunks, never a summary, because a model wrote it.
87. A summary can mix several documents. Therefore `global` raises a `ValueError` together with `only=`, `as_of` or `include_outdated`, so that no text of an excluded document gets into an answer.
88. The build needs entities. If the graph has none, because the extraction was turned off, it raises a `ConfigError` that names the command `extract`. If some chunks have failed, it logs a warning with their number and continues.
89. Add `EntityCommunity`, `HAS_SUBCOMMUNITY` and `HAS_COMMUNITY_MEMBER` to the places in L. The label is not `Community`, because an ontology may have a type with this name. The read method in K also returns the communities that an answer used.

## Code to reuse

- `content.py`: `full_headings`, `locate_chunks`, `section_path`, `ContentLayer.link`
- `content_store.py`: `_merge_nodes` and `_run_rows` for batched writes
- `facts.py`: `convert` for checked metadata and dates
- `passages.py` (to be renamed): `passage_filter`, `_FILTER_FACTOR` and the scan that is used if a filter leaves too few hits. An exclusion of outdated sources needs the same.
- `concurrency.py`: `ContentCache`, `BudgetGuard`, `RateLimiter`, `parallel_map`
- `adapters/pdf.py` (to be removed): the pattern of `make_pdf_reader` and `_require` for a clear message if a library is missing
- Tests: `tests/runic/rag/fakes.py`, `tests/_backends.py`, and the converter tests of the add-on

## Working with Runewright

- The contract stays the file format `runic-ontology/1`. runic does not build an ontology, and Runewright does not propose types for the structure.
- The application passes the file with `Ontology.from_file()` or `RUNIC_RAG_ONTOLOGY_FILE`.
- `document_relation` is a new optional field, so existing files stay valid. An older runic refuses a file that uses it. Runewright has its own copy of the checks and needs the field too, before it can propose it, e.g. for contracts.
- Runewright installs `runic-py[graphrag]`, so it gets Docling with the new runic version. It can then drop its own extra `docling`.
- Runewright keeps a copy of the reserved names in `components/runewright-core/src/runewright/ontology/domain.py`. Update it in a separate pull request after the runic release, because Runewright uses the published package.

## Phases

| Phase | Content | Commit |
| --- | --- | --- |
| 1 | A: rename "passage" to "chunk" | `refactor(rag)!` |
| 2 | B and C: the port for readers and the Docling adapter | `feat(rag)!` |
| 3 | D and L: blocks, elements, next links, table headers | `feat(rag)!` |
| 4 | E: reliable extraction, with and without an ontology | `feat(rag)!` |
| 5 | F and the first part of I: embedding text, metadata, versions, outdated documents | `feat(rag)!` |
| 6 | The rest of I: annexes, own relations, suggestions from an ontology | `feat(rag)` |
| 7 | H and J: references inside and between documents, widening | `feat(rag)` |
| 8 | G: figures | `feat(rag)` |
| 9 | K: the two graphs for a prompt | `feat(rag)` |
| 10 | M: communities | `feat(rag)` |
| 11 | Evaluation, the release of runic, then the last release of the add-on | |
| 12 | Runewright: reserved names, `document_relation` and the new runic version | in its own repository |

Put phases 1 to 9 into one release, so users have to change their code and ingest their documents only once. Phase 10 only reads the finished graph, so it can also come in a later release.

## Deliverables

- The code above, with tests written first for each requirement.
- `docs/upgrading.md` with the breaking changes:
  - the table of new names
  - the larger installation, and the models that Docling downloads for the first PDF. For use without a network, name `docling-tools models download` and `DOCLING_ARTIFACTS_PATH`.
  - what replaces the removed readers, ports and extras, and how to move from `runic-rag-docling`
  - that a new ingestion is needed, that the chunk text changes, and that the extraction therefore asks the model again. Name the higher number of model calls without an ontology file.
- Updated pages in `docs/rag/`. `docling.md` becomes the page about reading documents. Add a page about versions and relations of documents, with a contract, its annexes and its new version as the example. Add a page about communities that names the cost and says that new documents need a new build. `concepts.md` still says that this is not shipped. Update the README with its table of extras, and the diagrams `rag-graph-model.svg`, `rag-modes.svg`, `ports-architecture.svg`, `ingest.svg` and `ingest-query.svg` too.
- Example 04 reads single pages of a PDF, so use the option `page_range` of the adapter there. Add one example that ingests a document, completes failed chunks with `extract_missing()` and builds communities.

## Rules of the repository

- Follow `CLAUDE.md`: tests first, small diffs, files up to 1,000 lines, no f-strings in logger calls. `store.py` (838 lines) and `services/ingestion.py` (781) are near the limit, so put new code into new modules.
- Unit tests must not download models. Build a `DoclingDocument` by hand, or convert Markdown, HTML and Word, which need no model. Mark tests that convert a PDF, skip them if the models are missing, and run them before the release.
- Every Cypher statement must run on all eight backends. Give each returned column an alias, because Apache AGE needs it.
- Do not commit unless the user asks. Do not use the `OPENAI_API_KEY` of the environment without asking. Do not copy customer documents or question sets into the repository.

## Success criteria

1. Ingest a Markdown file with two chapters, a subsection, a long table, an image and "see section 2.1", without an ontology and with a fake extractor. The graph has all nodes and links of the target model except the communities, including entities and relations, and `find_gaps()` returns nothing. Ingest it again into an empty graph with the extraction turned off and with a factory for the text model that fails when called. The structure is the same, and no text model was called.
2. Each part of the long table starts with its caption and header. Two sections with the same title are two nodes.
3. Ingest a PDF manual with bookmarks, a table and a figure. The chapters have the right levels, and the table and the figure are elements with their page.
4. The second reader from the tests passes the shared set of tests. A document that it reads becomes the same kind of graph, with no change outside `adapters/readers/`. A test fails if a module outside this folder imports Docling.
5. Ingest the same file again. The number of nodes and edges stays the same, and the reader is not called again. Then ingest `examples/rag/pump_station/manual.md` without an ontology, and again with `ontology.yaml` from that folder, both with a fake extractor. The typed entities replace the generic ones, and with the same chunk size the structure is the same as before.
6. Two versions of a manual with the same title are in the graph, and the new one `replaces` the old one. A question gets only the new value. The old value is found with `include_outdated=True`, with an earlier `as_of`, and with `only=` and the old source. After the new version is removed, a question gets the old value again.
7. Ingest "Anhang A zu Vertrag B" before "Vertrag B". The edge `annex_of` exists after the second ingestion, and also after a changed Vertrag B is ingested again. A question about Vertrag B with `include_related=True` finds a value that is only in the annex.
8. Ingest a document that says "gemäß Vertrag B" before Vertrag B. The report names Vertrag B as missing. After its ingestion, the edge `references` exists with the quote and the chunk, also after a changed Vertrag B is ingested again. A document that is only referenced stays valid or outdated as before.
9. Test each row of the table for annexes in I, with an invented contract A, its annex C and the new version B. In each case, a question with `only=` for B and `include_related=True` finds exactly the annexes of the table. The same question for A, or with `as_of` before B, still finds C. A dropped annex does not appear in a normal question, except if a third valid contract uses it. Then let a fake extractor read "Anlage C entfällt" in B with an ontology. C stays an annex of B until the suggestion is confirmed.
10. `widen="chapter"` returns the chapter of the hit in reading order and stays below the character limit.
11. The read method returns both graphs for an answer from criterion 5, and an empty second graph if the extraction was turned off.
12. Test the extraction with a fake model, once with an ontology and once without. It returns a rate limit, a wrong format, a cut off answer and a relation without its entity, each once. All facts are in the graph at the end. Then let one chunk fail every time. A new document is stored, the report names the chunk, and `extract_missing()` completes it without the source file. A changed document with a failed chunk leaves the old version in place.
13. Build communities twice for the same graph, with a fake summarizer. Both builds give the same communities, and the second one does not call the summarizer. A dry run calls no model. A question with the mode `global` cites chunks. After `remove_document`, no summary that used the document is left. With the setting turned off, the graph has no index and no node for communities.
14. `import runic.rag` loads neither Docling nor torch, and `runic-py` without extras does not install them.
15. This command finds "passage" only where old names are still accepted, refused or explained, and in the prefix `passage: ` that some embedding models expect:

```bash
grep -rni passage runic tests examples docs README.md
```

16. These commands pass, with a coverage of 80% or more:

```bash
task format && task lint && task typecheck && task test
```

```bash
task test:integration:up && RUNIC_TEST_BACKENDS=falkordb,neo4j,memgraph,arcadedb,age,relatedb task test:integration
```

17. The evaluation compares plain chunk search, chunk search with widening, the entity graph alone, and everything together. It also compares `embedding_context` with and without the title, and the heading levels of Docling with those of Runewright's reader. Count the entities and relations per document with a cloud model and with a local model, and the share of failed chunks. For `global`, write about 20 questions about a whole collection of public documents, and compare the answers and the cost with `hybrid`. Change a default only if the numbers support it. Report the results in the spec, also if they are worse than before.

The two Neptune backends need an AWS account. If they are not tested live, say so in the pull request.

## Out of scope

- Adapters for Azure Document Intelligence, Amazon Textract or other services.
- The admin page itself, and storing prompts or answers.
- Building or changing an ontology in runic.
- Suggestions that take effect without a confirmation.
- A comparison of two versions of a document, and relations between single sections of different documents.
- References to pages, better OCR, and technical drawings.
- For communities: answers that combine all summaries in many model calls, follow-up questions as in DRIFT search, and automatic builds after an ingestion.
- Storing picture files in the graph.
- Moving old graphs without a new ingestion.
- Replacing Runewright's own reader with the one of runic.
