---
type: safety
sources:
  - packages/runic-rag/runic/rag/documents
  - packages/runic-rag/runic/rag/extraction
  - packages/runic-rag/runic/rag/ingestion
  - packages/runic-rag/runic/rag/retrieval
  - packages/runic-rag/runic/rag/core/concurrency.py
  - packages/runic-rag/runic/rag/core/text.py
  - packages/runic-rag/runic/rag/ingestion
  - packages/runic-rag/runic/rag/retrieval
  - packages/runic-rag/runic/rag/corrections
  - packages/runic-rag/runic/rag/versions
  - runic/migrate
  - runic/ogm/session
  - runic/cypher.py
---

# Safety and risks

`runic.rag` calls models for single tasks. The calls return data; none of them has tools or acts on its own. Code decides what is written.

## Permission model
<!-- section: permission-model -->

| Model call | Reads | Returns | Effect |
| --- | --- | --- | --- |
| Extraction (with or without ontology) | Chunk text, its section path, and with an ontology the subject | Entities and relations | Written to the graph after the checks of the code |
| Embedding | Chunk texts, entity texts, questions | Vectors | Stored in the graph and the cache |
| Theme keywords (hybrid mode) | The question | Keywords | Chooses what is searched |
| Question planning (ontology file) | The question | Kind, types and relations from fixed lists | Chooses what is searched |
| List answers | The question, chunks and entries | Selected rows | Shapes the answer |
| Answer synthesis | The question and the retrieved context | Text with citations | Returned to the caller |

Database access uses the credentials the application supplies. runic adds no authorization of its own: whoever can call the facade can read the whole graph. `only=` restricts a search, but the application has to set it; it is not access control. Leaving out outdated documents is no access control either, because `include_outdated=True` returns them.

The `runic` command line runs `env.py` and revision scripts as Python with the rights of the caller. Treat revision files like any other code.

## Confirmation for irreversible actions
<!-- section: confirmation blocking -->

runic has no interactive confirmation prompts. The calling process has to guard destructive actions.

| Action | Guard today |
| --- | --- |
| `runic downgrade` across an `irreversible` revision | Refused without `--force` |
| Failed revision with `snapshot = True` | Restored from the snapshot (FalkorDB only) |
| `remove_document()` | None |
| Ingesting a changed document under the same `source` | None: the old version is replaced. A `source` of its own and `replaces=` keep it |
| `replaces=` with a wrong source | None: questions leave out a valid document until the new one is removed or states another source |

## Prompt injection and data leaks
<!-- section: injection-and-leaks blocking -->

Document text is untrusted input.

| Call that reads documents | Protection |
| --- | --- |
| Answer synthesis | Context in `<context>` tags, told to treat it as data; closing tags in the text are neutralised. The version and the successor of a document stand in the same tags |
| Extraction with an ontology file | Chunk, section headings and follow-up names in tags, told to treat them as data; closing tags in them are neutralised. The subject's name (by default the document title) and aliases stand quoted on one line each in the task, declared as only a name. Code checks every fact against the file before writing |
| Extraction without an ontology file | Chunk, section headings and the names of missing entities in tags, told to treat them as data; closing tags in them are neutralised. Entity types are constrained by the output schema; names, relation types and descriptions are free |
| Description of a picture (off by default) | Caption and section in tags, told to treat them and any text in the picture as data. The description is marked in the chunk, and no fact, quote or reference is taken from it |
| List reading | Told to treat tagged text as data; closing tags in it are neutralised |
| Question planning | **No data rule.** Up to a limit, document titles are offered as allowed values of the answer. Types and relations come from fixed lists; search words and the value are free text |

A prompt instruction lowers the risk but does not remove it. Code checks and fixed schemas limit what an injected text can change.

Data that leaves or stays:

- Text of documents and questions goes to the configured LLM and embedding providers. A local `sentence-transformers` model, and an Ollama server you run yourself, keep it on your infrastructure.
- Pictures only go to the LLM provider if the application sets `figures.describe` or passes a `describer`. They are never stored in the graph.
- The content cache (`cache_dir`, default `.cache/runic-rag`) holds the parsed document text, the pictures if descriptions are on, extraction results and embeddings as JSON files in clear. `remove_document()` does not delete cache files. Protect and clean the folder like the documents themselves.
- Secrets such as API keys and database passwords are typed as `SecretStr` in the settings.

## Logging and audit
<!-- section: logging -->

- runic logs through the standard `logging` module; it keeps no audit log of its own.
- Ingestion logs the `source`, counts and the reasons for what was left out.
- With `log_cypher` enabled, a session logs statements **with their parameters** at debug level. Parameters can contain personal data, so do not enable it in production.
- Each migration run can record who applied a revision (`installed_by`) and a checksum of the file.

## Escalation to humans
<!-- section: escalation -->

Nothing escalates on its own. Two places ask for a person: a correction that contradicts a new document value appears in the report, and `find_gaps()` lists facts without a source. Planned: document relations that wait for confirmation ([0031](../architecture/09-decisions/0031-ontology-only-suggests-document-relations.md)).
