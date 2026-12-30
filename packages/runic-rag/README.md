# runic-rag

Graph-RAG on graph databases, built on [runic-py](https://pypi.org/project/runic-py/).
It is imported as `runic.rag`.

```bash
pip install runic-rag runic-openai runic-docling
```

`runic-openai` or `runic-anthropic` adds the models, `runic-docling` reads files that are
not plain text, and `runic-local` runs embeddings on your own machine. Each one is a
plugin with settings of its own. You choose the providers with `RUNIC_RAG_LLM__PROVIDER` and
`RUNIC_RAG_EMBEDDING__PROVIDER`, and you can write a plugin for another one.

Documentation: <https://runic.rehpoehler.de>
