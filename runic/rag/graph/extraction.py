"""Reads which chunks have no entities yet, mixed into the graph store."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from runic.rag.core.domain import Chunk, Subject, UnreadDocument

__all__ = ["ExtractionReads"]

_UNREAD = ["failed", "off"]


class ExtractionReads:
    """Finds the chunks whose extraction has failed or was turned off."""

    _driver: Any

    def has_complete_document(self, source: str) -> bool:
        """Return whether a document is stored and all its chunks were read."""
        stored = self._driver.execute(
            "MATCH (d:ContentDocument {source: $source}) RETURN count(d) AS n",
            {"source": source},
        )
        unread = self._driver.execute(
            "MATCH (c:Chunk {source: $source}) WHERE c.extraction_status IN $unread "
            "RETURN count(c) AS n",
            {"source": source, "unread": _UNREAD},
        )
        return bool(stored.rows[0][0]) and not unread.rows[0][0]

    def unread_documents(self) -> list[UnreadDocument]:
        """Return the documents with chunks that have no entities yet."""
        rows = self._driver.execute(
            "MATCH (c:Chunk) WHERE c.extraction_status IS NOT NULL "
            "RETURN c.source AS source, c.extraction_status AS status, count(c) AS n",
            {},
        ).rows
        statuses: dict[str, set[str]] = defaultdict(set)
        for source, status, _ in rows:
            statuses[str(source)].add(str(status))
        unread = [s for s, found in statuses.items() if found & set(_UNREAD)]
        documents = self._driver.execute(
            "MATCH (d:ContentDocument) WHERE d.source IN $sources "
            "AND d.extraction_subject IS NOT NULL "
            "RETURN d.id AS id, d.source AS source, d.extraction_subject AS subject, "
            "d.ontology_version AS version",
            {"sources": unread},
        ).rows
        found = [
            UnreadDocument(
                id=str(key),
                source=str(source),
                subject=Subject.model_validate_json(str(subject)),
                ontology_version=str(version or ""),
                started="done" in statuses[str(source)],
            )
            for key, source, subject, version in documents
        ]
        return sorted(found, key=lambda document: document.source)

    def unread_chunks(self, source: str) -> list[Chunk]:
        """Return the chunks of a document that have no entities yet."""
        rows = self._driver.execute(
            "MATCH (c:Chunk {source: $source}) WHERE c.extraction_status IN $unread "
            "RETURN c.id AS id, coalesce(c.own_text, c.text) AS text, c.seq AS seq, c.title AS title, "
            "c.section_path AS section, c.page AS page, c.kind AS kind, "
            "c.language AS language ORDER BY seq",
            {"source": source, "unread": _UNREAD},
        ).rows
        return [
            Chunk(
                id=str(key),
                text=str(text),
                seq=int(seq),
                source=source,
                title=str(title or ""),
                # The path is what the model sees, so it need not be cut again.
                headings=(str(section),) if section else (),
                page=page,
                kind=str(kind or "text"),
                language=language,
            )
            for key, text, seq, title, section, page, kind, language in rows
        ]
