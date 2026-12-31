"""How another distribution adds a model provider or a reader to ``runic.rag``.

A plugin is an entry point of its distribution.  The name of the entry point is the
value of the setting, e.g. ``llm.provider``.  The plugin has the default model and builds the
adapter for the chosen one.  It reads its key and address from a configuration of its own,
which the pipeline does not know.  There is no list of providers, only what is installed.

Reading the settings already loads the plugin, so its module must not import a large
library.  ``build`` does that.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from importlib.metadata import EntryPoint, entry_points
from typing import TYPE_CHECKING, Any

from runic.rag.core.config._base import PREFIX
from runic.rag.core.exceptions import ConfigError

if TYPE_CHECKING:
    from pydantic_ai.models import Model

    from runic.rag.core.config.models import EmbeddingSettings, LLMSettings
    from runic.rag.core.ports import Embedder

__all__ = [
    "CHAT_MODELS",
    "EMBEDDERS",
    "ChatPlugin",
    "EmbedderPlugin",
    "PluginGroup",
]


def _unchanged(output_type: Any) -> Any:
    return output_type


@dataclass(frozen=True, kw_only=True)
class ChatPlugin:
    """A provider of chat models.

    ``model`` is the default, and ``output_form`` says how the model is asked for a
    structured answer.
    """

    build: Callable[[LLMSettings], Model]
    model: str = ""
    output_form: Callable[[Any], Any] = _unchanged


@dataclass(frozen=True, kw_only=True)
class EmbedderPlugin:
    """A provider of embeddings.  ``model`` and ``dim`` are the defaults."""

    build: Callable[[EmbeddingSettings], Embedder]
    model: str = ""
    dim: int = 0


class PluginGroup[T]:
    """The installed plugins of one kind.

    *name* is the group of the entry points, and *setting* the variable that chooses one.
    """

    def __init__(self, name: str, kind: str, setting: str) -> None:
        self.name = name
        self._kind = kind
        self._setting = f"{PREFIX}{setting}"

    @cached_property
    def installed(self) -> dict[str, EntryPoint]:
        """The entry points by the name that the setting uses."""
        return {entry.name: entry for entry in entry_points(group=self.name)}

    def load(self, name: str) -> T:
        """Return the plugin, or raise a ``ConfigError`` that lists the installed ones."""
        if entry := self.installed.get(name):
            return entry.load()
        known = ", ".join(sorted(self.installed)) or "none"
        problem = (
            f"The {self._kind} {name!r} is not installed."
            if name
            else f"No {self._kind} is chosen."
        )
        raise ConfigError(
            f"{problem} Set {self._setting} to an installed one, or install the "
            f"package that adds it. Installed: {known}."
        )


CHAT_MODELS = PluginGroup[ChatPlugin](
    "runic.rag.chat_models", "chat model provider", "LLM__PROVIDER"
)
EMBEDDERS = PluginGroup[EmbedderPlugin](
    "runic.rag.embedders", "embedding provider", "EMBEDDING__PROVIDER"
)
