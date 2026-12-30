"""Build and change settings in tests by the short names of single values."""

from __future__ import annotations

from typing import Any

from runic.rag.core.config import RagSettings
from runic.rag.core.config._moved import MOVED

# One account or server for both models, as most tests need it.
_BOTH_MODELS = {
    "openai_api_key": "embedding.api_key",
    "openai_base_url": "embedding.base_url",
    "ollama_base_url": "embedding.base_url",
}


def grouped(**values: Any) -> dict[str, Any]:
    """Return *values* as arguments of ``RagSettings``, e.g. ``top_k`` in its group."""
    arguments: dict[str, Any] = {}
    for name, value in values.items():
        if name not in MOVED:
            arguments[name] = value
            continue
        places = [MOVED[name]]
        if name in _BOTH_MODELS:
            places.append(_BOTH_MODELS[name])
        for place in places:
            group, field = place.split(".")
            arguments.setdefault(group, {})[field] = value
    return arguments


def changed(settings: RagSettings, **values: Any) -> RagSettings:
    """Return a copy of *settings* with *values* set."""
    update = {
        name: getattr(settings, name).model_copy(update=value)
        if name in type(settings).model_fields and isinstance(value, dict)
        else value
        for name, value in grouped(**values).items()
    }
    return settings.model_copy(update=update)
