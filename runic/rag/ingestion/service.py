"""Ingestion service — the Command side of the runic.rag CQRS-light split.

:class:`IngestionService` orchestrates the write pipeline (concept ADR-003):

1. **Chunk** the source text via the injected :class:`~runic.rag.documents.ports.Chunker`.
2. **Embed** all chunk texts in batched
   :meth:`~runic.rag.core.ports.Embedder.embed_batch` passes (``settings.embedding.batch_size``
   texts per request), then **extract** entities/relations from each chunk *in
   parallel* (ADR-016, see :mod:`runic.rag.extraction.chunk_extraction`). The entity texts in
   stage 3 are batched the same way. Every LLM/embedder request is rate-limited
   (:class:`~runic.rag.core.concurrency.RateLimiter`), counted against an optional
   :class:`~runic.rag.core.concurrency.BudgetGuard`, and memoised in a
   :class:`~runic.rag.core.concurrency.ContentCache` keyed by content hash so
   re-ingesting unchanged text skips the LLM/embedder entirely (cache hits never
   enter a batch).
3. **Resolve** every extracted entity to a canonical key (deterministic key plus
   vector dedup against the store) so surface variants collapse onto one node.
4. **Write** single-threaded inside ONE :meth:`GraphStore.writer` unit of work
   (ADR-004/015): chunk nodes (with embeddings), the content layer, entity
   upserts (with embeddings), ``RELATES_TO`` edges, and ``MENTIONS`` provenance.
   Every write is a MERGE, so re-ingesting the same text produces no duplicates
   (idempotent).

With an ontology file, step 3 is the :class:`~runic.rag.extraction.facts.FactBuilder`: it
checks the extraction against the file, and each relation gets its own edge type.

``source`` is the identity of a document.  A changed text with a known source
replaces the old text, together with everything that only the old text supported.
A new version that should keep the old one needs a source of its own, and *replaces*
names the old source.

If the model fails for a chunk, the document is stored without the facts of this
chunk.  Only a complete version in the graph is never replaced by an incomplete one.

The service owns no backend knowledge; all collaborators are injected ports.
"""

from __future__ import annotations

import logging
from functools import partial
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING, Any

from runic.ogm import Vector
from runic.rag.core.concurrency import (
    BudgetGuard,
    ContentCache,
    RateLimiter,
    estimate_tokens,
)
from runic.rag.core.domain import (
    DocumentRelation,
    FailedChunk,
    LeftOut,
    ParsedDocument,
    Subject,
)
from runic.rag.core.exceptions import ConfigError
from runic.rag.core.model_check import StoredModelCheck
from runic.rag.documents.content import (
    ContentLayer,
    build_content,
    embedding_text,
    locate_chunks,
    section_path,
    silent_figures,
)
from runic.rag.documents.figure_descriptions import FigureDescriptions, has_pictures
from runic.rag.documents.parsing import parse_text, read_document
from runic.rag.documents.ports import BlockSplitter
from runic.rag.documents.readers import make_reader
from runic.rag.extraction.chunk_extraction import ChunkExtraction, ExtractedChunks
from runic.rag.extraction.facts import FactBuilder, count_reasons
from runic.rag.extraction.tables import read_table
from runic.rag.ingestion.fact_writing import EntityFacts, TypedFacts
from runic.rag.ingestion.ports import ContentWriter, ExtractionStore
from runic.rag.ingestion.report import IngestionReport
from runic.rag.ontology.models import Chunk as ChunkNode
from runic.rag.ontology.ontology import Ontology
from runic.rag.versions.metadata import checked_metadata, metadata_fields
from runic.rag.versions.service import DocumentService
from runic.rag.versions.validity import REPLACES

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from runic.rag.core.config import RagSettings
    from runic.rag.core.domain import Chunk, ExtractionStatus, UnreadDocument
    from runic.rag.core.ports import Embedder, GraphStore, Writer
    from runic.rag.documents.ports import Chunker, DocumentReader, FigureDescriber
    from runic.rag.extraction.ports import EntityResolver, Extractor
    from runic.rag.extraction.tables import TableMapping
    from runic.rag.ingestion.fact_writing import FoundFacts

log = logging.getLogger(__name__)

__all__ = ["IngestionReport", "IngestionService"]

_OTHER_VERSION = (
    "Other chunks were read with another version of the ontology file. "
    "Ingest the document again"
)


