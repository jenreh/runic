---
type: adr
title: "0037. Ship runic.rag and its add-ons as separate distributions"
sources:
  - packages
  - packages/runic-rag/runic/rag/core/plugins.py
  - scripts/lint_imports.py
  - scripts/check_installs.py
---

# 0037. Ship `runic.rag` and its add-ons as separate distributions

## Status
<!-- section: status -->

Accepted, 2026-12-30.

## Context
<!-- section: context -->

With one distribution and extras, every Graph-RAG user installed Docling and torch, also
without a single PDF file, and the code of all model providers was in the pipeline.

Options: more extras in one distribution, or one distribution for each part. Extras can
leave out libraries but not code, and a second reader or provider would grow the same
package.

## Decision
<!-- section: decision -->

The repository is a uv workspace with `runic-py`, `runic-rag`, `runic-openai`,
`runic-anthropic`, `runic-local` and `runic-docling`. `runic.rag` keeps its import path. Each
add-on has an import root of its own, e.g. `runic_openai`, and is a plugin: `runic.rag` finds it through its entry point (`core/plugins.py`) and has no list
of providers. The plugin has the default model and the special cases of its provider. The key and the address
are in the `configuration.py` of its package, an appkit-commons section of its own that the
package reads itself. `RagSettings` only chooses the provider and the model. No provider is a default. Settings and ports can also come from the service
registry of appkit-commons. All distributions have one version and pin each other. The extras `graphrag*` and `runic-rag-docling` are removed
without aliases.

## Consequences
<!-- section: consequences -->

- A deployment installs only the reader and the provider that it uses.
- Without `runic-docling`, only plain text can be read.
- A new provider or reader needs no change in `runic.rag`, also from another author.
- The classes of a plugin are imported from its own module, e.g. `runic_openai`.
- An application lists the sections of the packages that it uses next to `RagSettings`.
- The chat model and the embedder of one provider share its account.
- Every deployment has to choose its providers, also one that used the defaults before.
- The error for a missing provider lists the installed ones, but cannot name the package.
- Reading the settings loads the plugin, so its module must not import a large library.
- Old requirement files have to change. This is a breaking change.
- `runic` is in the folders of two distributions, so `scripts/lint_imports.py` merges them for
  import-linter, and ty lists all folders in `pyproject.toml`.
- Tests see every package installed, so `scripts/check_installs.py` tries the
  combinations from built wheels.
- Each new distribution needs its own trusted publisher on PyPI.
