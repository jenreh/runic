# Implementation plan for the automatic document structure

This file holds the state of the work and the open todos. The requirements are in [14-rag-document-structure-concept.md](14-rag-document-structure-concept.md), and the numbers in brackets below are the numbers of that file.

Tick a box when the code and its tests are finished. The docs have boxes of their own. Write every new decision into the section "Decisions made during the work".

## How to continue in a new session

1. Read this file, then the sections of the concept for the current phase.
2. Run `git log --oneline -5` and `git status` in the repository. The branch is `feature/automatic-document-structure`.
3. Continue with the first open box of the current phase.
4. Load the skills `python-coding`, `python-clean-code` and `test-driven-development` before writing code.

## State

| Phase | Content | Requirements | State |
| --- | --- | --- | --- |
| 1 | Rename "passage" to "chunk" | 1 to 5 | Done, committed |
| 2 | Port for readers and the Docling adapter | 6 to 20 | Done, committed |
| 3 | Blocks, elements, next links, table headers | 21 to 28, 76 | Done, committed |
| 4 | Reliable extraction, with and without an ontology | 29 to 41, rest of 76 | Done, committed |
| 5 | Embedding text, metadata, versions, outdated documents | 42 to 44, 55 to 57, 62, 63, 66 to 68, 70, the part of 58 to 60 that `replaces` needs | Done, committed |
| 6 | Annexes, own relations, suggestions from an ontology | 58 to 61, 64, 65, 69 | Done, committed |
| 7 | References inside and between documents, widening | 49 to 54, 71 to 73 | Done, committed |
| 8 | Figures | 45 to 48 | Done, committed |
| 9 | The two graphs for a prompt | 74, 75 | Done, committed |
| 10 | Communities | 77 to 89 | Done, committed |
| 11 | Evaluation, release of runic, last release of the add-on | success criterion 17 | Open, needs decisions of the user |
| 12 | Runewright | in its own repository | Open |

## Phase 2: port for readers and the Docling adapter

### Types, port and rules

- [x] `domain.py`: `DocumentLayout` and `LayoutItem`, without any type of Docling (7)
- [x] `exceptions.py`: `ReadingError` with the name of the file and the reason (13)
- [x] `ports.py`: `DocumentReader` with `supports`, `read` and `fingerprint` (6)
- [x] `layout.py`: turn a `DocumentLayout` into a `ParsedDocument` (8)
  - [x] leave out running heads, page numbers and the table of contents
  - [x] signal words and whole sentences are not headings
  - [x] take a missing heading level from the number of the heading
  - [x] use a short line beside a table or figure as its caption

### Docling adapter

- [x] `pyproject.toml`: `docling` and `httpx` in the extra `graphrag`, override for `typer`, CPU build of `torchvision`, remove `pypdfium2` and `graphrag-pymupdf` (11, 17, 20)
- [x] `adapters/readers/`: move the converters and the settings from the add-on, without `max_tokens`, `tokenizer` and `merge_peers` (16)
- [x] Map a `DoclingDocument` to a `DocumentLayout` (19)
  - [x] heading levels with `HeadingHierarchyOptions(enabled=True)`
  - [x] join the pieces of a formatted paragraph
  - [x] alt text of a Markdown image as the caption
  - [x] positions from 0 to 1, from the top left corner
  - [x] option `page_range`
- [x] `make_reader(name)` and the setting `RUNIC_RAG_READER` (9)
- [x] Docling and torch load only when a file is read, and a test guards this (18)

### Wiring

- [x] `ingest_document` uses the reader and keeps the layout in the `ContentCache` (10)
- [x] `reader=` in `GraphRAG`, `with_defaults` and `IngestionService`, with Docling for file types that the chosen reader does not support (9)
- [x] `parse_markdown` keeps its signature and uses the adapter (12)
- [x] Remove `DocumentParser`, `DocumentChunker`, `PdfReader`, `adapters/pdf.py`, `load_pdf*` and `pdf_backend` (11)
- [x] `ConfigError` if `RUNIC_RAG_PDF_BACKEND` is still set
- [x] Turn the add-on `runic-rag-docling` into a package that only points to `runic-py` (decision 1 of the concept)

### Tests, docs and checks

