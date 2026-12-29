# runic-rag-docling

This package is not needed any more. [runic-py](https://pypi.org/project/runic-py/) reads PDF, Office, HTML and Markdown files with [Docling](https://github.com/docling-project/docling) itself, so everyone who uses `runic.rag` has the reader without an add-on.

This is the last release. It has no code and only raises an error that names the new place.

## How to move to runic-py

1. Remove `runic-rag-docling` from your project.
2. Install `runic-py` with the extra for your model provider, e.g. `runic-py[graphrag-openai]`.
3. Build the default stack with `GraphRAG.with_defaults()` in place of `build_graphrag()`. It uses Docling without any setup.
4. If you pass your own settings, use `reader=DoclingReader(DoclingSettings(...))`. Both classes are in `runic.rag`.

The [upgrade notes](https://runic.rehpoehler.de/en/latest/upgrading.html) list all changes.
