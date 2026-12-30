"""What the reading of things and relations is called through."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from runic.rag.core.domain import Chunk, ExtractedEntity, Extraction, Subject
    from runic.rag.core.ports import VectorSearcher

__all__ = [
    "EntityResolver",
    "Extractor",
    "SubjectExtractor",
]


@runtime_checkable
class Extractor(Protocol):
    """Extracts entities and relations from a single chunk.

    Three errors have a meaning, and every other one stops the ingestion:

    * :class:`~runic.rag.core.exceptions.ExtractionError`: this chunk cannot be read.  The
      other chunks go on, and the document is stored without its facts.
    * :class:`~runic.rag.core.exceptions.BudgetExceededError`: no more calls are possible,
      so the remaining chunks count as failed.
    * :class:`~runic.rag.core.exceptions.ConfigError`: a person must change a setting, so
      nothing is stored.
    """

    def extract(self, chunk: Chunk, *, entity_types: list[str]) -> Extraction:
        """Return the :class:`~runic.rag.core.domain.Extraction` for *chunk*."""
        ...


@runtime_checkable
class SubjectExtractor(Protocol):
    """An extractor that knows what the document of a chunk is about.

    It raises the same errors as an :class:`Extractor`.

    ``fingerprint`` changes with everything that changes its answers, e.g. the
    model, the prompt or the ontology.  It is a part of the cache key.
    """

    fingerprint: str

    def extract_about(self, chunk: Chunk, subject: Subject) -> Extraction:
        """Return the entities and relations of *chunk*."""
        ...


@runtime_checkable
class EntityResolver(Protocol):
    """Decides the canonical identity for an extracted entity."""

    def canonical_key(self, entity: ExtractedEntity) -> str:
        """Return the deterministic canonical key for *entity*."""
        ...

    def find_duplicate(
        self, entity: ExtractedEntity, embedding: list[float], store: VectorSearcher
    ) -> str | None:
        """Return the canonical key of an existing duplicate, or None."""
        ...