- [x] One set of tests for every reader, run with Docling and with a second reader in the tests (14)
- [x] Test that converts a PDF, marked and skipped if the models are missing
- [x] `docs/rag/custom-ports.md`: how to add a reader (15)
- [x] `docs/rag/docling.md` becomes the page about reading documents
- [x] `docs/upgrading.md`, `README.md`, `api.md`, `configuration.md`, `ingestion.md` and the diagrams `ports-architecture.svg` and `ingest.svg`
- [x] Example 04 with `page_range`
- [x] Try the code snippets of the changed pages
- [x] Simplify the code, then `task format`, `task lint`, `task typecheck`, all tests with the embedded FalkorDB (3,396 passed, coverage 92%), the docs build and the secret scan
- [x] `task security` without a finding (20)

## Phase 3: blocks, elements, next links and table headers

### Blocks and layout rules

- [x] `domain.py`: new fields of `Block`, the kinds `heading` and `figure`, `Chunk.blocks` (21, 22, 25)
- [x] `layout.py`: one block for each heading, paragraph, list, table and figure (22)
- [x] `layout.py`: a table that continues on the next page gets the caption and the header of the first part (24)
- [x] `parse_text`: one block for each paragraph (12)

### Chunks

- [x] `BlockChunker` joins paragraphs of one section and page, and keeps tables and figures apart (23)
- [x] Each part of a table starts with its caption and all header lines (24)
- [x] No heading line in the text of a chunk, but in the input of a chunker that only sees text (26)
- [x] `locate_chunks` finds the first and the last block of a chunk (25)

### Graph

- [x] `build_content`: sections from heading blocks, `ContentElement`, `HAS_ELEMENT`, `NEXT_ELEMENT`, `NEXT_SECTION` (22, 25)
- [x] `write_content` and `remove_document` (76)
- [x] `models.py`, `ontology.py`, `_templates.py`, exports, reserved names in `ontology_file.py` (76)
- [x] `gaps.py`: elements without a parent and without a chunk (76)

### Wiring

- [x] `ingest_table` writes one element for each table (27)
- [x] `ingest_document(source=...)` and `ingest --source` (28)

### Tests, docs and checks

- [x] Success criteria 1 and 2 of the concept as one test, as far as this phase reaches. The entity comes from a fake extractor, and references follow in phase 7.
- [x] `docs/upgrading.md`, `ontology-file.md`, `api.md`, `ingestion.md`, `configuration.md`, `docling.md`, `custom-ports.md`
- [x] Diagrams `rag-graph-model.svg` and `ingest.svg`
- [x] Try the changed code snippets, and ingest one PDF with Docling into the embedded FalkorDB
- [x] Simplify the code, then all checks with the embedded FalkorDB (3,463 passed, coverage 92%), the docs build, the links and the secret scan
- [x] All integration tests with Neo4j, Memgraph, ArcadeDB, AGE and RelateDB on 2026-12-29. They pass.

## Phase 4: reliable extraction

### Reading one chunk

- [x] `adapters/_read_chunk.py`: both extractors ask the model the same way, and each kind of error has its own answer (33)
- [x] Settings `extraction` and `extraction_retries` (30, 33)
- [x] The generic extractor gets the headings, also in its cache key (32)
- [x] Ask once more for an entity that only a relation names (38)
- [x] `ExtractionError` for a chunk that cannot be read, `ConfigError` for a wrong setting (33)

### Storing a document

- [x] `services/extraction.py`: a failed chunk does not stop the others, a used up budget stops all further calls, and a failed answer never gets into the cache (33, 34, 39)
- [x] `services/fact_writing.py`: writes what was found, with and without an ontology file. A relation without its entity goes to `left_out` (38)
- [x] `extraction_status` on each chunk, `extraction_subject` on the document (34, 37)
- [x] An incomplete version never replaces a complete one (35)
- [x] `IngestionReport`: `failed`, `complete`, `old_version_kept` (36)
- [x] Warning if the model finds nothing in a whole document (39)
- [x] `gaps.py`: chunks whose extraction failed (76)
- [x] Chunks from `ingest_table` are `done` (41)

### Off, defaults and later reading

- [x] `RUNIC_RAG_EXTRACTION=false`: no chat model during an ingestion, and `auto` only searches the chunks (30)
- [x] `BlockChunker` and `top_chunks` = 20 for everyone, `chunker=` in `with_defaults` (31)
- [x] `extract_missing()` and the command `extract` (37)
- [x] `ingest` and `extract` end with the code 1 if a chunk failed (36)
- [x] Test for an ontology that is added later (40)

### Tests, docs and checks

