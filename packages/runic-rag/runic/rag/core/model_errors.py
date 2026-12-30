"""What each error of a chat model means for the ingestion."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from pydantic_ai.capabilities import RetryOnModelErrors
from pydantic_ai.exceptions import (
    AgentRunError,
    ModelAuthenticationError,
    ModelFeatureUnsupportedError,
    ModelNotFoundError,
    ModelQuotaExceededError,
    ModelSchemaTooComplexError,
)

from runic.rag.core.exceptions import BudgetExceededError, ConfigError, ExtractionError

if TYPE_CHECKING:
    from runic.rag.core.config import RagSettings

__all__ = ["reason_of", "retry_later", "translated_errors"]

# Seconds.  A provider often asks for a minute, and a longer wait is not tried again.
_LONGEST_WAIT = 90.0
_LONGEST_REASON = 300


def retry_later(settings: RagSettings) -> RetryOnModelErrors:
    """Try again after a temporary error, with growing waits."""
    return RetryOnModelErrors(
        max_attempts=settings.extractor.retries + 1, max_delay=_LONGEST_WAIT
    )


@contextmanager
def translated_errors(settings: RagSettings, *, task: str) -> Generator[None]:
    """Turn the errors of the model into those that the ingestion knows.

    *task* says what the model cannot do if it lacks a feature.
    """
    model = settings.llm.model
    try:
        yield
    except ModelAuthenticationError:
        # The answer of the provider can contain a part of the key.
        raise ConfigError(
            f"The provider refused the key for the chat model {model!r}. Check "
            f"the key of llm.provider={settings.llm.provider!r}."
        ) from None
    except ModelNotFoundError as exc:
        raise ConfigError(
            f"The provider has no chat model {model!r}. Check RUNIC_RAG_LLM__MODEL."
        ) from exc
    except (ModelFeatureUnsupportedError, ModelSchemaTooComplexError) as exc:
        raise ConfigError(
            f"The chat model {model!r} cannot {task}. Choose another one with "
            "RUNIC_RAG_LLM__MODEL."
        ) from exc
    except ModelQuotaExceededError as exc:
        raise BudgetExceededError("The quota of the provider is used up") from exc
    except AgentRunError as exc:
        raise ExtractionError(reason_of(exc)) from exc


def reason_of(exc: AgentRunError) -> str:
    """Return the message of *exc* in one short line."""
    return " ".join(exc.message.split())[:_LONGEST_REASON]
