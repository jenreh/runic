# runic-anthropic

The Claude chat model for [runic-rag](https://pypi.org/project/runic-rag/).
Anthropic has no embedding model, so add `runic-local` or `runic-openai`.

```bash
pip install runic-anthropic
```

Then choose it with `RUNIC_RAG_LLM__PROVIDER=anthropic`, and an embedder with
`RUNIC_RAG_EMBEDDING__PROVIDER`. Its configuration is `AnthropicSettings` in `runic_anthropic`, with
the variables `RUNIC_ANTHROPIC_API_KEY` and `RUNIC_ANTHROPIC_BASE_URL`. The key can also be in
`ANTHROPIC_API_KEY`.

Documentation: <https://runic.rehpoehler.de>
