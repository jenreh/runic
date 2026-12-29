# Implementation plan for the automatic document structure

This file holds the state of the work and the open todos. The requirements are in [runic-rag-structure-concept.md](runic-rag-structure-concept.md), and the numbers in brackets below are the numbers of that file.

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
| 3 | Blocks, elements, next links, table headers | 21 to 28, 76 | Open |
| 4 | Reliable extraction, with and without an ontology | 29 to 41 | Open |
| 5 | Embedding text, metadata, versions, outdated documents | 42 to 44, 55 to 57, 62, 63, 66 to 68, 70 | Open |
| 6 | Annexes, own relations, suggestions from an ontology | 58 to 61, 64, 65, 69 | Open |
| 7 | References inside and between documents, widening | 49 to 54, 71 to 73 | Open |
| 8 | Figures | 45 to 48 | Open |
| 9 | The two graphs for a prompt | 74, 75 | Open |
| 10 | Communities | 77 to 89 | Open |
| 11 | Evaluation, release of runic, last release of the add-on | success criterion 17 | Open |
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
- **Runewright is changed only in a git worktree**, because another chat works in its main checkout.

## Todos for later phases

- Phase 3: change `ingest.svg` and `rag-graph-model.svg` again, because the new nodes belong there.
- Phase 11: raise the lower bound `runic-py[graphrag]>=0.11.0` in `packages/runic-rag-docling/pyproject.toml` to the new version of runic before the last release of the add-on.

## Not checked yet

- The tests against Neo4j, Memgraph, ArcadeDB, AGE and RelateDB have not run since phase 1, because Docker was not running. Run them before the pull request.
- Phase 1 changed the words in the prompts for the model. The effect on the quality of the answers is not measured. This belongs to the evaluation in phase 11.
- The server mode was only tested against a server in the tests, never against a real `docling-serve`.
- Docling has only converted two small PDF files in this work. Try real manuals before the release.
- The functions of `graspologic-native` are not tried yet (80).

## Rules that are easy to forget

- Commit only when the user asks for it. Do not push without being asked.
- Do not use the `OPENAI_API_KEY` of the environment without asking.
- Do not copy customer documents or question sets into the repository.
- Write the test first and see it fail.
- Update the docs, the skills in `skill/` and `docs/upgrading.md` together with the code.
- Render every changed diagram and look at it.
- `store.py` and `services/ingestion.py` are near the limit of 1,000 lines, so put new code into new modules.