- [x] Success criterion 12, success criterion 1 with the extraction turned off, and success criterion 5 with the pump station
- [x] `docs/upgrading.md`, `ingestion.md`, `configuration.md`, `retrieval.md`, `api.md`, `custom-ports.md`, `ontology-file.md`, `quickstart.md`, `README.md`, `.env.example`
- [x] `spec/docs/` and the diagrams `ports-architecture.svg` and `runtime-ingestion.svg`
- [x] Simplify the code, then all checks with the embedded FalkorDB on 2026-12-30 (3,607 passed, coverage 92%), the docs build, the links and the secret scan
- [x] The integration tests of `runic.rag` with Neo4j (232), Memgraph (232), ArcadeDB (232), AGE (229) and RelateDB (233) on 2026-12-30. They pass.

## Phase 5: versions and outdated documents

### Embedding text

- [x] `content.py`: the text for the embedding holds the title, the chapter path and the chunk text (42)
- [x] Setting `embedding.context` with `title_and_section`, `section` and `none` (43)
- [x] The setting and a version number of the structure are part of `text_hash` (44)

### Metadata

- [x] `product`, `version`, `language`, `valid_from` and `valid_to` without an ontology, on the document and its chunks, also for a text and a table (55, 56)
- [x] A declaration in the ontology file wins, and both dates must have the type `date` (55)
- [x] Unknown metadata goes to `left_out` (57)

### Relations between documents, as far as `replaces` needs them

- [x] `replaces=` on all `ingest_*` methods and `ingest --replaces` (59)
- [x] The property `document_relations` holds the relations, and the edges `RELATED_DOCUMENT` are created from it in any order of ingestion (58, 60)
- [x] The report names a missing document (60)
- [x] A document that replaces itself, also over several steps, raises a `ValueError` (62)

### Outdated documents

- [x] A pure function computes for a day which documents are not valid, and their successor (63)
- [x] Descriptions of entities and relations are stored with the document that states them (67)
- [x] `as_of` and `include_outdated` in `query` and `retrieve` (66, 67)
- [x] Left out in the chunk search, the relations, the entities, the lists and the single values (67)
- [x] Version with the title in the context, the citations and the lists, and a note with the successor (68)
- [x] Lists compare documents by source (68)
- [x] `rag.list_documents()` (70)

### Tests, docs and checks

- [x] Success criterion 6
- [x] Docs: page about versions, `configuration.md`, `api.md`, `ingestion.md`, `retrieval.md`, `ontology-file.md`, `upgrading.md`, `custom-ports.md`
- [x] `spec/docs/`, ADR status
- [x] Simplify the code
- [x] The integration tests of `runic.rag` with Neo4j (299), Memgraph (299), RelateDB (300), ArcadeDB (299) and AGE (296, 3 skipped) on 2026-12-30. They pass.
- [x] All checks with the embedded FalkorDB on 2026-12-30, together with the grouped settings that another session wrote in the same working tree (3,767 passed, coverage 93%), ruff, ty, the docs build, the links and the secret scan

## Phase 6: annexes and own relations

### Relations of every kind

- [x] `relations=` on all `ingest_*` methods, and `ingest --annex-of` and `--drops` (59)
- [x] `rag.relate_documents()`, `rag.unrelate_documents()` and the command `relate` (59)
- [x] `amends`, `drops`, `references` and own kinds, stored in `document_relations` and on the edge with `method`, `review`, the quotes and the chunks (58, 60)
- [x] Each change of a document finds the relations of all documents again (60)
- [x] `annex_of` from a title such as "Annex A to Contract B" (61)

### Annexes on a day

- [x] A new version takes over the annexes of the old one, computed for a day (64)
- [x] An annex and a change are outdated together with their contracts (64)
- [x] An old contract keeps the annexes of its last valid day (64)

### Suggestions from an ontology file

- [x] The field `document_relation` of a relation type (65)
- [x] Suggestions with quotes, which have no effect until they are confirmed (65)
- [x] A rejected suggestion does not come back (65)

### Questions

- [x] `include_related` in `query` and `retrieve` (69)
- [x] The context names what the documents are for each other (69)
- [x] `rag.list_documents()` shows annexes, suggestions and rejected relations (70)

### Tests, docs and checks

- [x] Success criteria 7 and 9
- [x] Docs: `versions.md` with a contract, its annexes and its new version, a diagram, `api.md`, `configuration.md`, `ingestion.md`, `retrieval.md`, `ontology-file.md`, `custom-ports.md`, `upgrading.md`
- [x] `spec/docs/`, ADR status
- [x] Simplify the code
- [x] The integration tests of `runic.rag` with Neo4j (334), Memgraph (334), RelateDB (335), ArcadeDB (334) and AGE (331, 3 skipped) on 2026-12-30. They pass.
- [x] All checks with the embedded FalkorDB on 2026-12-30 (3,912 passed, coverage 93%), ruff, ty, the docs build, the links, the examples of `versions.md`, the audit and the secret scan

