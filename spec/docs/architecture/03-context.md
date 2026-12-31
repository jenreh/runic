---
type: context
sources:
  - runic/ogm/driver
  - packages/runic-rag/runic/rag/core/config
  - pyproject.toml
---

# Context and scope

## Context
<!-- section: context -->

runic is a library with a command line. It runs inside the caller's process and runs no server of its own.

![runic between applications, graph databases, model providers, Docling and files](../diagrams/context.svg)

| Partner | What crosses the boundary |
| --- | --- |
| Application | Imports `runic.ogm` and `runic.rag`. It supplies the connection settings and credentials. |
| Operator or CI | Runs `runic` (migrations) and `python -m runic.rag`. |
| Graph database | Cypher statements with parameters. The protocol differs per backend, see [supported drivers](https://runic.rehpoehler.de/en/latest/ogm/drivers.html). |
| LLM provider (OpenAI, Anthropic or Ollama) | Chunk text during extraction; questions and retrieved context during retrieval and answering. |
| Embedding provider (OpenAI, Ollama or a local model) | Chunk texts, entity texts and questions. With `sentence-transformers` the model runs locally. |
| Docling, or a `docling-serve` server | The document file. In server mode it is sent over HTTP. |
| Files | Revision scripts and `env.py`, the ontology file, the corrections file, table mappings and the content cache. |

The settings of the RAG layer are read from environment variables with the prefix `RUNIC_RAG_` and from `.env`. See the [configuration reference](https://runic.rehpoehler.de/en/latest/rag/configuration.html).

## Out of scope

- runic does not operate a database, a server or a user interface.
- runic does not authenticate or authorize the users of an application.
- Building an ontology is not part of runic; it reads one.
