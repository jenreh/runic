"""Ingestion service — the Command side of the runic.rag CQRS-light split.

:class:`IngestionService` orchestrates the write pipeline (concept ADR-003):

1. **Chunk** the source text via the injected :class:`~runic.rag.ports.Chunker`.
2. **Embed** all chunk texts in batched
   :meth:`~runic.rag.ports.Embedder.embed_batch` passes (``settings.embed_batch_size``
   texts per request), then **extract** entities/relations from each chunk *in
   parallel* (ADR-016, see :mod:`runic.rag.services.extraction`). The entity texts in
   stage 3 are batched the same way. Every LLM/embedder request is rate-limited
   (:class:`~runic.rag.concurrency.RateLimiter`), counted against an optional
   :class:`~runic.rag.concurrency.BudgetGuard`, and memoised in a
   :class:`~runic.rag.concurrency.ContentCache` keyed by content hash so
   re-ingesting unchanged text skips the LLM/embedder entirely (cache hits never
   enter a batch).
3. **Resolve** every extracted entity to a canonical key (deterministic key plus
   vector dedup against the store) so surface variants collapse onto one node.
4. **Write** single-threaded inside ONE :meth:`GraphStore.writer` unit of work
   (ADR-004/015): chunk nodes (with embeddings), the content layer, entity
   upserts (with embeddings), ``RELATES_TO`` edges, and ``MENTIONS`` provenance.
   Every write is a MERGE, so re-ingesting the same text produces no duplicates
   (idempotent).

With an ontology file, step 3 is the :class:`~runic.rag.facts.FactBuilder`: it
checks the extraction against the file, and each relation gets its own edge type.

``source`` is the identity of a document.  A changed text with a known source
replaces the old text, together with everything that only the old text supported.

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
from runic.rag.adapters.documents import parse_text, read_document
from runic.rag.adapters.readers import make_reader
from runic.rag.concurrency import (
    BudgetGuard,
    ContentCache,
    RateLimiter,
    estimate_tokens,
)
from runic.rag.content import (
    ContentLayer,
    build_content,
    locate_chunks,
    section_path,
)
from runic.rag.domain import FailedChunk, LeftOut, ParsedDocument, Subject
from runic.rag.exceptions import ConfigError
from runic.rag.facts import FactBuilder, convert, count_reasons
from runic.rag.models import Chunk as ChunkNode
from runic.rag.ontology import Ontology
from runic.rag.ports import BlockSplitter, ContentWriter, ExtractionStore
from runic.rag.services.compat import StoredModelCheck
from runic.rag.services.extraction import ChunkExtraction, ExtractedChunks
from runic.rag.services.fact_writing import EntityFacts, TypedFacts
from runic.rag.services.report import IngestionReport
from runic.rag.tables import read_table

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from runic.rag.config import RagSettings
    from runic.rag.domain import Chunk, ExtractionStatus, UnreadDocument
    from runic.rag.ports import (
        Chunker,
        DocumentReader,
        Embedder,
        EntityResolver,
        Extractor,
        GraphStore,
        Writer,
    )
    from runic.rag.services.fact_writing import FoundFacts
    from runic.rag.tables import TableMapping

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
        Backend-isolating :class:`~runic.rag.ports.GraphStore`.
    chunker, extractor, embedder, resolver:
        The injected ports composing the pipeline (DIP).
    settings:
        Runtime configuration (concurrency, rate/cost budgets, cache dir,
        ontology-independent knobs).
    budget_guard:
        Optional shared :class:`~runic.rag.concurrency.BudgetGuard`. When omitted
        one is derived from ``settings.max_llm_calls`` / ``settings.max_tokens``.
    ontology:
        The entity-type vocabulary handed to the extractor. Defaults to the
        generic built-in ontology.
    reader:
        Finds the structure of a file. The default is the reader that
        ``settings.reader`` names.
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
    ) -> None:
        self._subject_of = subject_of or _title_as_subject
        self._store = store
        self._chunker = chunker
        self._embedder = embedder
        self._resolver = resolver
        self._settings = settings
        self._ontology = ontology or Ontology.default()
        self._reader = reader or make_reader(settings.reader)
        self._budget = budget_guard or BudgetGuard(
            max_llm_calls=settings.max_llm_calls,
            max_tokens=settings.max_tokens,
        )
        self._rate_limiter = RateLimiter(settings.requests_per_minute)
        self._cache = ContentCache(settings.cache_dir)
        self._model_check = StoredModelCheck(store, settings.embedding_model)
        self._extraction = ChunkExtraction(
            extractor,
            entity_types=self._ontology.entity_types(),
            settings=settings,
            budget=self._budget,
            rate_limiter=self._rate_limiter,
            cache=self._cache,
        )
        spec = self._ontology.spec
        self._facts = FactBuilder(spec) if spec is not None else None

    # ── Public API ────────────────────────────────────────────────────────────

    def ingest(self, text: str, *, source: str) -> IngestionReport:
        """Ingest *text* tagged with *source*; return the write counts.

        Idempotent: re-ingesting identical text MERGEs onto the same nodes/edges,
        so counts stay stable and no duplicates are created. Changed text with a
        known *source* replaces the old text.
        """
        return self.ingest_parsed(parse_text(text, source=source))

    def ingest_document(
        self,
        path: str | Path,
        *,
        source: str | None = None,
        subject: Subject | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> IngestionReport:
        """Read the file at *path* and ingest it; return the write counts.

        *source* identifies the document, by default it is the string form of *path*.
        An unchanged file is read only once if ``settings.cache_dir`` is set.  See
        :meth:`ingest_parsed` for *subject* and *metadata*.
        """
        document = read_document(
            path, source=source, reader=self._reader, cache=self._cache
        )
        return self.ingest_parsed(_with_metadata(document, metadata), subject=subject)

    def ingest_parsed(
        self, document: ParsedDocument, *, subject: Subject | None = None
    ) -> IngestionReport:
        """Ingest a document that an application has already read.

        *subject* says what the document is about, e.g. one product.  Its name is
        shown with every chunk, because the text often only says "the device".
        Without it ``subject_of`` decides, which uses the title by default.
        """
        document, subject = self._named(document, subject)
        return self._ingest_chunks(document, self._split(document), subject)

    def ingest_table(
        self, path: str | Path, tables: Sequence[TableMapping]
    ) -> IngestionReport:
        """Ingest the tables of the file at *path* without a model."""
        if self._facts is None:
            raise ConfigError("Tables need an ontology file.")
        spec = self._ontology.spec
        size = spec.content.chunk_size if spec else self._settings.chunk_size
        document = ParsedDocument(source=str(path), title=Path(path).stem)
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
        return report.model_copy(
            update={"chunks": len(extracted.found), "failed": extracted.failed}
        )

    def remove_document(self, source: str) -> int:
        """Remove a document and everything that no other document supports.

        Returns the number of removed chunks.
        """
        with self._store.writer() as writer:
            if not isinstance(writer, ContentWriter):
                raise ConfigError("This store cannot remove documents.")
            return writer.remove_document(source)

    def _named(
        self, document: ParsedDocument, subject: Subject | None
    ) -> tuple[ParsedDocument, Subject]:
        """Return what *document* is about, and the document under that name."""
        subject = subject or self._subject_of(document)
        return document.model_copy(update={"title": subject.name}), subject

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
            return IngestionReport()

        # The embeddings come first.  If they fail, nothing was paid for the facts.
        vectors = self.embed_texts([_embedded(chunk) for chunk in chunks])
        extracted = read()
        if extracted.failed and self._has_complete_version(source):
            log.warning(
                "%s keeps its old version, because %d of %d new chunks were not read",
                source,
                len(extracted.failed),
                len(chunks),
            )
            return IngestionReport(failed=extracted.failed, old_version_kept=True)
        metadata, unknown = self._checked_metadata(document)
        layer = build_content(
            document,
            chunks,
            version=self._version,
            metadata=metadata,
            rules=rules,
            subject=subject,
        )
        report = self._write(layer, vectors, extracted, subject)
        report = report.model_copy(
            update={
                "chunks": len(chunks),
                "left_out": [*unknown, *report.left_out],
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

    def _has_complete_version(self, source: str) -> bool:
        store = self._store
        return isinstance(store, ExtractionStore) and store.has_complete_document(
            source
        )

    def _read(
        self, source: str, chunks: list[Chunk], subject: Subject
    ) -> ExtractedChunks:
        """Let the model read *chunks*, if the extraction is turned on."""
        if not self._settings.extraction:
            return ExtractedChunks()
        return self._extract(source, chunks, subject, whole=True)

    def _extract(
        self, source: str, chunks: list[Chunk], subject: Subject, *, whole: bool
    ) -> ExtractedChunks:
        """Let the model read *chunks*, which can be the *whole* document."""
        extracted = self._extraction.read(chunks, subject)
        nothing = not any(found.entities for _, found in extracted.found)
        if whole and nothing and not extracted.failed:
            log.warning(
                "The model found nothing in %s. Check whether it can answer in the "
                "format of the extraction, or choose another one with "
                "RUNIC_RAG_LLM_MODEL.",
                source,
            )
        return extracted

    @property
    def _version(self) -> str:
        """The version of the ontology file, or an empty string without one."""
        spec = self._ontology.spec
        return spec.version if spec else ""

    def _checked_metadata(
        self, document: ParsedDocument
    ) -> tuple[dict[str, Any], list[LeftOut]]:
        """Return the metadata that the ontology names, and what does not fit."""
        spec = self._ontology.spec
        fields = spec.metadata_for("document") if spec else []
        known = {field.name: field for field in fields}
        checked: dict[str, Any] = {}
        left_out: list[LeftOut] = []
        for name, raw in document.metadata.items():
            field = known.get(name)
            value = convert(raw, field.type, field.unit) if field else None
            if value is None:
                reason = "metadata that the ontology does not name or of a wrong type"
                left_out.append(LeftOut(reason=reason, item=f"{name} = {raw}"))
            else:
                checked[name] = value
        return checked, left_out

    def _remove_emptied(self, source: str) -> None:
        """Remove the stored version of a document that has no text any more."""
        with self._store.writer() as writer:
            if not isinstance(writer, ContentWriter):
                return
            removed = writer.remove_document(source)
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

    def embed_texts(
        self, texts: list[str], *, within_budget: bool = True
    ) -> dict[str, list[float]]:
        """Embed *texts* in batches; return a ``{text: vector}`` lookup.

        Distinct texts are resolved once. Cache hits are served from the
        :class:`~runic.rag.concurrency.ContentCache` and never re-embedded; the
        remaining texts are split into ``settings.embed_batch_size`` groups, each
        sent as ONE :meth:`Embedder.embed_batch` request that counts as a single
        :class:`~runic.rag.concurrency.RateLimiter`/:class:`BudgetGuard` unit,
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

        size = self._settings.embed_batch_size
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
        scope = getattr(self._embedder, "fingerprint", self._settings.embedding_model)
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
            model=self._settings.llm_model,
        )

    def _write(
        self,
        layer: ContentLayer,
        vectors: dict[str, list[float]],
        extracted: ExtractedChunks,
        subject: Subject,
    ) -> IngestionReport:
        """Write the document, its chunks and their facts in one unit of work."""
        facts = self._prepare(layer.document["source"], extracted, subject)
        statuses = extracted.statuses()
        with self._store.writer() as writer:
            removed = self._remove_old_version(writer, layer)
            for chunk in layer.chunks:
                vector = vectors[_embedded(chunk)]
                status = statuses.get(chunk.id, "off")
                self._write_chunk(writer, chunk, vector, status)
            self._write_content(writer, layer)
            return facts.write(writer, replaced=bool(removed))

    def _write_content(self, writer: Writer, layer: ContentLayer) -> None:
        """Write the document around its chunks if the store supports it."""
        if not isinstance(writer, ContentWriter):
            return
        writer.write_content(layer)
        spec = self._ontology.spec
        if spec is not None:
            shared = {f.name for f in spec.metadata_for("chunk")}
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
                embedding_model=self._settings.embedding_model,
                extraction_status=status,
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


def _embedded(chunk: Chunk) -> str:
    """Return the text of *chunk* with the headings above it, for the embedding.

    The title is left out, because it is the same for all chunks of a document
    and would make them alike.
    """
    return "\n".join(filter(None, [section_path(chunk.headings), chunk.text]))