### Review of phase 6 on 2026-12-30

Each of these was a bug with a test that failed first:

- [x] A contract that drops an annex of its own still used it (64)
- [x] An annex that was found by its title stayed with a contract that was removed, also if the contract was back with another source (61)
- [x] "Annex 1" did not fit one document if an "Annex 1.1" existed (65)
- [x] A relation that an application passed with `method="title"`, `method="model"` or `review="open"` disappeared without a message (59)
- [x] Quotes that an application passed were deleted (59)
- [x] The report of `extract_missing()` did not name documents that a text mentions and that are not in the graph (65)
- [x] An annex of 1,500 old contracts made `list_documents()` take 9 seconds (70)
- [x] The reason for an annex of several contracts had a wrong verb, and the prompt did not tell two documents with one title apart (69)
- [x] A search of an application got an empty filter in place of none (69)
- [x] A title without letters or digits fitted other titles without them (61)
- [x] The `drops` of an amendment counts for its contract too (64, 65)
- [x] All checks after the review and this change: the embedded FalkorDB (3,937 passed, coverage 93%), Neo4j (338), Memgraph (338), RelateDB (339), ArcadeDB (338) and AGE (335, 3 skipped), ruff, ty, the docs build, the links, the examples of `versions.md` and the secret scan. The audit server refused the request (403) after the review. `uv.lock` has not changed since the clean audit of the same day.

## Phase 7: references in the text and widening

### References inside a document

- [x] `references.py`: names of parts and of documents in English and German texts, without a model (49)
- [x] `number` on sections, tables and figures (50)
- [x] `CROSS_REFERENCES` with a quote, only if exactly one part fits (51)
- [x] `ContentLayer.link` and `write_content` accept properties of an edge (53)

### References between documents

- [x] `references` with `method: text`, quotes and chunks, without a confirmation (52)
- [x] A name without a document waits in `missing_documents` and in `missing` of `list_documents()` (52)
- [x] The texts of other documents are searched for the title of each new document (52)

### Widening

- [x] `widen` as a setting and as an argument of `query` and `retrieve`, and `context_max_chars` (71)
- [x] `chapter_id` on each section (72)
- [x] `context_references` and the port `ReferenceStore` (73)

### Tests, docs and checks

- [x] Success criteria 8 and 10
- [x] Docs: `versions.md`, `retrieval.md`, `configuration.md`, `api.md`, `ingestion.md`, `ontology-file.md`, `custom-ports.md`, `upgrading.md` and the diagram `rag-graph-model.svg`
- [x] `spec/docs/`, ADR status
- [x] Simplify the code
- [x] The integration tests of `runic.rag` on 2026-12-30: Neo4j (372 passed), Memgraph (372), ArcadeDB (372), RelateDB (373) and AGE (369, 4 skipped)
- [x] All checks on 2026-12-30: `task test` (6,419 passed, coverage 94%), ruff, ty, the docs build, the new examples, the audit and the secret scan

## Phase 8: figures

### Pictures from the reader

- [x] `DoclingSettings.pictures`, off by default, also for the server mode (45)
- [x] Pictures as PNG with at most 2,048 pixels on the longest side (45)
- [x] `described_by` on `LayoutItem`, and a description of the reader is used (46)

### Descriptions

- [x] The port `FigureDescriber` and the adapter `PydanticAIFigureDescriber` (45)
- [x] `services/figures.py` with the cache, the budget and the rate limit (45)
- [x] The setting `figures.describe` and the argument `describer=` (45)

### Graph and chunks

- [x] `description` and `described_by` on the element, and the mark in the text of the chunk (47)
- [x] `own_text` on the chunk, so that facts, quotes, references and names of documents only come from the document (47)
- [x] A figure without any text is listed in `left_out` (48)

### Tests, docs and checks

- [x] Docs: `docling.md`, `configuration.md`, `api.md`, `custom-ports.md`, `ingestion.md`, `ontology-file.md` and `upgrading.md`
- [x] `spec/docs/`
- [x] Simplify the code
- [x] The integration tests of `runic.rag` on 2026-12-30: Neo4j (385 passed), Memgraph (385), ArcadeDB (385), RelateDB (386) and AGE (382, 4 skipped)
- [x] All checks on 2026-12-30: `task test` (6,533 passed, coverage 94%), ruff, ty, the docs build, the audit and the secret scan

## Phases 9 and 10: graphs and communities