class IngestionService:
    """Command-side pipeline turning raw text into graph writes.

    Parameters
    ----------
    store:
        Backend-isolating :class:`~runic.rag.core.ports.GraphStore`.
    chunker, extractor, embedder, resolver:
        The injected ports composing the pipeline (DIP).
    settings:
        Runtime configuration (concurrency, rate/cost budgets, cache dir,
        ontology-independent knobs).
    budget_guard:
        Optional shared :class:`~runic.rag.core.concurrency.BudgetGuard`. When omitted
        one is derived from ``settings.limits.max_llm_calls`` / ``settings.limits.max_tokens``.
    ontology:
        The entity-type vocabulary handed to the extractor. Defaults to the
        generic built-in ontology.
    reader:
        Finds the structure of a file. The default is the reader that
        ``settings.reader`` names.
    describer:
        Describes the pictures. Without one they are neither read nor sent anywhere.
    """

    def __init__(
        self,
        store: GraphStore,
        chunker: Chunker,
        extractor: Extractor,
        embedder: Embedder,
        resolver: EntityResolver,
        *,
        settings: RagSettings,
        budget_guard: BudgetGuard | None = None,
        ontology: Ontology | None = None,
        subject_of: Callable[[ParsedDocument], Subject] | None = None,
        reader: DocumentReader | None = None,
        describer: FigureDescriber | None = None,
    ) -> None:
        self._subject_of = subject_of or _title_as_subject
        self._ontology = ontology or Ontology.default()
        self._store = store
        self._documents = DocumentService(store, self._ontology.spec)
        self._chunker = chunker
        self._embedder = embedder
        self._resolver = resolver
        self._settings = settings
        self._reader = reader or make_reader(
            settings.reader, pictures=describer is not None
        )
        self._budget = budget_guard or BudgetGuard(
            max_llm_calls=settings.limits.max_llm_calls,
            max_tokens=settings.limits.max_tokens,
        )
        self._rate_limiter = RateLimiter(settings.limits.requests_per_minute)
        self._cache = ContentCache(settings.cache_dir)
        self._model_check = StoredModelCheck(store, settings.embedding.model)
        self._extraction = ChunkExtraction(
            extractor,
            entity_types=self._ontology.entity_types(),
            settings=settings,
            budget=self._budget,
            rate_limiter=self._rate_limiter,
            cache=self._cache,
        )
        self._figures = (
            FigureDescriptions(
                describer,
                settings=settings,
                budget=self._budget,
                rate_limiter=self._rate_limiter,
                cache=self._cache,
            )
            if describer is not None
            else None
        )
        spec = self._ontology.spec
        self._facts = FactBuilder(spec) if spec is not None else None

    # ── Public API ────────────────────────────────────────────────────────────

    def ingest(
        self,
        text: str,
        *,
        source: str,
        metadata: dict[str, Any] | None = None,
        relations: Iterable[DocumentRelation] = (),
        replaces: str | Path | None = None,
    ) -> IngestionReport:
        """Ingest *text* tagged with *source*; return the write counts.

        Idempotent: re-ingesting identical text MERGEs onto the same nodes/edges,
        so counts stay stable and no duplicates are created. Changed text with a
        known *source* replaces the old text.  See :meth:`ingest_parsed` for the other
        arguments.
        """
        document = _with_metadata(parse_text(text, source=source), metadata)
        return self.ingest_parsed(document, relations=relations, replaces=replaces)

    def ingest_document(
        self,
        path: str | Path,
        *,
        source: str | None = None,
        subject: Subject | None = None,
        metadata: dict[str, Any] | None = None,
        relations: Iterable[DocumentRelation] = (),
        replaces: str | Path | None = None,
    ) -> IngestionReport:
        """Read the file at *path* and ingest it; return the write counts.

        *source* identifies the document, by default it is the string form of *path*.
        An unchanged file is read only once if ``settings.cache_dir`` is set.  See
        :meth:`ingest_parsed` for the other arguments.
        """
        document = read_document(
            path,
            source=source,
            reader=self._reader,
            cache=self._cache,
            pictures=self._figures is not None,
        )
        document = _with_metadata(document, metadata)
        return self.ingest_parsed(
            document, subject=subject, relations=relations, replaces=replaces
        )

    def ingest_parsed(
        self,
        document: ParsedDocument,
        *,
        subject: Subject | None = None,
        relations: Iterable[DocumentRelation] = (),
        replaces: str | Path | None = None,
    ) -> IngestionReport:
        """Ingest a document that an application has already read.

        *subject* says what the document is about, e.g. one product.  Its name is
        shown with every chunk, because the text often only says "the device".
        Without it ``subject_of`` decides, which uses the title by default.

        ``document.metadata`` can hold the version and the dates of the document, and
        the fields of the ontology file.

        *relations* says what the document is for others, in addition to
        ``document.relations``.  They take the place of the stored ones of the same
        kinds.  *replaces* is short for the relation to the old version, which stays in
        the graph.  The other documents can also arrive later.
        """
        document = _with_relations(document, relations, replaces)
        document, subject = self._named(document, subject)
        document, missed = self._with_descriptions(document)
        chunks = self._split(document)
        if missed and not chunks and self._is_stored(document.source):
            log.warning(
                "%s keeps its old version, because no picture of the new one was "
                "described and it has no other text",
                document.source,
            )
            return IngestionReport(left_out=missed, old_version_kept=True)
        report = self._ingest_chunks(document, chunks, subject)
        return report.model_copy(update={"left_out": [*missed, *report.left_out]})

    def ingest_table(
        self,
        path: str | Path,
        tables: Sequence[TableMapping],
        *,
        metadata: dict[str, Any] | None = None,
        relations: Iterable[DocumentRelation] = (),
        replaces: str | Path | None = None,
    ) -> IngestionReport:
        """Ingest the tables of the file at *path* without a model.

        See :meth:`ingest_parsed` for the other arguments.
        """
        if self._facts is None:
            raise ConfigError("Tables need an ontology file.")
        spec = self._ontology.spec
        size = spec.content.chunk_size if spec else self._settings.chunking.size
        document = ParsedDocument(source=str(path), title=Path(path).stem)
        document = _with_relations(
            _with_metadata(document, metadata), relations, replaces
        )
        document, subject = self._named(document, None)
        content = read_table(path, tables, title=document.title, size=size)
        document = document.model_copy(update={"blocks": content.blocks})
        subject = subject.model_copy(update={"many": True})
        report = self._store_chunks(
            document,
            content.chunks,
            subject,
            read=lambda: ExtractedChunks(found=content.found),
            rules=repr(tables),
        )
        return report.model_copy(
            update={"left_out": [*content.left_out, *report.left_out]}
        )

    def extract_missing(self) -> IngestionReport:
        """Read the stored chunks that have no entities yet; return the write counts.

        These are the chunks that failed, and those of an ingestion with the
        extraction turned off.  Everything comes from the graph, so the files are not
        needed.  ``failed`` lists the chunks that are still not read.
        """
        store = self._store
        if not isinstance(store, ExtractionStore):
            raise ConfigError("This store does not know which chunks were not read.")
        reports: list[IngestionReport] = []
        halted = ""
        for document in store.unread_documents():
            chunks = store.unread_chunks(document.source)
            mixed = document.started and document.ontology_version != self._version
            if reason := _OTHER_VERSION if mixed else halted:
                reports.append(_not_read(chunks, reason))
                continue
            extracted = self._extract(
                document.source, chunks, document.subject, whole=not document.started
            )
            halted = extracted.halted
            reports.append(self._complete(document, extracted))
        report = IngestionReport.total(reports)
        log.info(
            "Read %d missing chunks of %d documents; %d are still missing",
            report.chunks,
            len(reports),
            len(report.failed),
        )
        return report

    def _complete(
        self, document: UnreadDocument, extracted: ExtractedChunks
    ) -> IngestionReport:
        """Add what was found to a stored document, in one unit of work."""
        facts = self._prepare(document.source, extracted, document.subject)
        with self._store.writer() as writer:
            if not isinstance(writer, ContentWriter):
                raise ConfigError("This store cannot complete a document.")
            report = facts.write(writer)
            by_status: dict[ExtractionStatus, list[str]] = {}
            for chunk_id, status in extracted.statuses().items():
                by_status.setdefault(status, []).append(chunk_id)
            for status, ids in by_status.items():
                writer.set_chunk_fields(ids, {"extraction_status": status})
            stamp = {"id": document.id, "ontology_version": self._version}
            writer.write_content(ContentLayer(document=stamp, chunks=[]))
            found = self._documents.refresh(writer)
        return report.model_copy(
            update={
                "chunks": len(extracted.found),
                "failed": extracted.failed,
                "missing_documents": found.missing_for(document.source),
                "left_out": [
                    *report.left_out,
                    *found.left_out.get(document.source, []),
                ],
            }
        )

    def remove_document(self, source: str) -> int:
        """Remove a document and everything that no other document supports.

        Returns the number of removed chunks.
        """
        with self._store.writer() as writer:
            if not isinstance(writer, ContentWriter):
                raise ConfigError("This store cannot remove documents.")
            removed = writer.remove_document(source)
            self._documents.refresh(writer)
        return removed

    def _named(
        self, document: ParsedDocument, subject: Subject | None
    ) -> tuple[ParsedDocument, Subject]:
        """Return what *document* is about, and the document under that name."""
        subject = subject or self._subject_of(document)
        return document.model_copy(update={"title": subject.name}), subject

    def _with_descriptions(
        self, document: ParsedDocument
    ) -> tuple[ParsedDocument, list[LeftOut]]:
        """Let the describer read the pictures, if there is one."""
        if self._figures is None or not has_pictures(document):
            return document, []
        # Stop before anything is paid for.
        self._documents.check(document.source, document.relations)
        self._model_check.run()
        return self._figures.add_to(document)

    # ── Stage 1: chunks with their place in the document ───────────────────────

    def _split(self, document: ParsedDocument) -> list[Chunk]:
        if isinstance(self._chunker, BlockSplitter):
            chunks = self._chunker.split_document(document)
            if all(chunk.blocks for chunk in chunks):
                return chunks
        else:
            texts = filter(None, (block.full_text for block in document.blocks))
            chunks = self._chunker.split("\n\n".join(texts), source=document.source)
        return locate_chunks(document, chunks)

    def _ingest_chunks(
        self, document: ParsedDocument, chunks: list[Chunk], subject: Subject
    ) -> IngestionReport:
        """Read already-split *chunks* with the model and store the result."""
        # Another model or another prompt finds other facts, like a changed text.
        rules = "|".join([*self._extraction.rules(), subject.model_dump_json()])
        return self._store_chunks(
            document,
            chunks,
            subject,
            read=lambda: self._read(document.source, chunks, subject),
            rules=rules,
        )

    def _store_chunks(
        self,
        document: ParsedDocument,
        chunks: list[Chunk],
        subject: Subject,
        *,
        read: Callable[[], ExtractedChunks],
        rules: str,
    ) -> IngestionReport:
        """Embed *chunks*, *read* their facts and write everything.

        Shared tail of the public methods. Idempotent like :meth:`ingest`.
        Changed *rules* replace the stored document like a changed text.
        """
        source = document.source
        if not chunks:
            log.debug("No chunks produced for source %s", source)
            self._remove_emptied(source)
            return IngestionReport(left_out=silent_figures(document, chunks))
        # Stop before anything is paid for.
        self._documents.check(source, document.relations)

        # The embeddings come first.  If they fail, nothing was paid for the facts.
        vectors = self.embed_texts([self._embedded(chunk) for chunk in chunks])
        extracted = read()
        if extracted.failed and self._has_complete_version(source):
            log.warning(
                "%s keeps its old version, because %d of %d new chunks were not read",
                source,
                len(extracted.failed),
                len(chunks),
            )
            return IngestionReport(failed=extracted.failed, old_version_kept=True)
        metadata, unknown = checked_metadata(
            document.metadata, metadata_fields(self._ontology.spec, "document")
        )
        layer = build_content(
            document,
            chunks,
            version=self._version,
            metadata=metadata,
            rules=f"{self._settings.embedding.context}|{rules}",
            subject=subject,
        )
        report = self._write(layer, vectors, extracted, subject, document.relations)
        if report.missing_documents:
            log.warning(
                "%s names documents that are not in the graph yet: %s",
                source,
                ", ".join(report.missing_documents),
            )
        report = report.model_copy(
            update={
                "chunks": len(chunks),
                "left_out": [*unknown, *layer.left_out, *report.left_out],
                "failed": extracted.failed,
            }
        )
        log.info(
            "Ingested source %s: %d chunks, %d entities, %d relations, %d mentions",
            source,
            report.chunks,
            report.entities,
            report.relations,
            report.mentions,
        )
        if report.left_out:
            log.info("Left out of %s: %s", source, count_reasons(report.left_out))
        return report

    def _is_stored(self, source: str) -> bool:
        with self._store.writer() as writer:
            return (
                isinstance(writer, ContentWriter)
                and writer.document_hash(source) is not None
            )

    def _has_complete_version(self, source: str) -> bool:
        store = self._store
        return isinstance(store, ExtractionStore) and store.has_complete_document(
            source
        )

    def _read(
        self, source: str, chunks: list[Chunk], subject: Subject
    ) -> ExtractedChunks:
        """Let the model read *chunks*, if the extraction is turned on."""
        if not self._settings.extractor.enabled:
            return ExtractedChunks()
        return self._extract(source, chunks, subject, whole=True)

    def _extract(
        self, source: str, chunks: list[Chunk], subject: Subject, *, whole: bool
    ) -> ExtractedChunks:
        """Let the model read *chunks*, which can be the *whole* document.

        It never gets what a model wrote about a picture, because that proves nothing.
        """
        chunks = [c.model_copy(update={"text": c.document_text}) for c in chunks]
        extracted = self._extraction.read(chunks, subject)
        nothing = not any(found.entities for _, found in extracted.found)
        nothing = nothing and any(chunk.text for chunk in chunks)
        if whole and nothing and not extracted.failed:
            log.warning(
                "The model found nothing in %s. Check whether it can answer in the "
                "format of the extraction, or choose another one with "
                "RUNIC_RAG_LLM__MODEL.",
                source,
            )
        return extracted

    @property
    def _version(self) -> str:
        """The version of the ontology file, or an empty string without one."""
        spec = self._ontology.spec
        return spec.version if spec else ""

    def _remove_emptied(self, source: str) -> None:
        """Remove the stored version of a document that has no text any more."""
        with self._store.writer() as writer:
            if not isinstance(writer, ContentWriter):
                return
            removed = writer.remove_document(source)
            self._documents.refresh(writer)
        if removed:
            log.warning("%s has no text now; %d old chunks removed", source, removed)

    def _remove_old_version(self, writer: Writer, layer: ContentLayer) -> int:
        """Remove the stored document if its text, model or ontology has changed.

        This is done in the unit of work that writes the new version and after all
        requests to a model, so a failed request leaves the old version in place.
        """
        source = layer.document["source"]
        if (
            not isinstance(writer, ContentWriter)
            or writer.document_hash(source) == layer.document["text_hash"]
        ):
            return 0
        removed = writer.remove_document(source)
        if removed:
            log.info("Replacing %s: %d old chunks removed", source, removed)
        return removed

    # ── Stage 2: batched embed (cached/budgeted/limited) ───────────────────────

    def _embedded(self, chunk: Chunk) -> str:
        return embedding_text(chunk, self._settings.embedding.context)

    def embed_texts(
        self, texts: list[str], *, within_budget: bool = True
    ) -> dict[str, list[float]]:
        """Embed *texts* in batches; return a ``{text: vector}`` lookup.

        Distinct texts are resolved once. Cache hits are served from the
        :class:`~runic.rag.core.concurrency.ContentCache` and never re-embedded; the
        remaining texts are split into ``settings.embedding.batch_size`` groups, each
        sent as ONE :meth:`Embedder.embed_batch` request that counts as a single
        :class:`~runic.rag.core.concurrency.RateLimiter`/:class:`BudgetGuard` unit,
        then cached. An all-cached input issues no request at all.

        A used up budget raises an error before a request.  With
        ``within_budget=False`` the requests are only counted, because the facts
        that need them are already paid for.
        """
        self._model_check.run()
        by_text: dict[str, list[float]] = {}
        pending: list[str] = []
        seen: set[str] = set()
        for text in texts:
            if text in seen:
                continue
            seen.add(text)
            cached = self._cache.get(self._embed_cache_key(text))
            if cached is not None:
                by_text[text] = [float(value) for value in cached]
            else:
                pending.append(text)

        size = self._settings.embedding.batch_size
        step = size if size > 0 else len(pending)
        # strict=False: the final group is intentionally short when len(pending)
        # is not a multiple of the batch size.
        for group in batched(pending, max(1, step), strict=False):
            self._rate_limiter.acquire()
            if within_budget:
                self._budget.check()
            batch = list(group)
            vectors = self._embedder.embed_batch(batch)
            tokens = sum(estimate_tokens(text) for text in batch)
            self._budget.spend(llm_calls=1, tokens=tokens)
            for text, vector in zip(batch, vectors, strict=True):
                self._cache.set(self._embed_cache_key(text), vector)
                by_text[text] = vector
        return by_text

    def _embed_cache_key(self, text: str) -> str:
        """The ContentCache key for the embedding of *text*.

        The embedder says what decides its vectors; one without a ``fingerprint``
        is known by the model name.
        """
        scope = getattr(self._embedder, "fingerprint", self._settings.embedding.model)
        return f"embed|{scope}|{text}"

    # ── Stage 3+4: resolve canonical keys, then write one unit of work ──────────

    def _prepare(
        self, source: str, extracted: ExtractedChunks, subject: Subject
    ) -> FoundFacts:
        """Return what was found, checked and with its embeddings."""
        embed = partial(self.embed_texts, within_budget=False)
        if self._facts is None:
            return EntityFacts(
                extracted.found,
                embed=embed,
                resolver=self._resolver,
                store=self._store,
            )
        return TypedFacts(
            self._facts.build(extracted.found, subject),
            [chunk for chunk, _ in extracted.found],
            embed=embed,
            source=source,
            version=self._version,
            model=self._settings.llm.model,
        )

    def _write(
        self,
        layer: ContentLayer,
        vectors: dict[str, list[float]],
        extracted: ExtractedChunks,
        subject: Subject,
        stated: Sequence[DocumentRelation],
    ) -> IngestionReport:
        """Write the document, its chunks and their facts in one unit of work.

        *stated* are the relations to other documents that this call names.
        """
        source = layer.document["source"]
        facts = self._prepare(source, extracted, subject)
        statuses = extracted.statuses()
        with self._store.writer() as writer:
            # The old version takes its stored relations with it.
            relations = self._documents.with_stored(writer, source, stated)
            removed = self._remove_old_version(writer, layer)
            for chunk in layer.chunks:
                vector = vectors[self._embedded(chunk)]
                status = statuses.get(chunk.id, "off")
                self._write_chunk(writer, chunk, vector, status)
            self._write_content(writer, layer)
            report = facts.write(writer, replaced=bool(removed))
            self._documents.read_names(writer, layer)
            found = self._documents.store(writer, source, relations)
        return report.model_copy(
            update={
                "missing_documents": found.missing_for(source),
                "left_out": [*report.left_out, *found.left_out.get(source, [])],
            }
        )

    def _write_content(self, writer: Writer, layer: ContentLayer) -> None:
        """Write the document around its chunks if the store supports it."""
        if not isinstance(writer, ContentWriter):
            return
        writer.write_content(layer)
        shared = {field.name for field in metadata_fields(self._ontology.spec, "chunk")}
        fields = {n: v for n, v in layer.document.items() if n in shared}
        writer.set_chunk_fields([chunk.id for chunk in layer.chunks], fields)

    def _write_chunk(
        self,
        writer: Writer,
        chunk: Chunk,
        vector: list[float],
        status: ExtractionStatus,
    ) -> None:
        """MERGE the node of *chunk* with its embedding."""
        writer.add_chunk(
            ChunkNode(
                id=chunk.id,
                text=chunk.text,
                source=chunk.source,
                seq=chunk.seq,
                title=chunk.title,
                section_path=section_path(chunk.headings),
                page=chunk.page,
                kind=chunk.kind,
                language=chunk.language,
                embedding_model=self._settings.embedding.model,
                extraction_status=status,
                own_text=chunk.own_text,
                embedding=Vector(vector),
            )
        )


def _not_read(chunks: list[Chunk], reason: str) -> IngestionReport:
    return IngestionReport(
        failed=[
            FailedChunk(chunk_id=chunk.id, source=chunk.source, reason=reason)
            for chunk in chunks
        ]
    )


def _title_as_subject(document: ParsedDocument) -> Subject:
    return Subject(name=document.title or document.source)


def _with_metadata(
    document: ParsedDocument, metadata: dict[str, Any] | None
) -> ParsedDocument:
    merged = {**document.metadata, **(metadata or {})}
    return document.model_copy(update={"metadata": merged})


def _with_relations(
    document: ParsedDocument,
    relations: Iterable[DocumentRelation],
    replaces: str | Path | None,
) -> ParsedDocument:
    """Return *document* with *relations*, e.g. as the new version of *replaces*."""
    stated = [*document.relations, *relations]
    if replaces is not None:
        stated.append(DocumentRelation(kind=REPLACES, target=str(replaces)))
    return document.model_copy(update={"relations": stated})
