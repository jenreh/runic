"""Ingestion service — the Command side of the runic.rag CQRS-light split.

:class:`IngestionService` orchestrates the write pipeline (concept ADR-003):

1. **Chunk** the source text via the injected :class:`~runic.rag.ports.Chunker`.
2. **Extract** entities/relations from each chunk *in parallel* (ADR-016) with
   :func:`runic.rag.concurrency.parallel_map` (bounded by ``settings.concurrency``),
   then **embed** all chunk texts in a single batched
   :meth:`~runic.rag.ports.Embedder.embed_batch` pass (``settings.embed_batch_size``
   texts per request) rather than one request per chunk — the resolved entity texts
   in stage 3 are batched the same way. Every LLM/embedder request is rate-limited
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

The service owns no backend knowledge; all collaborators are injected ports.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from runic.ogm import Vector
from runic.rag.adapters.pdf import make_pdf_reader
from runic.rag.concurrency import (
    BudgetGuard,
    ContentCache,
    RateLimiter,
    estimate_tokens,
    parallel_map,
)
from runic.rag.content import build_content, locate_chunks, section_path
from runic.rag.domain import (
    Chunk,
    ExtractedEntity,
    Extraction,
    LeftOut,
    ParsedDocument,
    ReadFact,
    Subject,
)
from runic.rag.exceptions import ConfigError
from runic.rag.facts import FactBuilder, convert, count_reasons
from runic.rag.models import Chunk as ChunkNode
from runic.rag.ontology import Ontology
from runic.rag.ports import BlockSplitter, ContentWriter, SubjectExtractor
from runic.rag.services.compat import StoredModelCheck
from runic.rag.tables import read_table

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from runic.rag.config import RagSettings
    from runic.rag.content import ContentLayer
    from runic.rag.facts import GraphFacts
    from runic.rag.ports import (
        Chunker,
        DocumentChunker,
        DocumentParser,
        Embedder,
        EntityResolver,
        Extractor,
        GraphStore,
        PdfReader,
        Writer,
    )
    from runic.rag.tables import TableMapping

log = logging.getLogger(__name__)

__all__ = ["IngestionReport", "IngestionService"]


class IngestionReport(BaseModel):
    """Counts of graph elements produced by one :meth:`IngestionService.ingest`.

    The numbers reflect what was *written* this run: ``chunks`` persisted,
    distinct ``entities`` upserted (after resolution), ``relations`` edges
    created, and ``mentions`` provenance edges linking chunks to entities.
    ``left_out`` lists what was read but not written, with the reason, and
    ``facts`` lists the values and relations that were written.
    """

    model_config = ConfigDict(frozen=True)

    chunks: int = 0
    entities: int = 0
    relations: int = 0
    mentions: int = 0
    left_out: list[LeftOut] = Field(default_factory=list)
    facts: list[ReadFact] = Field(default_factory=list, repr=False)

    def sample(self, count: int, *, seed: int | None = None) -> list[ReadFact]:
        """Return up to *count* random facts, to compare them with the document.

        Only an ingestion with an ontology file lists its facts.
        """
        chosen = random.Random(seed)  # noqa: S311 - not for security
        return chosen.sample(self.facts, min(count, len(self.facts)))


@dataclass(frozen=True)
class _ChunkWork:
    """The extraction + embedding outcome for a single chunk."""

    chunk: Chunk
    extraction: Extraction
    embedding: list[float]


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
    document_parser:
        Optional :class:`~runic.rag.ports.DocumentParser`. When set (and it
        :meth:`~runic.rag.ports.DocumentParser.supports` the path) it parses
        documents to text in :meth:`ingest_document`; otherwise the built-in
        loaders are used. Never touched by :meth:`ingest`.
    document_chunker:
        Optional :class:`~runic.rag.ports.DocumentChunker`. When set (and it
        :meth:`~runic.rag.ports.DocumentChunker.supports` the path) it parses
        AND chunks documents directly in :meth:`ingest_document`, taking
        precedence over *document_parser*. Both default to ``None`` → the
        existing built-in document path is unchanged.
    pdf_reader:
        The :class:`~runic.rag.ports.PdfReader` of the built-in path. Without it
        ``settings.pdf_backend`` names the adapter.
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
        document_parser: DocumentParser | None = None,
        document_chunker: DocumentChunker | None = None,
        subject_of: Callable[[ParsedDocument], Subject] | None = None,
        pdf_reader: PdfReader | None = None,
    ) -> None:
        self._subject_of = subject_of or _title_as_subject
        self._store = store
        self._chunker = chunker
        self._extractor = extractor
        self._embedder = embedder
        self._resolver = resolver
        self._settings = settings
        self._ontology = ontology or Ontology.default()
        self._document_parser = document_parser
        self._document_chunker = document_chunker
        self._pdf_reader = pdf_reader or make_pdf_reader(settings.pdf_backend)
        self._budget = budget_guard or BudgetGuard(
            max_llm_calls=settings.max_llm_calls,
            max_tokens=settings.max_tokens,
        )
        self._rate_limiter = RateLimiter(settings.requests_per_minute)
        self._cache = ContentCache(settings.cache_dir)
        self._model_check = StoredModelCheck(store, settings.embedding_model)
        self._entity_types = self._ontology.entity_types()
        spec = self._ontology.spec
        self._facts = FactBuilder(spec) if spec is not None else None

    # ── Public API ────────────────────────────────────────────────────────────

    def ingest(self, text: str, *, source: str) -> IngestionReport:
        """Ingest *text* tagged with *source*; return the write counts.

        Idempotent: re-ingesting identical text MERGEs onto the same nodes/edges,
        so counts stay stable and no duplicates are created. Changed text with a
        known *source* replaces the old text.
        """
        from runic.rag.adapters.documents import parse_text

        return self.ingest_parsed(parse_text(text, source=source))

    def ingest_document(
        self,
        path: str | Path,
        *,
        subject: Subject | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> IngestionReport:
        """Load a document at *path* and ingest it; return the write counts.

        Three-stage dispatch: an injected
        :class:`~runic.rag.ports.DocumentChunker` that :meth:`supports` the path
        parses AND chunks it directly (fused, structure-aware); else an injected
        :class:`~runic.rag.ports.DocumentParser` that supports it parses to text
        for the regular :class:`~runic.rag.ports.Chunker`; else the dependency-
        light built-in loaders handle it (the default). ``source`` is the string
        form of *path*.  See :meth:`ingest_parsed` for *subject* and *metadata*.
        """
        from runic.rag.adapters import documents

        spec = str(path)
        if self._document_chunker is not None and self._document_chunker.supports(spec):
            chunks = self._document_chunker.chunk_document(path, source=spec)
            document = ParsedDocument(source=spec, title=Path(spec).stem)
            document = _with_metadata(document, metadata)
            document, subject = self._named(document, subject)
            chunks = [
                chunk.model_copy(update={"title": document.title}) for chunk in chunks
            ]
            return self._ingest_chunks(document, chunks, subject)
        if self._document_parser is not None and self._document_parser.supports(spec):
            text = self._document_parser.parse(path)
            document = documents.parse_markdown(text, source=spec)
        else:
            document = documents.read_document(path, pdf_reader=self._pdf_reader)
        return self.ingest_parsed(_with_metadata(document, metadata), subject=subject)

    def ingest_parsed(
        self, document: ParsedDocument, *, subject: Subject | None = None
    ) -> IngestionReport:
        """Ingest a document that an application has already read.

        *subject* says what the document is about, e.g. one product.  Its name is
        shown with every passage, because the text often only says "the device".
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
        subject = subject.model_copy(update={"many": True})
        report = self._store_chunks(
            document, content.chunks, content.found, subject, rules=repr(tables)
        )
        return report.model_copy(
            update={"left_out": [*content.left_out, *report.left_out]}
        )

    def remove_document(self, source: str) -> int:
        """Remove a document and everything that no other document supports.

        Returns the number of removed passages.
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
            return self._chunker.split_document(document)
        text = "\n\n".join(block.text for block in document.blocks)
        chunks = self._chunker.split(text, source=document.source)
        return locate_chunks(document, chunks)

    def _ingest_chunks(
        self, document: ParsedDocument, chunks: list[Chunk], subject: Subject
    ) -> IngestionReport:
        """Read already-split *chunks* with the model and store the result."""
        # Extraction is the per-chunk LLM call → parallelise it; embedding is then
        # done for ALL chunk texts in one batched pass (ADR-016) instead of one
        # request per chunk.
        extractions = parallel_map(
            lambda chunk: self._extract_cached(chunk, subject),
            chunks,
            max_workers=self._settings.concurrency,
        )
        found = list(zip(chunks, extractions, strict=True))
        # Another model or another prompt finds other facts, like a changed text.
        rules = "|".join([*self._reader_parts(), subject.model_dump_json()])
        return self._store_chunks(document, chunks, found, subject, rules=rules)

    def _store_chunks(
        self,
        document: ParsedDocument,
        chunks: list[Chunk],
        found: list[tuple[Chunk, Extraction]],
        subject: Subject,
        *,
        rules: str = "",
    ) -> IngestionReport:
        """Embed and write *chunks* with what was *found* in them.

        Shared tail of the public methods. Idempotent like :meth:`ingest`.
        Changed *rules* replace the stored document like a changed text.
        """
        source = document.source
        if not chunks:
            log.debug("No chunks produced for source %s", source)
            self._remove_emptied(source)
            return IngestionReport()

        chunk_embeddings = self.embed_texts([_embedded(chunk) for chunk in chunks])
        extractions = _by_chunk(found)
        works = [
            _ChunkWork(
                chunk=chunk,
                extraction=extractions[chunk.id],
                embedding=chunk_embeddings[_embedded(chunk)],
            )
            for chunk in chunks
        ]
        metadata, unknown = self._checked_metadata(document)
        spec = self._ontology.spec
        layer = build_content(
            document,
            chunks,
            version=spec.version if spec else "",
            metadata=metadata,
            rules=rules,
            many=subject.many,
        )
        if self._facts is None:
            report = self._write(works, layer)
        else:
            facts = self._facts.build(found, subject)
            report = self._write_typed(works, layer, facts)
        report = report.model_copy(update={"left_out": [*unknown, *report.left_out]})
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

    # ── Stage 2: parallel extract, then batched embed (cached/budgeted/limited) ─

    def _extract_cached(self, chunk: Chunk, subject: Subject) -> Extraction:
        """Return the extraction for *chunk*, using the content cache.

        The key holds the fingerprint of the extractor and all that it is shown,
        so another model or another ontology never gets an old answer.
        """
        extractor = self._extractor
        parts = ["extract", *self._reader_parts(), chunk.text]
        if isinstance(extractor, SubjectExtractor):
            parts += [section_path(chunk.headings), subject.model_dump_json()]
        cache_content = "|".join(parts)
        cached = self._cache.get(cache_content)
        if cached is not None:
            return Extraction.model_validate(cached)

        self._rate_limiter.acquire()
        self._budget.check()
        if isinstance(extractor, SubjectExtractor):
            extraction = extractor.extract_about(chunk, subject)
        else:
            extraction = extractor.extract(chunk, entity_types=self._entity_types)
        # One model call per pass (initial + each gleaning pass); record real
        # usage only after success so a failed call costs nothing (tokens are a
        # tiktoken estimate of the per-pass input).
        passes = self._settings.gleaning_passes or 0
        calls = getattr(extractor, "readings", 1 + max(0, passes))
        self._budget.record(llm_calls=calls, tokens=calls * estimate_tokens(chunk.text))
        self._cache.set(cache_content, extraction.model_dump(mode="json"))
        return extraction

    def _reader_parts(self) -> list[str]:
        """Return the model, its prompt and the types, which decide what is found."""
        return [getattr(self._extractor, "fingerprint", ""), *self._entity_types]

    def embed_texts(self, texts: list[str]) -> dict[str, list[float]]:
        """Embed *texts* in batches; return a ``{text: vector}`` lookup.

        Distinct texts are resolved once. Cache hits are served from the
        :class:`~runic.rag.concurrency.ContentCache` and never re-embedded; the
        remaining texts are split into ``settings.embed_batch_size`` groups, each
        sent as ONE :meth:`Embedder.embed_batch` request that counts as a single
        :class:`~runic.rag.concurrency.RateLimiter`/:class:`BudgetGuard` unit,
        then cached. An all-cached input issues no request at all.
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
            self._budget.check()
            batch = list(group)
            vectors = self._embedder.embed_batch(batch)
            self._budget.record(
                llm_calls=1, tokens=sum(estimate_tokens(t) for t in batch)
            )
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

    def _write_typed(
        self, works: list[_ChunkWork], layer: ContentLayer, facts: GraphFacts
    ) -> IngestionReport:
        """Persist checked facts, each relation with its own edge type."""
        spec = self._ontology.spec
        texts = {t.key: _thing_text(t.name, t.description) for t in facts.things}
        by_text = self.embed_texts(list(texts.values()))
        with self._store.writer() as writer:
            if not isinstance(writer, ContentWriter):
                raise ConfigError("This store cannot write typed facts.")
            self._remove_old_version(writer, layer)
            self._write_content(writer, works, layer)
            writer.write_facts(
                facts,
                {key: by_text[text] for key, text in texts.items()},
                source=layer.document["source"],
                version=spec.version if spec else "",
                model=self._settings.llm_model,
            )
        return IngestionReport(
            chunks=len(works),
            entities=len(facts.things),
            relations=len(facts.relations),
            mentions=len(facts.mentions),
            left_out=facts.left_out,
            facts=facts.statements(work.chunk for work in works),
        )

    def _write_content(
        self, writer: Writer, works: list[_ChunkWork], layer: ContentLayer
    ) -> None:
        """Write all passages, then the document around them if it is supported."""
        for work in works:
            self._write_chunk(writer, work)
        if not isinstance(writer, ContentWriter):
            return
        writer.write_content(layer)
        spec = self._ontology.spec
        if spec is not None:
            shared = {f.name for f in spec.metadata_for("passage")}
            fields = {n: v for n, v in layer.document.items() if n in shared}
            writer.set_chunk_fields([work.chunk.id for work in works], fields)

    def _write(self, works: list[_ChunkWork], layer: ContentLayer) -> IngestionReport:
        """Resolve entities and persist everything in one writer UoW."""
        entities = self._collect_entities(works)
        entity_embeddings = self._embed_entities(entities)
        key_by_name = self._resolve_keys(entities, entity_embeddings)

        # Track DISTINCT graph elements written so the report matches what the
        # idempotent MERGEs actually create (re-ingest -> identical counts).
        written_entities: set[str] = set()
        written_relations: set[tuple[str, str, str]] = set()
        written_mentions: set[tuple[str, str]] = set()

        with self._store.writer() as writer:
            if self._remove_old_version(writer, layer):
                key_by_name = self._keys_still_known(entities, key_by_name)
            self._write_content(writer, works, layer)
            for work in works:
                written_entities |= self._write_entities(
                    writer, work, key_by_name, entity_embeddings
                )
                self._write_mentions(writer, work, key_by_name, written_mentions)
                self._write_relations(writer, work, key_by_name, written_relations)

        return IngestionReport(
            chunks=len(works),
            entities=len(written_entities),
            relations=len(written_relations),
            mentions=len(written_mentions),
        )

    @staticmethod
    def _collect_entities(works: list[_ChunkWork]) -> dict[str, ExtractedEntity]:
        """Deduplicate extracted entities across all chunks by surface name."""
        entities: dict[str, ExtractedEntity] = {}
        for work in works:
            for entity in work.extraction.entities:
                entities.setdefault(entity.name, entity)
        return entities

    def _resolve_keys(
        self,
        entities: dict[str, ExtractedEntity],
        entity_embeddings: dict[str, list[float]],
    ) -> dict[str, str]:
        """Map each entity name to its canonical key (deterministic + dedup).

        Uses the embeddings precomputed by :meth:`_embed_entities` (one batched
        pass) for vector dedup, so this loop issues no per-entity embed call.
        """
        keys: dict[str, str] = {}
        for name, entity in entities.items():
            base_key = self._resolver.canonical_key(entity)
            duplicate = self._resolver.find_duplicate(
                entity, entity_embeddings[name], self._store
            )
            keys[name] = duplicate or base_key
        return keys

    def _keys_still_known(
        self, entities: dict[str, ExtractedEntity], keys: dict[str, str]
    ) -> dict[str, str]:
        """Replace the key of a duplicate that went with the old version."""
        hits = self._store.get_entities(list(set(keys.values())))
        known = {hit.canonical_key for hit in hits}
        return {
            name: key if key in known else self._resolver.canonical_key(entities[name])
            for name, key in keys.items()
        }

    def _embed_entities(
        self, entities: dict[str, ExtractedEntity]
    ) -> dict[str, list[float]]:
        """Embed every entity's descriptive text in ONE batched pass, by name.

        All entity texts for the document are embedded together (see
        :meth:`embed_texts`) and distributed back to each entity name, so a
        document with K distinct entities issues ``ceil(K / embed_batch_size)``
        requests instead of K.
        """
        text_by_name = {
            name: self._entity_text(entity) for name, entity in entities.items()
        }
        vector_by_text = self.embed_texts(list(text_by_name.values()))
        return {name: vector_by_text[text] for name, text in text_by_name.items()}

    @staticmethod
    def _entity_text(entity: ExtractedEntity) -> str:
        """Build the text embedded to represent *entity* for dedup/search."""
        return _thing_text(entity.name, entity.description)

    def _write_chunk(self, writer: Writer, work: _ChunkWork) -> None:
        """MERGE the chunk node (with its embedding) for *work*."""
        node = ChunkNode(
            id=work.chunk.id,
            text=work.chunk.text,
            source=work.chunk.source,
            seq=work.chunk.seq,
            title=work.chunk.title,
            section_path=section_path(work.chunk.headings),
            page=work.chunk.page,
            kind=work.chunk.kind,
            language=work.chunk.language,
            embedding_model=self._settings.embedding_model,
            embedding=Vector(work.embedding),
        )
        writer.add_chunk(node)

    def _write_entities(
        self,
        writer: Writer,
        work: _ChunkWork,
        key_by_name: dict[str, str],
        entity_embeddings: dict[str, list[float]],
    ) -> set[str]:
        """Upsert this chunk's entities; return the set of canonical keys."""
        written: set[str] = set()
        for entity in work.extraction.entities:
            key = key_by_name[entity.name]
            writer.upsert_entity(
                key,
                entity.name,
                entity.type,
                entity.description,
                entity_embeddings.get(entity.name),
            )
            written.add(key)
        return written

    def _write_mentions(
        self,
        writer: Writer,
        work: _ChunkWork,
        key_by_name: dict[str, str],
        written: set[tuple[str, str]],
    ) -> None:
        """Link the chunk to each entity it mentions (idempotent MERGE).

        Records each distinct ``(chunk_id, entity_key)`` in *written* so the run
        report counts the provenance edges actually present in the graph.
        """
        for entity in work.extraction.entities:
            edge = (work.chunk.id, key_by_name[entity.name])
            if edge in written:
                continue
            writer.mention(edge[0], edge[1])
            written.add(edge)

    def _write_relations(
        self,
        writer: Writer,
        work: _ChunkWork,
        key_by_name: dict[str, str],
        written: set[tuple[str, str, str]],
    ) -> None:
        """Create RELATES_TO edges for this chunk (idempotent MERGE).

        Relations whose endpoints were not extracted as entities in this run are
        skipped (their keys are unknown, so no valid edge can be merged). Each
        distinct ``(src_key, rel_type, dst_key)`` is recorded in *written* so the
        report counts the edges actually present in the graph.
        """
        for relation in work.extraction.relations:
            src_key = key_by_name.get(relation.source)
            dst_key = key_by_name.get(relation.target)
            if src_key is None or dst_key is None:
                log.debug(
                    "Skipping relation %s -[%s]-> %s: endpoint not extracted",
                    relation.source,
                    relation.rel_type,
                    relation.target,
                )
                continue
            edge = (src_key, relation.rel_type, dst_key)
            if edge in written:
                continue
            writer.relate(
                src_key,
                relation.rel_type,
                dst_key,
                relation.description,
                relation.confidence,
                source_chunk=work.chunk.id,
            )
            written.add(edge)


def _title_as_subject(document: ParsedDocument) -> Subject:
    return Subject(name=document.title or document.source)


def _by_chunk(found: list[tuple[Chunk, Extraction]]) -> dict[str, Extraction]:
    """Join what was found in the same chunk, e.g. in the rows of a table."""
    joined: dict[str, Extraction] = {}
    for chunk, new in found:
        known = joined.get(chunk.id, Extraction())
        joined[chunk.id] = Extraction(
            entities=[*known.entities, *new.entities],
            relations=[*known.relations, *new.relations],
        )
    return joined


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


def _thing_text(name: str, description: str) -> str:
    return f"{name}: {description}" if description else name