- [x] `rag.graphs(context)` with `PromptGraphs`, and success criterion 11 (74, 75)
- [x] `EntityCommunity`, its two edges, reserved names, templates and exports (76, 89)
- [x] The setting `communities.enabled`, the extra `communities` and `ConfigError` without them (77)
- [x] `build_communities()`, `communities --dry-run`, the ports and `LeidenDetector` (78 to 83, 88)
- [x] New communities become visible together, and outdated or removed documents (84, 85)
- [x] The mode `global` and `RetrievalContext.communities` (86, 87, 89)
- [x] Success criterion 13
- [x] Docs: `communities.md`, `concepts.md`, `api.md`, `configuration.md`, `retrieval.md`, `custom-ports.md`, `upgrading.md`, `README.md`, `spec/docs/` and the diagrams `rag-graph-model.svg`, `rag-modes.svg` and `ports-architecture.svg`
- [x] Example `08_communities.py`, run on 2026-12-30 with `gemma4:26b-a4b-it-qat` and `bge-m3` in Ollama
- [x] `task format`, `task lint`, `task test`, and the integration tests of `runic.rag` with FalkorDB, Neo4j, Memgraph, ArcadeDB, AGE and RelateDB

## Phase 11: evaluation and release

- [ ] The comparisons of success criterion 17. They need a collection of public documents, about 20 questions and permission to pay for a cloud model.
- [ ] Release with `task release:build`. `task release:suggest` named 0.12.0 on 2026-12-30.
- [ ] Last release of the add-on `runic-rag-docling` (20), see the decisions below.

## Decisions made during the work

