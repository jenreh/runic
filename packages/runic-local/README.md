# runic-local

Embeddings and reranking on your own machine for
[runic-rag](https://pypi.org/project/runic-rag/), with
[sentence-transformers](https://www.sbert.net). It needs no API key.

```bash
pip install runic-local
```

Then choose it with `RUNIC_RAG_EMBEDDING__PROVIDER=sentence-transformers`. It needs
no configuration of its own. The classes are in `runic_local`.

Documentation: <https://runic.rehpoehler.de>
