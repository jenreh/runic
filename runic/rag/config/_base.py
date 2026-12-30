"""What every group of settings has in common."""

from __future__ import annotations

from appkit_commons.configuration.base import BaseConfig
from pydantic import SecretStr
from pydantic_settings import SettingsConfigDict

__all__ = ["PREFIX", "SettingsSection", "reveal_secret", "section_config"]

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


def reveal_secret(secret: SecretStr | None) -> str:
    """Return the plain value of *secret*, or ``""`` when it is unset."""
    return secret.get_secret_value() if secret is not None else ""