- **Phase 2 keeps the blocks as they are today.** `layout.py` joins neighbouring text of the same section and page into one block that begins with its heading. One block for each paragraph follows in phase 3, together with the chunker that joins them again (12, 23, 26). Otherwise every short paragraph would be a chunk of its own until then.
- **The add-on is only emptied in phase 2.** Its code moves to runic, so it cannot work any more. Its last release, the CI job, the release tasks and the entries in the workflows go away in phase 11 (20).
- **A heading is checked more strictly in a file with pages.** There a reader recognizes a heading by its look, so a sentence in bold is no heading. In Markdown, HTML and Word the author marked the heading, so it stays one even if it ends with a period (8).
- **A caption beside a table or figure needs a sign.** Without a caption from the reader, only a line that begins with a word such as "Table 1:" counts. A sentence such as "Table 1 shows the pressures." stays in the text (8).
- **Every failure of `read_document` is a `ReadingError`**, also a missing file. A conversion that Docling finished only partly is a failure too, so pages never get lost without a message (13).
- **The server mode uses `/v1/convert/file` and asks for JSON.** The add-on used the old address and did not ask for JSON, which is not in the default answer of `docling-serve` (16).
- **A table of contents needs two signs.** The lines must end with a page number after a tab or dots, and at least half of their titles must be headings of the document. Otherwise data lines such as "Weight" with a tab and a number would be lost (8).
- **Text inside a picture is not read**, as in the exports of Docling. The descriptions of phase 8 are meant for this.
- **The tests never use the cache of the project.** The fixture `rag_settings` has a cache folder of its own.
- **`ingest_document(source=...)` stays in phase 3**, so `ingest --source` still reads a file as plain text until then (28).
- **The audit leaves out one finding until it is fixed.** Pillow 13.0.0 comes with Docling and has the finding GHSA-rr9w-vmjp-9cg9 (CVE-2026-137940) in its module `ImageMath`, which no other installed package uses. The user agreed to exclude it. The setting `ignore-until-fixed` in both `pyproject.toml` files covers the task and CI, and uv reports the finding again when a fixed version exists. Then update Pillow and remove the setting (20).
- **`header_lines` is 1 by default.** Then an existing `Block(kind="table")` keeps repeating its first line. A table without a known header repeats its first line too, because a value without the name of its column is worse than one line twice (21, 24).
- **A header that is longer than a whole chunk is not repeated.** Otherwise each part would hold little else (24).
- **A table continues on the next page** if it follows directly, has the same number of columns, and has neither a caption nor a header of its own. In all other cases runic does not guess (24).
- **The items of a list are one element**, because a single item often says nothing without the others (22).
- **A chunk belongs to every section and page of its blocks.** With `BlockChunker` this is always one. A chunk of a chunker that only sees text can begin in one section and end in another, and then both lead to it (25).
- **A figure without a caption does not cut the text around it.** PDF files have many small pictures, e.g. logos (23).
- **The blocks are part of `text_hash` from this phase on**, because a changed block with the same chunks would leave old elements in the graph. The version number of the structure follows in phase 5 (44).
- **The check for chunks whose extraction has failed follows in phase 4**, because only phase 4 writes `extraction_status`. All reserved names of requirement 76 are added now, and `elements` too, because `ContentDocument` gets a relation with this name (76).
- **Without an ontology file, the text of a chunk still has the headings.** `ParagraphChunker` only sees text and stays the default there until phase 4 (26, 31).
- **The element of a table from `ingest_rows` holds the text of all rows**, and its chunks hold the parts (27).
- **A splitter that does not set `Chunk.blocks` still works.** runic then looks for the text of its chunks, as for a chunker that only sees text (25).
- **`many_things` is a reserved name too.** It is a field of `ContentDocument` that was missing in the list, and a test now compares the list with the classes (76).
- **The tests of `runic.rag` use the database under test.** Nine test files named FalkorDB in their settings, so they had never run on another database. `rag_connection()` in `tests/_backends.py` gives the right settings now.
- **Rules for Cypher on AGE.** A map in `SET n += ...` must be a variable, so write `WITH $fields AS given` before it. A variable must not have the name of the property in `{id: id}`. `test_portable_cypher.py` checks both, because CI only tests FalkorDB. Before this, corrections and the removal of a document with shared values failed on AGE.
- **Neo4j gets the plain words of a question too**, as RelateDB does. It read `PS-7:` as the name of a field and found nothing.
- **The word search without an index leaves out signs and common words**, as the search for chunks does. Before this, `PS-7?` found nothing on Memgraph, ArcadeDB and AGE.
- **`all` is no reserved name for RelateDB any more.** Version 1.7.0 accepts it.
- **The address of Neo4j and Memgraph decides about TLS**, as the user decided on 2026-12-29. `bolt://`, `neo4j://` and no address mean no TLS. An address without a scheme changes nothing, so Neo4j keeps TLS and Memgraph stays without it. `docs/upgrading.md` has the note. The commit needs a `BREAKING CHANGE:` footer for this.
- **The chunks are embedded before the model reads them.** If the budget is used up or the key for the embeddings is wrong, nothing was paid for the extraction (33).
- **The budget counts every answer, also a wrong one**, because it costs money too. The names of the entities that were already found are embedded even if the budget is used up by then. Otherwise paid answers would be lost (33).
- **If the provider asks for a wait of more than 90 seconds, the chunk fails.** An ingestion should not stand still for minutes, and `extract_missing()` can read the chunk later (33).
- **A text below 200 characters is not cut into halves**, because its answer cannot be too long. Both halves of a table get its caption and header (33).
- **A chunk that is `done` stays `done`** if the same text fails in a later ingestion, because its entities are still in the graph (34).
- **`extract_missing()` works even if the extraction is turned off.** The setting is about the ingestion. The questions still follow the setting (30, 37).
- **`extract_missing()` never mixes two versions of an ontology.** If some chunks of a document were read with another version, it leaves the document out and says so in the report. A document without any entities takes the new version (37, 40).
- **The report of `extract_missing()` lists every chunk that is still missing**, also those of documents that were not tried because the budget is used up (36, 37).
- **An ingestion with the extraction turned off can replace a document with entities**, if its text, model or ontology has changed. The rule about incomplete versions is only about failed chunks. The docs have a warning (30, 35).
- **`with_defaults` has the new argument `chunker=`**, so an application can keep the `ParagraphChunker` (31).
- **A description is a value with a source too.** Entities and relations keep it in `value_sources`, so a question that leaves a document out does not see its words (67).
- **One `Scope` for each question** (`services/scope.py`). It holds what the question leaves out and the names of the documents, and every search and list gets the same one. So no part of an answer comes from a document that another part leaves out (66, 67).
- **The port `Retriever` has not changed.** An entity retriever does not know the documents. If a document is left out, runic asks it for twice as many hits, and `leave_out` of the store removes what only these documents state (67).
- **`RetrievalContext.documents` holds the version, the state and the successor** of the documents, in place of fields on each hit. The successor of a shown document is in this list too (68).
- **Two documents with the same title and version are told apart by their source**, which is added in brackets in a list (68).
- **With `only=`, facts and values are limited to the documents of the hits**, because another document can state another value for the same thing (67).
- **With `include_outdated=True`, a single value is the one that was stored last.** The graph keeps one value for each attribute. The docs name this limit and say to ask once for each version (66, 67).
- **The command `query` has no option for old versions**, because the concept names none. It shows the version of each cited document (68).
- **A store without `DocumentStore` still works.** Every question then uses all documents, and `as_of`, `include_outdated` and `replaces=` raise a `ConfigError` (66).
- **`product`, `version`, `valid_from` and `valid_to` have an index**, as every metadata field of an ontology file has. A class of the mapper keeps the field of its base class, so a file that declares one of these names would lose its index otherwise (55).
- **If a document is ingested again without `replaces=`, its relations stay.** A new `replaces=` takes the place of the old one (60).
- **The property `document_relations` holds all relations of a document**, also the suggestions and the rejected ones. Questions read only this property. The edges are created from it, so an application can follow them (58, 60).
- **Suggestions are found again after each change**, from the relations between things in the graph. So they go away with their text, and they appear when a named document arrives later. A confirmed or rejected relation stays (65).
- **A suggestion is stored at the document that is its source.** If contract B says that C2 replaces C, the suggestion is at C2 (65).
- **A confirmation is stored as `stated`**, and its quotes show what the text says now (65).
- **`relations=` takes the place of the stored relations of the same kinds**, and `relate_documents()` only adds one (59).
- **A title counts only if no confirmed `annex_of` exists.** A title that names an annex, e.g. "Annex P to Annex C to Contract A", never falls back to the contract behind it (61).
- **If the last valid day of an old contract is not known**, a newer version of an annex counts only if it was stated for the old contract too (64).
- **`include_related` needed no change of a port for searches.** The question leaves out all other documents by their source (69).
- **`include_related` follows both directions.** So a question about an annex finds its contract, and a question about a document finds those that refer to it (69).
- **The port `DocumentWriter` has changed.** `relate_document` is gone. This port was not released yet.
- **An ontology file without the new field keeps its hash**, so nothing is ingested again (65).
- **`drops` wins over `annex_of` for the same contract.** The annex is then outdated, except if another valid contract uses it. A newer version that is stated for the contract too stays (64).
- **The `drops` of an amendment counts for its contract too**, as the user decided on 2026-12-30. It counts from the first day of the amendment until it expires or is replaced. A short name such as "Annex C" in an amendment means an annex of its contract (64, 65).
- **A removed contract keeps its annexes until exactly one other document has its title.** So a contract with a new source gets them, and a new version without this title still takes them over (61).
- **An application cannot pass an open relation.** It gets a `ValueError`, because runic finds the suggestions itself, and silently confirming one could hide a valid document (59, 65).
- **The names in a text are stored in the property `document_names`**, separate from the relations. A question reads all relations, so the names would only make it slower. The relations are found again from the names after each change (52).
- **A name after a word such as "see" is a name, and every other find is a title.** Only a name can be missing. A title is only looked for because a document has it, so nobody waits for it after this document was removed. A standard such as "ISO 9001" is only listed in `left_out`, because most texts name standards that nobody ingests (52).
- **A name that fits several versions of one document leads to the valid one.** The day is the one of the last ingestion, because the edges are only written then (52).
- **If a model and the text name the same document, the relation has `method: text`**, because the text is the stronger proof (52).
- **A mention is left out of the words for the model if the documents have another relation**, and at most ten mentions are named. A long text can mention hundreds, and each question would pay for them (69).
- **The limit `context_max_chars` is 120,000 characters by default.** The 20 chunks of the `ParagraphChunker` can have about 96,000, so the default cuts none of them off. The hits come first, then neighbours, references and wider steps (71).
- **The steps of `widen` are read one after the other**, and texts in groups of 50, so a long document is not read beyond the limit (71).
- **With `only=`, a reference does not lead to another document**, because the question has chosen its documents (73).
- **A section without a text of its own stands for the sections in it**, up to two levels deep, if a reference leads to it (73).
- **A chunk has `text` and `own_text`.** The search uses `text`, which has the description behind its mark. Everything that needs a proof uses `own_text`, which is what the document says. A mark alone would not be safe, because a chunk can be cut or joined (47).
- **The extractor gets a chunk whose text is already without the description.** So an extractor of an application is safe too, and `extract_missing()` reads the same text from the graph (47).
- **A chunk without a text of the document counts as `done`** without a call of the model (47).
- **A chunker that only sees text gets no descriptions**, because it could cut the mark off. They are on the element then (47).
- **A picture that cannot be described is listed in `left_out`, not in `failed`.** The document keeps all its text, so the new version replaces the old one (45). Only if the new version has no other text, the stored one stays, because a failed request must not remove a document (35).
- **A list takes no entry from a description.** `ChunkHit` has `own_text` too, and the check for missing entries reads only this text (47).
- **Tables and pictures in a page header or footer are left out.** Docling marks them like the running text there, and only the text had a role for it (8).
- **FalkorDB, ArcadeDB and AGE refuse an address that asks for TLS.** The settings cannot ensure it there, and the password would go through the network as plain text.
- **Equal pictures with the same caption and headings are described once**, because a logo can be on every page (45).
- **One picture counts as 1,000 tokens for the budget.** This is an estimate, because each provider counts in another way (45).
- **An argument `describer=` turns the descriptions on**, also without the setting (45).
- **The adapters share the meaning of the errors of a model** in `adapters/_model_errors.py`.
- **Runewright is changed only in a git worktree**, because another chat works in its main checkout.
- **The extra of requirement 77 is `runic-rag[communities]`**, because `runic.rag` is a package of its own since the split of `spec/16`. The setting is a group, `RUNIC_RAG_COMMUNITIES__ENABLED`, like all other settings.
- **`communities.min_size` is 3 and `max_size` is 10.** Two things with one relation say little. The values are not measured.
- **A dry run names the largest number of model calls**, because the cache key of a large community holds the summaries of its parts, which a dry run does not have (82).
- **The summaries are compared in Python.** There are few of them, and then every backend ranks them alike. No vector index of a backend is used for them (86).
- **A build drops a community whose document or chunk was removed while it ran**, and marks the others as outdated (85).
- **Each ingestion that writes something marks the communities as outdated**, also one of an unchanged text (85).
- **The diagrams `ingest.svg` and `ingest-query.svg` stay as they are**, because an ingestion never builds communities. There is no new check in `gaps.py` for them.
- **`graphs()` shows at most three chunks for each thing**, those of the answer first (74).

