"""What an ingestion has written, and what it could not read."""

from __future__ import annotations

import random
from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict, Field

from runic.rag.core.domain import FailedChunk, LeftOut, ReadFact

__all__ = ["IngestionReport"]


class IngestionReport(BaseModel):
    """Counts of graph elements produced by one ingestion.

    The numbers reflect what was *written* this run: ``chunks`` persisted,
    distinct ``entities`` upserted (after resolution), ``relations`` edges
    created, and ``mentions`` provenance edges linking chunks to entities.
    ``left_out`` lists what was read but not written, with the reason, and
    ``facts`` lists the values and relations that were written.

    ``failed`` lists the chunks that the model could not read.  The document is stored
    without their facts, except if a complete version of it is in the graph.  Then that
    one stays, ``old_version_kept`` is true and all numbers are 0.  The stored version
    also stays if the new one has nothing but pictures that could not be described.

    ``missing_documents`` lists the documents that this one names and that are not in the
    graph: the sources in its relations, and the titles in its text, e.g. "Contract B".
    The relation is created as soon as they are ingested.
    """

    model_config = ConfigDict(frozen=True)

    chunks: int = 0
    entities: int = 0
    relations: int = 0
    mentions: int = 0
    left_out: list[LeftOut] = Field(default_factory=list)
    facts: list[ReadFact] = Field(default_factory=list, repr=False)
    failed: list[FailedChunk] = Field(default_factory=list)
    old_version_kept: bool = False
    missing_documents: list[str] = Field(default_factory=list)

    @property
    def complete(self) -> bool:
        """Whether the model has read every chunk."""
        return not self.failed

    @classmethod
    def total(cls, reports: Iterable[IngestionReport]) -> IngestionReport:
        """Return the sums and all entries of *reports*."""
        reports = list(reports)
        return cls(
            chunks=sum(report.chunks for report in reports),
            entities=sum(report.entities for report in reports),
            relations=sum(report.relations for report in reports),
            mentions=sum(report.mentions for report in reports),
            left_out=[item for report in reports for item in report.left_out],
            facts=[fact for report in reports for fact in report.facts],
            failed=[chunk for report in reports for chunk in report.failed],
            missing_documents=list(
                dict.fromkeys(s for report in reports for s in report.missing_documents)
            ),
        )

    def sample(self, count: int, *, seed: int | None = None) -> list[ReadFact]:
        """Return up to *count* random facts, to compare them with the document.

        Only an ingestion with an ontology file lists its facts.
        """
        chosen = random.Random(seed)  # noqa: S311 - not for security
        return chosen.sample(self.facts, min(count, len(self.facts)))
