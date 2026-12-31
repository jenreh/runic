"""Lists the documents, and stores what they are for each other.

The property ``document_relations`` of a document holds its relations, and the edges are
created from it after each change.  So the documents can come in any order, and an edge
is there again after its target was removed and ingested again.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from runic.rag.core.domain import Annex, DocumentRelation, StoredDocument
from runic.rag.core.exceptions import ConfigError
from runic.rag.documents.references import TitleIndex, with_titles
from runic.rag.versions.metadata import metadata_fields
from runic.rag.versions.ports import DocumentStore, DocumentWriter
from runic.rag.versions.relations import (
    FoundRelations,
    find_relations,
    stored_relations,
    with_stated,
)
from runic.rag.versions.scope import as_day
from runic.rag.versions.validity import DocumentsOnDay, check_relations

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import date

    from runic.rag.core.domain import DocumentName, DocumentStatement
    from runic.rag.core.ports import GraphStore, Writer
    from runic.rag.documents.content import ContentLayer
    from runic.rag.ontology.file import OntologyFile

log = logging.getLogger(__name__)

__all__ = ["DocumentService"]

_NO_RELATIONS = "This store cannot store relations between documents."


class DocumentService:
    """The documents of a graph and the relations between them."""

    def __init__(self, store: GraphStore, spec: OntologyFile | None) -> None:
        self._store = store
        self._spec = spec
        # The relations of the ontology that are also ones between documents.
        self._kinds = spec.document_relations() if spec else {}

    # ── For an application ──────────────────────────────────────────────────

    def listed(self, as_of: date | str | None = None) -> list[StoredDocument]:
        """Return all documents as they are on the day *as_of*, sorted by source."""
        fields = [field.name for field in metadata_fields(self._spec, "document")]
        documents = self._documents_with(fields)
        there = DocumentsOnDay(documents, as_day(as_of))
        found = self._find(documents, self._names())
        return [
            document.model_copy(
                update={
                    "annexes": [
                        Annex(
                            source=annex,
                            taken_over_from=stated_for
                            if stated_for != document.source
                            else None,
                        )
                        for annex, stated_for in sorted(
                            there.annexes_of(document.source).items()
                        )
                    ],
                    "missing": found.missing_for(document.source),
                }
            )
            for document in there.described()
        ]

    def relate(self, source: str, kind: str, target: str) -> bool:
        """State or confirm a relation; return whether *target* is in the graph."""
        new = DocumentRelation(kind=kind, target=target)
        self._require(source)
        self.check(source, [new])
        with self._store.writer() as writer:
            others = [r for r in _stored(writer, source) if not _is(r, kind, target)]
            found = self.store(writer, source, [*others, new])
        return target in found.relations

    def unrelate(self, source: str, kind: str, target: str) -> bool:
        """Take a relation back or reject it; return whether there was one."""
        self._require(source)
        with self._store.writer() as writer:
            stored = _stored(writer, source)
            there = [r for r in stored if _is(r, kind, target)]
            if all(relation.review == "rejected" for relation in there):
                return False
            rejected = DocumentRelation(kind=kind, target=target, review="rejected")
            others = [r for r in stored if not _is(r, kind, target)]
            self.store(writer, source, [*others, rejected])
        return True

    def _require(self, source: str) -> None:
        if all(document.source != source for document in self._documents_with([])):
            raise ValueError(f"The document {source} is not in the graph.")

    def _documents_with(self, fields: Sequence[str]) -> list[StoredDocument]:
        if not isinstance(self._store, DocumentStore):
            raise ConfigError(_NO_RELATIONS)
        return self._store.documents(fields)

    def _names(self) -> dict[str, list[DocumentName]]:
        store = self._store
        return store.document_names() if isinstance(store, DocumentStore) else {}

    # ── For an ingestion ────────────────────────────────────────────────────

    def check(self, source: str, relations: Sequence[DocumentRelation]) -> None:
        """Raise a :class:`ValueError` if *source* cannot have one of *relations*.

        It cannot lead back to *source*, and runic itself finds the suggestions.
        """
        for relation in relations:
            if relation.review == "open":
                raise ValueError(
                    f"{source} {relation.kind} {relation.target} is only a suggestion. "
                    "Pass it after a person has confirmed it."
                )
        if relations:
            stored = {d.source: d.relations for d in self._documents_with([])}
            check_relations(source, relations, stored)

    def with_stored(
        self, writer: Writer, source: str, stated: Sequence[DocumentRelation]
    ) -> list[DocumentRelation]:
        """Return the *stated* relations of *source*, and those that stay."""
        return with_stated(_stored(writer, source), stated)

    def store(
        self, writer: Writer, source: str, relations: Sequence[DocumentRelation]
    ) -> FoundRelations:
        """Store the *relations* of *source*, and return those of all documents."""
        if isinstance(writer, DocumentWriter):
            writer.set_document_relations(source, relations)
        return self.refresh(writer)

    def read_names(self, writer: Writer, layer: ContentLayer) -> None:
        """Store which documents the text of a new one names, and which name this one.

        A title can only be found if its document is in the graph.  So the text of the new
        document is searched for all titles, and all other texts for its title.
        """
        if not isinstance(writer, DocumentWriter):
            return
        titles = {d.source: d.title for d in writer.documents([])}
        index = TitleIndex(titles.values())
        source, title = layer.document["source"], layer.document["title"]
        texts = {chunk.id: chunk.document_text for chunk in layer.chunks}
        writer.set_document_names(
            source, with_titles(layer.names, texts, index, own=title)
        )
        stored = writer.document_names()
        for other, chunks in writer.chunks_like(title).items():
            if other != source and other in titles:
                names = stored.get(other, [])
                new = with_titles(names, chunks, index, own=titles[other])
                if new != names:
                    writer.set_document_names(other, new)

    def find_again(self) -> None:
        """Find the relations of all documents again after a change of the facts."""
        if not self._kinds:
            return
        with self._store.writer() as writer:
            self.refresh(writer)

    def refresh(self, writer: Writer) -> FoundRelations:
        """Find the relations of all documents again, and link the documents.

        Call it after each change, because every document can be the one that another
        one names.  Only what differs is written.
        """
        if not isinstance(writer, DocumentWriter):
            return FoundRelations()
        documents = writer.documents()
        statements = writer.document_statements(self._kinds) if self._kinds else []
        found = self._find(documents, writer.document_names(), statements)
        for document in documents:
            relations = found.relations[document.source]
            if relations != stored_relations(document):
                writer.set_document_relations(document.source, relations)
        writer.link_documents(found.links())
        return found

    @staticmethod
    def _find(
        documents: Sequence[StoredDocument],
        names: Mapping[str, Sequence[DocumentName]],
        statements: Sequence[DocumentStatement] = (),
    ) -> FoundRelations:
        return find_relations(documents, statements, names, today=as_day(None))


def _stored(writer: Writer, source: str) -> list[DocumentRelation]:
    if not isinstance(writer, DocumentWriter):
        return []
    return writer.document_relations(source)


def _is(relation: DocumentRelation, kind: str, target: str) -> bool:
    return (relation.kind, relation.target) == (kind, target)
