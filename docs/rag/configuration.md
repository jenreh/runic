# Configuration & deployment

`runic.rag` reads its entire runtime configuration from environment variables, validated into a single `RagSettings` object. This page is the reference: every `RUNIC_RAG_*` setting and its default, how to switch LLM/embedding providers and graph backends, how the schema is created in development versus production, and the `python -m runic.rag` CLI.

The configuration is built on [appkit-commons](https://pypi.org/project/appkit-commons/). Each setting is read from the variable `RUNIC_RAG_<GROUP>__<FIELD>`, with two underscores between the group and the field. Matching is **case-insensitive**. Values come from, highest first: the arguments, the environment, `.env` in the working directory and `configuration/config.yaml`. A value `secret:<name>` is taken from the secret store of appkit-commons. Note that appkit-commons loads `.env` when it is imported, and `.env` then wins over the variables of the shell; `PYTHON_DOTENV_DISABLED=1` turns that off.

Call `load_settings()` to get a validated `RagSettings`, or pass `RagSettings(...)` explicitly to set values in code.

```python
from runic.rag import RagSettings, load_settings

settings = load_settings()                 # reads .env + environment
settings = RagSettings(retrieval={"top_k": 20})  # or override fields directly
```

---

## Groups of settings

`RagSettings` holds one object for each concern. In code, you give a mapping or an
object for a group:

```python
from runic.rag import RagSettings

settings = RagSettings(
    llm={"provider": "ollama", "model": "qwen2.5"},
    embedding={"provider": "openai", "batch_size": 64},
    database={"graph": "my_app"},
)
```

A mapping is completed from the environment, so `database={"graph": "my_app"}` keeps
`RUNIC_RAG_DATABASE__HOST`. An object reads the environment when you create it.

| Attribute | Class | Holds |
| --- | --- | --- |
| `llm` | `LLMSettings` | `provider`, `model` |
| `embedding` | `EmbeddingSettings` | `provider`, `model`, `dim`, `query_prefix`, `document_prefix`, `context`, `batch_size` |
| `database` | `DatabaseSettings` | `backend`, `uri`, `host`, `port`, `database`, `graph`, `username`, `password`, `region`, `use_iam_auth` |
| `chunking` | `ChunkingSettings` | `size`, `overlap` |
| `extractor` | `ExtractionSettings` | `enabled`, `retries`, `gleaning_passes` |
| `figures` | `FigureSettings` | `describe` |
| `resolution` | `ResolutionSettings` | `threshold`, `tiebreak_low`, `tiebreak_high`, `llm_tiebreak` |
| `limits` | `LimitSettings` | `concurrency`, `requests_per_minute`, `max_llm_calls`, `max_tokens` |
| `retrieval` | `RetrievalSettings` | `top_k`, `max_hops`, `top_chunks` and the other settings of a question |

The classes are in `runic.rag.config`. `ontology_file`, `reader` and `cache_dir` are attributes of `RagSettings` itself.

### Settings of the providers

`RagSettings` only chooses the provider and the model. The key and the address are in the
configuration of the package that adds the provider. Each package has a section of its own,
with its own variables:

| Package | `llm.provider` | `embedding.provider` | Section | Variables |
| --- | --- | --- | --- | --- |
| `runic-openai` | `openai` | `openai` | `OpenAISettings` in `runic_openai` | `RUNIC_OPENAI_*` |
| `runic-openai` | `ollama` | `ollama` | `OllamaSettings` in `runic_openai` | `RUNIC_OLLAMA_*` |
| `runic-anthropic` | `anthropic` | | `AnthropicSettings` in `runic_anthropic` | `RUNIC_ANTHROPIC_*` |
| `runic-local` | | `sentence-transformers` | none, it needs no account | |
| `runic-docling` | | | `DoclingSettings` in `runic_docling` | `RUNIC_DOCLING_*`, see [Reading documents](./docling.md) |

This is not a fixed list. Every installed package can
[add a provider](./custom-ports.md#ship-an-adapter-as-a-plugin), also one of your own. To see
what is installed:

```python
from runic.rag.core.plugins import CHAT_MODELS, EMBEDDERS

print(sorted(CHAT_MODELS.installed), sorted(EMBEDDERS.installed))
```

You always choose the provider. Without one, `GraphRAG.with_defaults()` raises a
`ConfigError` that lists the installed providers, unless you pass the parts that need it.

### In an appkit application

Your application puts the sections of the packages that it uses side by side, and
`config.yaml` holds them under `app`:

```python
from appkit_commons.configuration.configuration import ApplicationConfig
from appkit_commons.registry import service_registry
from runic.rag import RagSettings
from runic_docling import DoclingSettings
from runic_openai import OpenAISettings


class AppConfig(ApplicationConfig):
    rag: RagSettings
    openai: OpenAISettings
    docling: DoclingSettings


service_registry().configure(AppConfig)
```

`configure()` registers each section under its own class. `load_settings()` returns your
`RagSettings`, and each package gets its own section from the registry. A package whose
section is not registered reads its variables.

runic also takes its parts from the registry. Register an object for a
[port](./custom-ports.md), and `GraphRAG.with_defaults()` uses it:

```python
from runic.rag import Embedder

service_registry().register_as(Embedder, MyEmbedder())
```

An argument of `with_defaults()` wins over the registry, and the registry wins over the
provider in the settings. This works for `Chunker`, `Extractor`, `Embedder`, `Synthesizer`,
`QuestionReader`, `DocumentReader` and `FigureDescriber`.

[examples/appkit-rag](https://github.com/jenreh/runic/tree/main/examples/appkit-rag) is a
complete project with a `config.yaml` for Claude and the embeddings of OpenAI.

---

## Settings reference

The tables list the variables. Their names do not depend on the groups above (the credential exceptions are noted). Defaults mirror `.env.example` exactly. Set `0` on the cost knobs to mean "unlimited".

### LLM

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_LLM__PROVIDER` | Chat provider for extraction + answer synthesis by the name of an [installed plugin](#settings-of-the-providers), e.g. `openai`, `ollama` or `anthropic` | none, you have to set it |
| `RUNIC_RAG_LLM__MODEL` | Chat model id | the default of the provider: `gpt-5.4-nano` for `openai`, `claude-haiku-5-5` for `anthropic`, none for `ollama` |

### Embeddings

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_EMBEDDING__PROVIDER` | Embedding provider by the name of an installed plugin, e.g. `openai`, `ollama` or `sentence-transformers` | none, you have to set it |
| `RUNIC_RAG_EMBEDDING__MODEL` | Embedding model id | the default of the provider: `text-embedding-3-small` for `openai`, `BAAI/bge-m3` for `sentence-transformers`, none for `ollama` |
| `RUNIC_RAG_EMBEDDING__DIM` | Embedding dimension — must match the model | the default of the provider: `1536` for `openai`, `1024` for `sentence-transformers`, none for `ollama` |
| `RUNIC_RAG_EMBEDDING__CONTEXT` | What is embedded together with the text of a chunk: `title_and_section` (the title of the document and the headings), `section` (only the headings) or `none`. Ingest your documents again after a change. | `title_and_section` |
| `RUNIC_RAG_EMBEDDING__BATCH_SIZE` | Max texts per embedding request at ingest (`<=0` → one request) | `128` |

### Model accounts

These settings belong to the packages of the providers. The chat model and the embedder of one
provider share its account.

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_OPENAI_API_KEY` | Key of OpenAI | `OPENAI_API_KEY` |
| `RUNIC_OPENAI_BASE_URL` | Address of an OpenAI-compatible server or gateway | the address of OpenAI |
| `RUNIC_OLLAMA_BASE_URL` | Address of Ollama | `OLLAMA_BASE_URL`, else `http://localhost:11434/v1` |
| `RUNIC_ANTHROPIC_API_KEY` | Key of Anthropic | `ANTHROPIC_API_KEY` |
| `RUNIC_ANTHROPIC_BASE_URL` | Address of a gateway for Claude | the address of Anthropic |

If the embedder needs another OpenAI account than the chat model, create it yourself:

```python
from runic.rag import GraphRAG, load_settings
from runic_openai import OpenAIEmbedder, OpenAISettings

settings = load_settings()
account = OpenAISettings(base_url="https://embeddings.example.com/v1")
rag = GraphRAG.with_defaults(
    settings=settings, embedder=OpenAIEmbedder(settings.embedding, config=account)
)
```

### Database

One group describes the database, whichever it is. A field that you do not set takes the
default of the backend.

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_DATABASE__BACKEND` | `falkordb`, `neo4j`, `memgraph`, `arcadedb`, `age`, `neptune`, `neptune_analytics` or `relatedb` | `falkordb` |
| `RUNIC_RAG_DATABASE__URI` | Address as a URI. `bolt://` and `neo4j://` connect without TLS, `bolt+s://` and `neo4j+s://` with TLS. FalkorDB, ArcadeDB and AGE refuse an address that asks for TLS. It wins over host and port | `None` |
| `RUNIC_RAG_DATABASE__HOST` | Host, for Neptune the endpoint. Neo4j connects with TLS, except to this computer | `localhost` |
| `RUNIC_RAG_DATABASE__PORT` | Port, also for a URI without one | FalkorDB `6379`, ArcadeDB `2424`, AGE `5432`, Neptune `8182`, Bolt `7687` |
| `RUNIC_RAG_DATABASE__DATABASE` | Database of the server | `neo4j`, `memgraph`, `runic_rag` (ArcadeDB) or `postgres` (AGE) |
| `RUNIC_RAG_DATABASE__GRAPH` | Graph (FalkorDB, AGE, Neptune), or the graph id of Neptune Analytics | `runic_rag` |
| `RUNIC_RAG_DATABASE__USERNAME` | User | `relate`, `root` (ArcadeDB), `postgres` (AGE), else empty |
| `RUNIC_RAG_DATABASE__PASSWORD` | Password or token | `None` |
| `RUNIC_RAG_DATABASE__REGION` | Region of Neptune | `None` |
| `RUNIC_RAG_DATABASE__USE_IAM_AUTH` | Sign the requests to Neptune with IAM | `true` |

A Neo4j address without a scheme connects with TLS, and one of Memgraph or RelateDB
without. If a Neo4j server on another computer has no TLS, give its address as `bolt://`.
FalkorDB and ArcadeDB send the password without TLS with these settings, so only use them
in a network that you trust. If the address asks for TLS, e.g. `rediss://` or `bolt+s://`,
runic raises a `ConfigError` for them and for AGE. To connect with TLS, create the driver
yourself and pass it to `GraphRAG.with_defaults()`.

### Ontology

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_ONTOLOGY_FILE` | The [ontology file](./ontology-file.md) of the project. Without it, the built-in types are used. | `None` |

### Chunking

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_CHUNKING__SIZE` | The size of a chunk. The default `BlockChunker` counts characters, and the `ParagraphChunker` counts tokens. | `1200` |
| `RUNIC_RAG_CHUNKING__OVERLAP` | How many tokens two neighbouring chunks share. Only the `ParagraphChunker` uses it. | `200` |

With an ontology file, its field `content.chunk_size` is used in place of the first setting.
To use the `ParagraphChunker`, pass `chunker=ParagraphChunker(settings)` to `with_defaults()`.

### Documents

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_READER` | The reader for files. You only need this if several are installed. `docling` comes from the package `runic-docling` and has [settings of its own](./docling.md#settings). Another package can [add a reader](./custom-ports.md#ship-an-adapter-as-a-plugin). | the installed reader |

### Extraction

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_EXTRACTOR__ENABLED` | Let the model read the entities and relations of every chunk. With `false`, runic only stores the structure and the embeddings, see [Without entities](./ingestion.md#without-entities). | `true` |
| `RUNIC_RAG_EXTRACTOR__RETRIES` | How often a request is sent again after a temporary error, e.g. a rate limit. The waits grow. | `5` |

### Figures

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_FIGURES__DESCRIBE` | Let the chat model describe the pictures of a document, see [Descriptions of pictures](./docling.md#descriptions-of-pictures). This costs money and sends the pictures to the provider. | `false` |

### Resolution

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_RESOLUTION__THRESHOLD` | Cosine similarity above which two mentions auto-merge | `0.92` |
| `RUNIC_RAG_RESOLUTION__TIEBREAK_LOW` | Lower bound of the ambiguous band | `0.82` |
| `RUNIC_RAG_RESOLUTION__TIEBREAK_HIGH` | Upper bound of the ambiguous band | `0.92` |
| `RUNIC_RAG_RESOLUTION__LLM_TIEBREAK` | Use an LLM to break ties inside the ambiguous band | `false` |

### Concurrency

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_LIMITS__CONCURRENCY` | Max concurrent LLM/embedding requests during ingest | `8` |
| `RUNIC_RAG_LIMITS__REQUESTS_PER_MINUTE` | Client-side rate limit (`0` = no limit) | `0` |

### Cost / budget

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_LIMITS__MAX_LLM_CALLS` | Hard cap on LLM calls per run (`0` = unlimited) | `0` |
| `RUNIC_RAG_LIMITS__MAX_TOKENS` | Hard cap on tokens per run (`0` = unlimited) | `0` |
| `RUNIC_RAG_EXTRACTOR__GLEANING_PASSES` | Extra extraction passes per chunk to raise recall. Each one is another LLM call per chunk | `1` with an [ontology file](./ontology-file.md), else `0` |
| `RUNIC_RAG_CACHE_DIR` | On-disk cache for LLM + embedding results | `.cache/runic-rag` |

### Retrieval

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_RETRIEVAL__MAX_HOPS` | Graph-expansion depth for the local walk | `2` |
| `RUNIC_RAG_RETRIEVAL__TOP_K` | Retrieval breadth (candidates fetched per source) | `10` |
| `RUNIC_RAG_RETRIEVAL__TOP_CHUNKS` | Chunks for the model | `20` |
| `RUNIC_RAG_RETRIEVAL__CHUNKS_PER_DOCUMENT` | Chunks that every document gets first if the question names none | `1` |
| `RUNIC_RAG_RETRIEVAL__CONTEXT_HITS` | How many of the best hits are shown with the text around them | `3` |
| `RUNIC_RAG_RETRIEVAL__CONTEXT_BEFORE`, `RUNIC_RAG_RETRIEVAL__CONTEXT_AFTER` | Chunks before and after such a hit | `1`, `1` |
| `RUNIC_RAG_RETRIEVAL__CONTEXT_PAGE`, `RUNIC_RAG_RETRIEVAL__CONTEXT_SECTION` | Show the whole page or section of such a hit | `false` |
| `RUNIC_RAG_RETRIEVAL__MAX_FACTS` | Relations for the model | `60` |
| `RUNIC_RAG_RETRIEVAL__PLAN_QUESTIONS` | Let the model plan each question in the mode `auto` (needs an ontology file) | `true` |
| `RUNIC_RAG_RETRIEVAL__MAX_LISTED` | Things or documents that the model reads at most for a complete list | `400` |
| `RUNIC_RAG_RETRIEVAL__TOP_COMMUNITIES` | Communities for the model in the mode `global` | `10` |

### Communities

See [Communities and graphs](./communities.md).

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_RAG_COMMUNITIES__ENABLED` | Allow `build_communities()` and the mode `global` | `false` |
| `RUNIC_RAG_COMMUNITIES__MAX_SIZE` | A community with more entities is split | `10` |
| `RUNIC_RAG_COMMUNITIES__MIN_SIZE` | A smaller community gets no summary | `3` |

The budget caps span the whole run — ingestion *and* the query path (extraction, high-level keyword extraction, synthesis) draw from the same `limits.max_llm_calls` / `limits.max_tokens` budget. If it is used up while the model reads the chunks, the remaining chunks [count as failed](./ingestion.md#if-the-model-fails). Every other call raises `BudgetExceededError`.

::: tip
Set `RUNIC_RAG_CACHE_DIR` to make re-ingestion cheap: re-running an unchanged document reuses cached LLM and embedding results instead of paying for them again.
:::

---

## Switching providers

The chat model and the embedder each have a provider, and neither follows the other. To run fully offline against [Ollama](https://ollama.com), choose it for **both**. If you only change `RUNIC_RAG_LLM__PROVIDER`, the embeddings still go to the other provider.

```bash
# Pull the models once:
ollama pull qwen2.5 && ollama pull nomic-embed-text

# Then point both providers at Ollama (.env or shell):
RUNIC_RAG_LLM__PROVIDER=ollama
RUNIC_RAG_LLM__MODEL=qwen2.5
RUNIC_RAG_EMBEDDING__PROVIDER=ollama
RUNIC_RAG_EMBEDDING__MODEL=nomic-embed-text
RUNIC_RAG_EMBEDDING__DIM=768
OLLAMA_BASE_URL=http://localhost:11434/v1
```

::: warning
`RUNIC_RAG_EMBEDDING__DIM` must match the embedding model — `1536` for `text-embedding-3-small`, `768` for `nomic-embed-text`. A mismatch surfaces as a vector-dimension error at query time, and changing the dimension after data exists means re-creating the vector index and re-embedding. Pick the dimension before you bootstrap.
:::

---

To use a Claude model, install `runic-anthropic` and `runic-local`. Anthropic has no
embedding model, so choose another provider for the embeddings, e.g. your own machine:

```bash
RUNIC_RAG_LLM__PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-replace-me
RUNIC_RAG_EMBEDDING__PROVIDER=sentence-transformers
```

## Local embeddings

The embedding provider is independent of the model provider. To run an open model
locally with OpenAI or Ollama, install `runic-local` and set:

```bash
RUNIC_RAG_EMBEDDING__PROVIDER=sentence-transformers
```

The default model is `BAAI/bge-m3` (MIT licence, multilingual, 1024 dimensions). For
German and English texts you can also use a model trained on German. It expects a prefix
in front of questions and documents:

```bash
RUNIC_RAG_EMBEDDING__MODEL=mixedbread-ai/deepset-mxbai-embed-de-large-v1
RUNIC_RAG_EMBEDDING__DIM=1024
RUNIC_RAG_EMBEDDING__QUERY_PREFIX="query: "
RUNIC_RAG_EMBEDDING__DOCUMENT_PREFIX="passage: "
```

The first run downloads the model, which needs a few gigabytes of disk space together
with PyTorch. If you change the model after you have ingested documents, ingest them
again into a new graph.

---

## Switching backends

`RUNIC_RAG_DATABASE__BACKEND` selects the graph store. FalkorDB (the default) and Neo4j use native vector + fulltext procedures and `relatedb` its `SEARCH` clause; `memgraph`, `arcadedb`, `age`, `neptune`, and `neptune_analytics` are also valid and fall back to a portable brute-force vector/fulltext path that works everywhere. The driverless path builds the driver for you from `settings.database.backend`:

```python
from runic.rag import GraphRAG, RagSettings

# FalkorDB on localhost — nothing else to wire.
rag = GraphRAG.with_defaults(settings=RagSettings())

# Neo4j — set the backend + connection in the environment or RagSettings.
rag = GraphRAG.with_defaults(
    settings=RagSettings(database={"backend": "neo4j", "uri": "bolt://localhost:7687", "username": "neo4j", "password": "secret"})
)
```

With `neo4j` and `relatedb`, a query is reduced to plain words before the fulltext search, so punctuation cannot be read as search operators. With `relatedb`, a vector index takes at most 4096 dimensions.

When you need control over the connection — a custom pool, an existing handle, or driver kwargs the facade does not set for you — construct the driver yourself with `create_driver` from `runic.ogm` and pass it in:

```python
from runic.ogm import create_driver
from runic.rag import GraphRAG, RagSettings

settings = RagSettings(database={"graph": "my_app"})
driver = create_driver("falkordb", **settings.database.connection())
rag = GraphRAG.with_defaults(driver, settings=settings)
```

::: info See also

- [OGM Quickstart](../ogm/quickstart.md) — `create_driver` and the driver/session model in full.
:::

---

## Schema lifecycle

The knowledge graph needs entity types and indexes — most importantly the vector index, whose dimension must equal `embedding.dim`. How you create them depends on the environment.

### Development

Call `bootstrap_schema()` once at startup. It is idempotent (safe on every run) and creates the vector index with the **real** `embedding.dim`:

```python
from runic.rag import GraphRAG, RagSettings

rag = GraphRAG.with_defaults(settings=RagSettings())
rag.bootstrap_schema()   # entity types + indexes, idempotent
```

::: warning
`bootstrap_schema()` raises `ValueError` if `embedding_dim <= 0` — a vector index cannot be created without a positive dimension. This is a precondition: set `RUNIC_RAG_EMBEDDING__DIM` to your model's real dimension before bootstrapping.
:::

### Production

For a tracked, replayable schema use `runic.migrate`: introspect the live graph into a baseline migration, then evolve it with hand-written revisions and gate CI on drift.

```bash
runic baseline    # introspect the graph -> a root migration
runic check       # CI gate: fail if models and graph have drifted
```

There is one gotcha to fix in the generated baseline. `SchemaManager.sync_schema` (and the introspection behind `runic baseline`) cannot know the embedding dimension, so it records vector indexes with a **placeholder dimension of 0**. `bootstrap_schema()` sidesteps this by always using the real `embedding.dim`; in a hand-written migration you must edit the generated root revision to set the vector dimension from `0` to the real value (e.g. `1536`) before applying it. See [schema](../migration/schema.md) for how index hints map to DDL across backends.

::: info See also

- [Migration](../migration/index.md) — versioned, replayable schema changes for production.
- [Schema management](../migration/schema.md) — `IndexManager` / `SchemaManager`, the vector-dimension placeholder, and per-backend DDL.
- [Migration Quickstart](../migration/quickstart.md) — `runic baseline`, revisions, and the `runic check` CI gate end to end.
:::

---

## CLI

`python -m runic.rag` is a thin wrapper over the facade verbs. It reads settings from the environment (including a local `.env`), wires the default adapter stack via `GraphRAG.with_defaults(settings=load_settings())`, and forwards to `bootstrap_schema()`, `ingest_document()`, `extract_missing()`, `build_communities()`, and `query()`.

```bash
python -m runic.rag bootstrap
# Schema bootstrapped.

python -m runic.rag ingest docs/whitepaper.pdf
# Ingested docs/whitepaper.pdf: 42 chunks, 88 entities, 61 relations, 130 mentions.

python -m runic.rag extract
# Read the missing chunks: 2 chunks, 5 entities, 3 relations, 6 mentions.

python -m runic.rag communities --dry-run
# Level 0: 4 communities
# Model calls: at most 4

python -m runic.rag query "Who founded the company and when?" --mode hybrid
# <synthesized answer text>
#
# Citations:
# - [chunk-3] docs/whitepaper.pdf
```

`ingest` reads all [file types](./docling.md#file-types) of `ingest_document()`. `--mode` is one of `auto` (default), `local`, `hybrid`, `chunks`, `list`, or `global` — any other value raises `ValueError`.

`extract` reads the chunks in the graph that have no entities yet, see [If the model fails](./ingestion.md#if-the-model-fails). It does not need the files.

`ingest` and `extract` end with the code 1 if the model could not read a chunk. They print each of these chunks with the reason to the error output.

`generate` turns an [ontology file](./ontology-file.md) into a Python package. It needs no database and no settings:

```bash
python -m runic.rag generate ontology.yaml pump_graph
python -m runic.rag generate ontology.yaml pump_graph --check   # for CI, writes nothing
```

`ingest --source S` stores the document under the name `S` instead of its path, e.g. for a file with a temporary name. runic recognizes a document by this name. If you ingest another file with the same name, it replaces the first one.

`ingest` also has `--replaces`, `--annex-of` and `--drops` for the [relations](./versions.md#state-other-relations) of the document. `relate` states, confirms or takes back a relation without an ingestion:

```bash
python -m runic.rag relate contract-b.pdf drops annex-c.pdf
python -m runic.rag relate contract-b.pdf drops annex-c.pdf --remove
```

---

## A .env example

Copy `.env.example` to `.env` and fill in your secrets. A minimal OpenAI + FalkorDB setup, with the Ollama local-mode block commented out:

```bash
# ── LLM + embeddings: choose both providers ─────────────────────────
RUNIC_RAG_LLM__PROVIDER=openai
RUNIC_RAG_LLM__MODEL=gpt-5.4-nano
RUNIC_RAG_EMBEDDING__PROVIDER=openai
# RUNIC_RAG_EMBEDDING__MODEL=text-embedding-3-small
# RUNIC_RAG_EMBEDDING__DIM=1536

# ── Credentials (unprefixed; required when provider=openai) ──────────
OPENAI_API_KEY=sk-replace-me

# ── Graph backend (FalkorDB default) ────────────────────────────────
RUNIC_RAG_DATABASE__BACKEND=falkordb
RUNIC_RAG_DATABASE__HOST=localhost
RUNIC_RAG_DATABASE__PORT=6379
RUNIC_RAG_DATABASE__GRAPH=runic_rag

# ── Cost control (0 = unlimited) ────────────────────────────────────
RUNIC_RAG_LIMITS__MAX_LLM_CALLS=0
RUNIC_RAG_CACHE_DIR=.cache/runic-rag

# ── Local mode: switch BOTH providers to Ollama (uncomment) ──────────
# RUNIC_RAG_LLM__PROVIDER=ollama
# RUNIC_RAG_LLM__MODEL=qwen2.5
# RUNIC_RAG_EMBEDDING__PROVIDER=ollama
# RUNIC_RAG_EMBEDDING__MODEL=nomic-embed-text
# RUNIC_RAG_EMBEDDING__DIM=768
# OLLAMA_BASE_URL=http://localhost:11434/v1
```

---

## A config.yaml example for appkit applications

An application that [holds the settings as a section](#in-an-appkit-application) writes
them under `app.rag` in `configuration/config.yaml`, next to the sections of the packages.
This file shows every setting of `runic-rag` and the account of OpenAI. Apart
from the API keys, the providers and the names of the application, the values are the defaults, so
you only keep what you change.

```yaml
profile: local

app:
  version: "1.0.0"
  name: my-app
  logging: logging.yaml

  rag:
    ontology_file: null          # path of your ontology file
    reader: null                 # null takes the installed one, e.g. docling
    cache_dir: .cache/runic-rag

    llm:
      provider: openai           # the name of an installed plugin
      model: gpt-5.4-nano

    embedding:
      provider: openai           # the name of an installed plugin
      model: text-embedding-3-small
      dim: 1536                  # must match the model
      query_prefix: ""
      document_prefix: ""
      context: title_and_section # title_and_section | section | none
      batch_size: 128

    database:
      backend: falkordb
      uri: null                  # e.g. bolt+s://db.internal:7687, wins over host and port
      host: localhost
      port: 6379
      database: null             # null takes the default of the backend
      graph: runic_rag
      username: null
      password: null             # e.g. secret:graph-password
      region: null               # Neptune
      use_iam_auth: true         # Neptune

    chunking:
      size: 1200
      overlap: 200

    extractor:
      enabled: true
      retries: 5
      gleaning_passes: null      # null: 1 with an ontology file, else 0

    resolution:
      threshold: 0.92
      tiebreak_low: 0.82
      tiebreak_high: 0.92
      llm_tiebreak: false

    limits:
      concurrency: 8
      requests_per_minute: 0     # 0 means unlimited, also below
      max_llm_calls: 0
      max_tokens: 0

    retrieval:
      max_hops: 2
      top_k: 10
      top_chunks: 20
      chunks_per_document: 1
      context_hits: 3
      context_before: 1
      context_after: 1
      context_page: false
      context_section: false
      widen: none                # none | section | chapter | document
      context_references: false
      context_max_chars: 120000  # 0 means unlimited
      max_facts: 60
      max_listed: 400
      plan_questions: true

  openai:                        # the section of runic-openai
    api_key: secret:openai-api-key
    base_url: null               # your own server or a gateway
```

`secret:<name>` reads the value from the secret store of appkit-commons. A file
`configuration/config.<profile>.yaml` changes single values for a profile that you name in
`PROFILES`. A variable also wins over the file, e.g. `APP__RAG__DATABASE__HOST`.

---

## Security notes

- **Secrets are `SecretStr`.** The `api_key` of each provider and `database.password` are masked in `repr()` and `model_dump()`. Read one with `reveal_secret(settings.database.password)` from `runic.rag.config`, which returns `""` when it is unset. Keep real values in `.env` or your secret store, never in code.
- **Use TLS outside local development.** For Neo4j, Memgraph and RelateDB, the address decides, so use `bolt+s://`. FalkorDB and ArcadeDB always connect without TLS with these settings, and an address that asks for it is an error. runic logs a warning for any cleartext `bolt://` connection to a non-loopback host. With these settings, `bolt+ssc://` is the same as `bolt+s://`, so runic checks the certificate. To skip the check, create the `BoltDriver` yourself.
- **Ingested documents are untrusted input.** The prompts for extraction, list answers and answers put document text into tags, e.g. `<chunk>` or `<context>`, and tell the model to treat it as data. This lowers the risk, but a poisoned document can still skew what is extracted or answered. Ingest only sources you trust, and review answers that drive actions.
- **The content cache trusts its directory.** `cache_dir` holds cached LLM results as JSON. Keep it writable only by the account that runs ingestion.

## Next steps

::: info See also

- [Quickstart](./quickstart.md) — the smallest end-to-end ingest-and-ask loop.
- [Retrieval & answers](./retrieval.md) — the retrieval modes and how answers are grounded.
- [Evaluating quality](./evaluation.md) — measure faithfulness and relevancy as you tune these knobs.
- [API Reference](./api.md) — `RagSettings`, `GraphRAG`, and the value objects in full.
- [Migration](../migration/index.md) — productionize the schema with versioned migrations.
:::