## Todos for later phases

- `spec/docs/` was brought up to date after the commit of phase 3 (2026-12-29).
- Phase 12: Runewright needs the new reserved names, including `elements`, `many_things`, `related_documents`, `document_names`, `referenced_elements`, `referenced_sections` and `own_text`.
- Phase 12: Runewright needs the grouped settings, e.g. `settings.retrieval.top_k`. A prototype there imports `services.ingestion._embedded`, which is a method now. The ports have new arguments, which are `without` for `ChunkSearch` and `source` for `Writer`.
- Phase 12: Runewright needs the field `document_relation` in its own checks before it can propose it (65).
- Phase 11: `spec/16` removed `packages/runic-rag-docling`, so its last release (20) can no longer be built from this repository. Version 0.4.1 on PyPI still asks for the removed extra `runic-py[graphrag]`. Decide whether to publish a last version that only points to `runic-docling`, or to yank it.

## Not checked yet

- No real model has described a picture yet. The tests use a scripted one, because a call costs money. The quality of the descriptions belongs to the evaluation in phase 11.
- The two Neptune backends need an AWS account and are not tested.
- Phase 1 changed the words in the prompts for the model. The effect on the quality of the answers is not measured. This belongs to the evaluation in phase 11.
- The server mode was only tested against a server in the tests, never against a real `docling-serve`.
- Docling has only converted two small PDF files in this work. Try real manuals before the release.
- The handling of model errors was only tested with a scripted model, never with a real provider.
- Communities were built with a real model only for the three pages of the pump station. The quality of the summaries and the cost for a large collection are not measured.
- A build of a large graph is not measured. It reads all entities and relations into memory.
- The effect of the title in the embedding is not measured. This belongs to the evaluation in phase 11 (43).
- Each question reads the title, the version and the relations of all documents, and each ingestion compares them. With 5,000 documents in an embedded FalkorDB, both took about 85 ms on 2026-12-30. With the names in the texts, an ingestion took 0.34 s in the same test, and 3.2 s if the new title is a word that stands in every text. Other databases and larger graphs are not measured.
- The suggestions from an ontology file were only tested with a scripted model. How often a real model reads such a statement correctly is not known.
- The words that announce a reference were chosen by hand and only tried with invented texts. How many references of real contracts and manuals they find is not measured.

## Rules that are easy to forget

- Commit only when the user asks for it. Do not push without being asked.
- Do not use the `OPENAI_API_KEY` of the environment without asking.
- Do not copy customer documents or question sets into the repository.
- Write the test first and see it fail.
- Update the docs, the skills in `skill/` and `docs/upgrading.md` together with the code.
- Render every changed diagram and look at it.
- `store.py` and `services/ingestion.py` are near the limit of 1,000 lines, so put new code into new modules.
