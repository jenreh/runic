"""What every group of settings has in common."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from appkit_commons.configuration.base import BaseConfig
from dotenv import dotenv_values
from pydantic import Field, SecretStr
from pydantic_settings import SettingsConfigDict

__all__ = [
    "PREFIX",
    "SettingsSection",
    "environment_field",
    "reveal_secret",
    "section_config",
]

PREFIX = "RUNIC_RAG_"


def section_config(group: str) -> SettingsConfigDict:
    """Return the config of a group, read from ``RUNIC_RAG_<GROUP>__<FIELD>``."""
    return SettingsConfigDict(
        env_prefix=f"{PREFIX}{group}__",
        env_nested_delimiter="__",
        extra="ignore",
        case_sensitive=False,
    )


class SettingsSection(BaseConfig):
    """One group of settings; ``secret:<name>`` values come from the secret store."""


def environment_field(
    variable: str, convert: Callable[[str], Any] = str, default: Any = None
) -> Any:
    """Return a field that falls back to *variable*, also from ``.env``.

    A provider uses it for the variable that its own client reads.
    """

    def value() -> Any:
        found = os.environ.get(variable) or dotenv_values(".env").get(variable)
        return convert(found) if found else default

    return Field(default_factory=value)


def reveal_secret(secret: SecretStr | None) -> str:
    """Return the plain value of *secret*, or ``""`` when it is unset."""
    return secret.get_secret_value() if secret is not None else ""
