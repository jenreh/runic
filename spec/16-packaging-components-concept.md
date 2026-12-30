# Split runic into installable components

Date: 2026-12-30. Status: implemented.

## Why

One distribution, `runic-py`, holds the mapper, the migrations and Graph-RAG. A user
of Graph-RAG installs Docling and torch, even without PDF files, and the model
providers are mixed into the pipeline. Each deployment should install only what it
uses.

## Goals

- A user picks the model provider and the document reader by installing a package.
- An install without a reader or a provider package does not pull in its libraries.
- Each package is a plugin and holds everything about its provider or reader: code,
  default models, environment variables and special cases.
- `from runic.rag import …` keeps working for everything that stays in `runic-rag`.

## Not in scope

- `runic-azure` (Azure Document Intelligence). Its name and place are reserved.
- Splitting `runic.ogm` from `runic.migrate`.

## Packages

| Distribution | Import | Holds | Third-party dependencies |
| --- | --- | --- | --- |
| `runic-py` | `runic.cypher`, `runic.ogm`, `runic.migrate` | Mapper, migrations, `runic` command | as today; backends stay extras |
| `runic-rag` | `runic.rag` | Pipeline, ontology, graph store, settings, ports and the contract for plugins | appkit-commons, pydantic-ai-slim, pydantic-settings, pyyaml. Extra `tables`: openpyxl |
| `runic-openai` | `runic_openai` | Chat models and embedders for OpenAI and Ollama | pydantic-ai-slim[openai] |
| `runic-anthropic` | `runic_anthropic` | Claude chat model | pydantic-ai-slim[anthropic] |
| `runic-local` | `runic_local` | `SentenceTransformerEmbedder`, `CrossEncoderReranker` | sentence-transformers, transformers |
| `runic-docling` | `runic_docling` | `DoclingReader`, `DoclingSettings`, local and `docling-serve` | docling |
| `runic-azure` (later) | `runic_azure` | Reader for Azure Document Intelligence | |

Every add-on depends on `runic-rag`, and `runic-rag` depends on `runic-py`. No add-on
depends on another one.

Typical installs:

```bash
pip install runic-rag runic-openai runic-docling
pip install runic-rag runic-local runic-anthropic
pip install runic-py
```

## Decisions

**Import paths.** `runic.rag` stays, and `runic/__init__.py` calls `pkgutil.extend_path`, so
`runic-py` and `runic-rag` share the package `runic`. Each add-on has an import root of its
own, e.g. `runic_openai`, like the packages of appkit. The import shows which distribution
the code is from, and no distribution adds modules to the package of another one.

**Local models** are the package `runic-local`. An earlier version of this concept kept
them in `runic-rag` behind the extra `local`, which left the code of one provider in the
core.

**Versions.** All distributions have the same version and are released together
from one `v*` tag. Each one pins the others with `==`.

**How the pipeline finds a plugin.** Each package has entry points in the groups
`runic.rag.chat_models`, `runic.rag.embedders` and `runic.rag.readers`. The name of the entry
point is the value of the setting (`llm.provider`, `embedding.provider`, `reader`), and the
object is a `ChatPlugin`, an `EmbedderPlugin` or a function that creates a reader.
`runic.rag` has no list of providers, only what is installed, and names none of them. So a
`ConfigError` lists the installed plugins and does not know the package of a missing one.

**Each package has its own configuration.** It is in `configuration.py` and is an independent
appkit-commons section with its own prefix, e.g. `OpenAISettings` with `RUNIC_OPENAI_*`. It
holds the key and the address. An application puts the sections side by side in its
`ApplicationConfig`, and each package gets its own one from the service registry, else from
its variables. `RagSettings` does not contain or pass them. It only chooses the provider, the
model and the dimension, which mean the same for every provider. The default model and its
dimension are in the plugin.

**The provider is always chosen.** There is no default, also if only one is installed,
because one package can add several and a wrong embedder makes a graph useless. A single
reader is used without a setting, because it is seldom that there are two.

**Dependency injection** uses the service registry of appkit-commons. `with_defaults()` takes a
port from its argument, else from the registry, else it builds the adapter of the plugin.
`load_settings()` and each package take their own section from the registry too.

**Without a reader package** plain text works. Any other file, Markdown too, raises a
`ReadingError`. The error comes when such a file is read,
not when `GraphRAG` is built.

**Old names.** `OpenAIEmbedder`, `OllamaEmbedder`, `SentenceTransformerEmbedder`,
`CrossEncoderReranker`, `DoclingReader` and `DoclingSettings` can only be imported from
their package. This is a breaking change, and the upgrade notes list the new paths.

**Old extras.** The extras `runic-py[graphrag*]` are removed without aliases. This is a
breaking change, and the upgrade notes list the packages to install instead.

**`runic-rag-docling`** is removed from the repository. `runic-docling` takes its place,
and there is no further release of the old name.

**Repository.** A uv workspace. `runic-py` stays at the root. Each new distribution is
`packages/<name>/` with its own `pyproject.toml`. An add-on has its code in `src/<import name>/`. Tests stay in
`tests/`. import-linter also checks that `runic.rag` does not import a plugin, and a test
checks that it does not name the models, variables or classes of one.

## To do on PyPI

The names `runic-rag`, `runic-openai`, `runic-anthropic`, `runic-local` and
`runic-docling` were free on 2026-12-30. A maintainer has to add a trusted publisher for each one before the
first release.

## Steps

1. Create the workspace and move `runic.rag` into `packages/runic-rag`.
2. Move the reader into `runic-docling`.
3. Move the providers into `runic-openai`, `runic-anthropic` and `runic-local`.
4. Extras, release tasks, the publish workflow and the removal of `runic-rag-docling`.
5. Install each combination from built wheels into an empty environment, in CI too.
6. Documentation, skills and architecture decisions. This replaces the part of
   decision 0026 that makes Docling part of the `graphrag` extra.

Each step ends with all tests passing.
