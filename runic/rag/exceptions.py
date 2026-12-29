"""Exception hierarchy for the runic.rag Graph-RAG SDK."""

from __future__ import annotations

from pathlib import Path

__all__ = [
    "BudgetExceededError",
    "ConfigError",
    "CorrectionError",
    "OntologyError",
    "RagError",
    "ReadingError",
]


class RagError(Exception):
    """Base class for all runic.rag errors."""


class BudgetExceededError(RagError):
    """Raised when a cost budget (LLM calls or tokens) is exceeded."""


class ConfigError(RagError):
    """Raised when configuration is missing or invalid."""


class CorrectionError(RagError):
    """Raised when a file with corrections has a wrong entry."""


class OntologyError(RagError):
    """Raised when an ontology file cannot be read or breaks a rule."""


class ReadingError(RagError):
    """Raised when a file cannot be read, with its name and the reason."""

    def __init__(self, path: str | Path, reason: str) -> None:
        super().__init__(f"{Path(path).name} cannot be read: {reason}")
