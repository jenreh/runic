# appkit-rag

An example of an application that uses `runic.rag` with
[appkit-commons](https://pypi.org/project/appkit-commons/). One YAML file configures
everything: Claude Sonnet 5.6 reads the documents and answers the questions, OpenAI
computes the embeddings, and FalkorDB stores the graph.

It is a project of its own with its own `pyproject.toml` and environment. You can copy the
folder as a start for your application.

| File | What it holds |
| --- | --- |
| `configuration/config.yaml` | Models, database, limits and the names of the secrets |
| `configuration/logging.yaml` | The log, which goes to stderr |
| `src/appkit_rag/configuration.py` | `AppConfig` with one section for each package of runic |
| `src/appkit_rag/main.py` | The commands `ingest` and `ask` |
| `documents/` | Two short texts to try it with |

## Run it

You need [uv](https://docs.astral.sh/uv/), Docker, and a key for each of Anthropic and OpenAI.
Run all commands in this folder, because appkit looks for `configuration/` in the working
directory.

Create the file for your keys and enter them:

```bash
cp .env.example .env
```

Start the database:

```bash
docker compose up -d --wait
```

Read the documents into the graph. This calls both providers and costs a little money:

```bash
uv run appkit-rag ingest
```

Ask a question:

```bash
uv run appkit-rag ask "What did Ada Lovelace write about the Analytical Engine?"
```

## Configuration

`config.yaml` holds three sections of runic under `app`:

```yaml
app:
  rag:
    llm:
      provider: anthropic
      model: claude-sonnet-5-6
    embedding:
      provider: openai
      model: text-embedding-3-small
      dim: 1536
  anthropic:
    api_key: secret:anthropic-api-key
  openai:
    api_key: secret:openai-api-key
```

`configure()` registers each section in the service registry of appkit. `runic-anthropic` and
`runic-openai` take their accounts from there.

- **Secrets.** `secret:anthropic-api-key` is a name and not the key. By default, appkit reads
  the variable `anthropic-api-key` or `ANTHROPIC_API_KEY`, also from `.env`. The variable `SECRET_PROVIDER` chooses
  another store, for example `macos`, `azure` or `aws_ssm`. `.env.example` sets it to
  `local`, which means the variables.
- **Variables.** A variable wins over the file. Its name is the path in the file with two
  underscores between the levels, for example `APP__RAG__DATABASE__HOST`.
- **Profiles.** With `PROFILES=local`, as in `.env.example`, the values in
  `configuration/config.local.yaml` win over those in `config.yaml`. For another environment,
  add a file such as `config.prod.yaml` and set `PROFILES=prod`.
- **Another embedding model.** Change `model` and `dim` together. Then use a new `graph` and
  read the documents again.

All settings are in the
[configuration reference](https://github.com/jenreh/runic/blob/main/docs/rag/configuration.md).

## Read PDF, Word and Markdown files

Without a reader, runic reads `.txt` files only. For other files, add `runic-docling`. It
brings PyTorch, which needs a lot of disk space. Inside this repository:

```bash
uv add --editable ../../packages/runic-docling
```
