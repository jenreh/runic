"""The default summarizer: a chat model through pydantic-ai."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from runic.rag.communities.domain import CommunityFacts, CommunitySummary
from runic.rag.core.concurrency import BudgetGuard, RateLimiter, estimate_tokens
from runic.rag.core.llm import build_agent
from runic.rag.core.model_errors import retry_later, translated_errors
from runic.rag.core.text import DATA_RULE, fenced

if TYPE_CHECKING:
    from pydantic_ai import Agent

    from runic.rag.core.config import RagSettings

log = logging.getLogger(__name__)

__all__ = ["PydanticAICommunitySummarizer"]

# Raise it if the texts below change, so that cached summaries are written again.
_PROMPT_VERSION = 1
_TASK = (
    "You describe one group of related things from a collection of documents. Give a "
    "short title that names what connects them, and a summary of at most 150 words. "
    "Use only what the text says, and name the most important things."
) + DATA_RULE


class PydanticAICommunitySummarizer:
    """Writes summaries with the chat model of the settings."""

    def __init__(
        self,
        settings: RagSettings,
        *,
        budget: BudgetGuard | None = None,
        agent: Agent[None, CommunitySummary] | None = None,
    ) -> None:
        self._settings = settings
        self._budget = budget or BudgetGuard()
        self._agent = agent
        self._rate_limiter = RateLimiter(settings.limits.requests_per_minute)
        self.fingerprint = (
            f"{settings.llm.provider}|{settings.llm.model}|{_PROMPT_VERSION}"
        )

    def summarize(self, facts: CommunityFacts) -> CommunitySummary:
        """Return the title and the summary for *facts*."""
        prompt = _prompt(facts)
        self._budget.check()
        self._rate_limiter.acquire()
        if self._agent is None:
            self._agent = build_agent(
                self._settings, output_type=CommunitySummary, system_prompt=_TASK
            )
        with translated_errors(self._settings, task="summarize communities"):
            run = self._agent.run_sync(
                prompt, capabilities=[retry_later(self._settings)]
            )
        # The answer is paid for, so it is counted and not refused.
        self._budget.spend(
            llm_calls=1,
            tokens=estimate_tokens(prompt) + estimate_tokens(run.output.summary),
        )
        return run.output


def _prompt(facts: CommunityFacts) -> str:
    sections = [
        ("parts", [f"{p.title}: {p.summary}" for p in facts.parts]),
        ("things", facts.entities),
        ("relations", facts.relations),
        ("quotes", facts.quotes),
    ]
    return "\n\n".join(
        fenced(tag, "\n".join(lines)) for tag, lines in sections if lines
    )
