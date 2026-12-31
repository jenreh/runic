# runic-openai

The chat models and embedders of OpenAI and Ollama for
[runic-rag](https://pypi.org/project/runic-rag/).

```bash
pip install runic-openai
```

Then choose it with `RUNIC_RAG_LLM__PROVIDER` and `RUNIC_RAG_EMBEDDING__PROVIDER`, each `openai`
or `ollama`. Its configuration has two sections in `runic_openai`:

| Section | Variables | Fallback |
| --- | --- | --- |
| `OpenAISettings` | `RUNIC_OPENAI_API_KEY`, `RUNIC_OPENAI_BASE_URL` | `OPENAI_API_KEY` |
| `OllamaSettings` | `RUNIC_OLLAMA_BASE_URL` | `OLLAMA_BASE_URL` |

Documentation: <https://runic.rehpoehler.de>
