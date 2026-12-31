"""GraphRAG — the public Tell-Don't-Ask facade for runic.rag (ADR).

:class:`GraphRAG` is the single entry point users touch. It hides all wiring
(Information Hiding): given a driver (or a prebuilt :class:`~runic.rag.graph.store.GraphStore`)
plus the ports it composes an :class:`~runic.rag.services.IngestionService` and a
:class:`~runic.rag.services.RetrievalService` and exposes a few verbs, e.g.
:meth:`bootstrap_schema`, :meth:`ingest_document` and :meth:`query`. Callers tell the
facade what to do; they never reach inside it.

The explicit constructor is the extension seam (DIP): every collaborator is an
injected port, so the whole pipeline is swappable and unit-testable with fakes.
:meth:`with_defaults` is the batteries-included path that builds the production
adapters from :class:`~runic.rag.core.config.RagSettings`.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from runic.rag.communities.leiden import LeidenDetector
from runic.rag.communities.ports import (
    CommunityDetector,
    CommunityStore,
    CommunitySummarizer,
)
from runic.rag.communities.search import CommunitySearch
from runic.rag.communities.service import CommunityService
from runic.rag.communities.summaries import PydanticAICommunitySummarizer
from runic.rag.core.concurrency import BudgetGuard
from runic.rag.core.config import RagSettings, load_settings
from runic.rag.core.exceptions import ConfigError
from runic.rag.core.injection import injected
from runic.rag.core.plugins import EMBEDDERS
from runic.rag.core.ports import Embedder
from runic.rag.corrections.schema import load_corrections
from runic.rag.corrections.service import CorrectionReport, CorrectionService
from runic.rag.documents.ports import Chunker, DocumentReader, FigureDescriber
from runic.rag.extraction.ports import EntityResolver, Extractor
from runic.rag.extraction.tables import load_tables
from runic.rag.graph.store import GraphStore
from runic.rag.ingestion.report import IngestionReport
from runic.rag.ingestion.service import IngestionService
from runic.rag.ontology.ontology import Ontology
from runic.rag.retrieval.lists import ListService
from runic.rag.retrieval.ports import (
    ChunkSearch,
    PromptStore,
    QuestionReader,
    Reranker,
    Retriever,
    Synthesizer,
)
from runic.rag.retrieval.prompt_graphs import prompt_graphs
from runic.rag.retrieval.service import RetrievalService
from runic.rag.versions.metadata import metadata_fields
from runic.rag.versions.service import DocumentService

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping
    from datetime import date

    from runic.rag.communities.domain import CommunityBuildReport
    from runic.rag.core.domain import (
        Answer,
        DocumentRelation,
        ParsedDocument,
        PromptGraphs,
        RetrievalContext,
        StoredDocument,
        Subject,
        Widen,
    )

log = logging.getLogger(__name__)

__all__ = ["GraphRAG"]

# Canonical retriever names the RetrievalService plans around.
_VECTOR = "vector"
_FULLTEXT = "fulltext"
_LOCAL = "local"
_HIGHLEVEL = "highlevel"


class GraphRAG:
    """The public Graph-RAG facade composing ingestion and retrieval.

    Construct via :meth:`with_defaults` for the production adapters, or call the
    constructor directly with explicit ports to swap any stage (the extension
    seam). The facade owns no backend knowledge — it merely wires the injected
    collaborators into the two services and forwards the public verbs.

    Parameters
    ----------
    driver_or_store:
        Either an OGM driver (wrapped in a :class:`~runic.rag.graph.store.GraphStore`)
        or an already-built ``GraphStore`` (used as-is, e.g. with test fakes).
    ontology:
        The entity-type vocabulary + OGM models for bootstrap and extraction.
    chunker, extractor, embedder, resolver:
        Ingestion-side ports.
    retrievers:
        Mapping of retriever name → :class:`~runic.rag.retrieval.ports.Retriever`.
    reranker, synthesizer:
        Retrieval-side ports.
    settings:
        Runtime configuration shared by both services.
    reader:
        Finds the structure of a file in :meth:`ingest_document`. The default is
        the installed reader, or the one that ``settings.reader`` names.
    chunk_search:
        Searches the chunks directly, in every query mode. Without it a query
        only sees the chunks of the entities it finds.
    subject_of:
        Says what a document is about when a call names no subject. The default
        is the title of the document.
    questions:
        The model that plans a question and reads complete lists. It needs an
        ontology file.
    describer:
        Describes the pictures of a document. Without one no picture is read.
    detector, summarizer:
        Find and summarize communities. They are only used with the setting
        ``communities.enabled``.
    """

    def __init__(
        self,
        driver_or_store: Any,
        *,
        ontology: Ontology,
        chunker: Chunker,
        extractor: Extractor,
        embedder: Embedder,
        resolver: EntityResolver,
        retrievers: dict[str, Retriever],
        reranker: Reranker,
        synthesizer: Synthesizer,
        settings: RagSettings,
        budget: BudgetGuard | None = None,
        chunk_search: ChunkSearch | None = None,
        subject_of: Callable[[ParsedDocument], Subject] | None = None,
        questions: QuestionReader | None = None,
        reader: DocumentReader | None = None,
        describer: FigureDescriber | None = None,
        detector: CommunityDetector | None = None,
        summarizer: CommunitySummarizer | None = None,
    ) -> None:
        self._settings = settings
        self._ontology = ontology
        self._store = self._coerce_store(driver_or_store, ontology, settings)
        self._ingestion = IngestionService(
            self._store,
            chunker,
            extractor,
            embedder,
            resolver,
            settings=settings,
            budget_guard=budget,
            ontology=ontology,
            subject_of=subject_of,
            reader=reader,
            describer=describer,
        )
        spec = ontology.spec
        self._documents = DocumentService(self._store, spec)
        self._corrections = (
            CorrectionService(self._store, spec, self._ingestion.embed_texts)
            if spec is not None
            else None
        )
        self._communities: CommunityService | None = None
        search: CommunitySearch | None = None
        if settings.communities.enabled and isinstance(self._store, CommunityStore):
            search = CommunitySearch(self._store, embedder, settings)
            self._communities = CommunityService(
                self._store,
                detector or LeidenDetector(),
                summarizer or PydanticAICommunitySummarizer(settings, budget=budget),
                self._ingestion.embed_texts,
                settings,
            )
        self._retrieval = RetrievalService(
            store=self._store,
            retrievers=retrievers,
            reranker=reranker,
            synthesizer=synthesizer,
            embedder=embedder,
            settings=settings,
            chunk_search=chunk_search,
            lists=ListService(self._store, questions, spec, chunk_search, settings)
            if spec is not None and questions is not None
            else None,
            communities=search.retrieve if search else None,
        )

    # ── Construction ──────────────────────────────────────────────────────────

    @staticmethod
    def _coerce_store(
        driver_or_store: Any, ontology: Ontology, settings: RagSettings
    ) -> GraphStore:
        """Return *driver_or_store* if it is a GraphStore, else wrap the driver."""
        if isinstance(driver_or_store, GraphStore):
            return driver_or_store
        return GraphRAG.build_store(driver_or_store, ontology, settings)

    @staticmethod
    def build_store(
        driver: Any, ontology: Ontology, settings: RagSettings
    ) -> GraphStore:
        """Return a graph store that fits *ontology*.

        With an ontology file it follows typed relations, and the word index
        uses the language of the file.
        """
        spec = ontology.spec
        return GraphStore(
            driver,
            settings,
            schema_models=ontology.schema_models(),
            typed_relations=spec is not None,
            word_language=spec.word_language() if spec else None,
        )

    @classmethod
    def with_defaults(
        cls,
        driver: Any = None,
        *,
        settings: RagSettings | None = None,
        ontology: Ontology | None = None,
        chunker: Chunker | None = None,
        extractor: Extractor | None = None,
        embedder: Embedder | None = None,
        synthesizer: Synthesizer | None = None,
        subject_of: Callable[[ParsedDocument], Subject] | None = None,
        questions: QuestionReader | None = None,
        reader: DocumentReader | None = None,
        describer: FigureDescriber | None = None,
        detector: CommunityDetector | None = None,
        summarizer: CommunitySummarizer | None = None,
    ) -> GraphRAG:
        """Build a fully-wired :class:`GraphRAG` with the production adapters.

        Loads settings from the environment when *settings* is ``None`` and
        builds a driver from ``settings.database.backend`` when *driver* is ``None``
        (FalkorDB on localhost by default, otherwise Neo4j). The default adapter
        stack is the block chunker, the pydantic-ai extractor, the embedder of
        ``settings.embedding.provider``, the two-stage resolver, the four retrievers (vector, fulltext,
        local, high-level), the RRF reranker, and the pydantic-ai synthesizer.

        *chunker*, *extractor*, *embedder*, *synthesizer*, *questions*, *reader*,
        *detector* and *summarizer* replace the default adapter of that name. Without the argument, an object that the
        application has registered for the port is used, e.g. with
        ``service_registry().register_as(Embedder, mine)`` of appkit-commons. With an ontology file the defaults
        are the extractor for the types of the file and a model that plans the
        questions, and *subject_of* says what a document is about.

        No model reads the pictures of a document by default. It does with
        ``settings.figures.describe`` or with a *describer* of your own.
        """
        settings = settings or load_settings()
        ontology = ontology or cls._load_ontology(settings)
        driver = driver if driver is not None else cls._build_driver(settings)

        from runic.rag.documents.chunking import BlockChunker
        from runic.rag.documents.figures import PydanticAIFigureDescriber
        from runic.rag.extraction.extractor import PydanticAIExtractor
        from runic.rag.extraction.ontology_extractor import OntologyExtractor
        from runic.rag.extraction.resolution import TwoStageResolver
        from runic.rag.retrieval.chunk_search import ChunkRetriever
        from runic.rag.retrieval.questions import OntologyQuestions
        from runic.rag.retrieval.reranking import RRFReranker
        from runic.rag.retrieval.retrievers import (
            FulltextRetriever,
            HighLevelRetriever,
            LocalRetriever,
            VectorRetriever,
        )
        from runic.rag.retrieval.synthesis import PydanticAISynthesizer

        spec = ontology.spec
        chunk_size = spec.content.chunk_size if spec else settings.chunking.size
        store = cls.build_store(driver, ontology, settings)
        chunker = chunker or injected(Chunker)
        extractor = extractor or injected(Extractor)
        synthesizer = synthesizer or injected(Synthesizer)
        questions = questions or injected(QuestionReader)
        reader = reader or injected(DocumentReader)
        describer = describer or injected(FigureDescriber)
        embedder = embedder or injected(Embedder) or cls._build_embedder(settings)
        if describer is None and settings.figures.describe:
            describer = PydanticAIFigureDescriber(settings)
        # One shared budget spans ingestion AND the query path (extraction,
        # high-level keyword extraction, synthesis) so max_llm_calls/max_tokens
        # cap the whole run rather than each component in isolation.
        budget = BudgetGuard(
            max_llm_calls=settings.limits.max_llm_calls,
            max_tokens=settings.limits.max_tokens,
        )
        retrievers: dict[str, Retriever] = {
            _VECTOR: VectorRetriever(store, embedder, settings),
            _FULLTEXT: FulltextRetriever(store, settings),
            _LOCAL: LocalRetriever(store, embedder, settings),
            _HIGHLEVEL: HighLevelRetriever(store, settings, budget=budget),
        }
        return cls(
            store,
            ontology=ontology,
            chunker=chunker or BlockChunker(size=chunk_size),
            extractor=extractor
            or (
                OntologyExtractor(settings, spec)
                if spec
                else PydanticAIExtractor(settings)
            ),
            embedder=embedder,
            resolver=TwoStageResolver(settings),
            retrievers=retrievers,
            reranker=RRFReranker(),
            synthesizer=synthesizer or PydanticAISynthesizer(settings, budget=budget),
            settings=settings,
            budget=budget,
            reader=reader,
            describer=describer,
            subject_of=subject_of,
            questions=questions
            or (OntologyQuestions(settings, spec, budget=budget) if spec else None),
            detector=detector or injected(CommunityDetector),
            summarizer=summarizer or injected(CommunitySummarizer),
            chunk_search=ChunkRetriever(
                store,
                embedder,
                settings,
                filters=[field.name for field in metadata_fields(spec, "chunk")],
            ),
        )

    @staticmethod
    def _load_ontology(settings: RagSettings) -> Ontology:
        """Return the ontology that *settings* names, or the built-in one."""
        if settings.ontology_file:
            return Ontology.from_file(settings.ontology_file)
        return Ontology.default()

    @staticmethod
    def _build_driver(settings: RagSettings) -> Any:
        """Create an OGM driver for the configured backend."""
        from runic.ogm.driver.factory import create_driver

        return create_driver(
            settings.database.backend, **settings.database.connection()
        )

    @staticmethod
    def _build_embedder(settings: RagSettings) -> Embedder:
        """Create the embedder of the plugin that ``embedding.provider`` names."""
        return EMBEDDERS.load(settings.embedding.provider).build(settings.embedding)

    @property
    def ontology(self) -> Ontology:
        """The entity types of this graph."""
        return self._ontology

    # ── Public verbs (Tell-Don't-Ask) ──────────────────────────────────────────

    def bootstrap_schema(self) -> None:
        """Create the entity types and indexes for the ontology (idempotent)."""
        self._store.bootstrap_schema()

    def ingest_text(
        self,
        text: str,
        *,
        source: str,
        metadata: dict[str, Any] | None = None,
        relations: Iterable[DocumentRelation] = (),
        replaces: str | Path | None = None,
    ) -> IngestionReport:
        """Ingest *text* tagged with *source*; return the ingestion report.

        See :meth:`ingest_document` for the other arguments.
        """
        report = self._ingestion.ingest(
            text,
            source=source,
            metadata=metadata,
            relations=relations,
            replaces=replaces,
        )
        return self._changed(report)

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
        """Load and ingest the document at *path*; return the ingestion report.

        *source* identifies the document in the graph, by default with its path. Set
        it for a file with a temporary name, e.g. an upload. *subject* says what the
        document is about, e.g. one product. *metadata* holds the ``product``, the
        ``version``, the ``language`` and the dates ``valid_from`` and ``valid_to`` of the
        document, and values for the metadata fields of the ontology file.

        *relations* says what this document is for others, e.g. an annex of a contract.
        They take the place of the relations of the same kinds that an earlier call has
        stated. See :class:`~runic.rag.core.domain.DocumentRelation` for the kinds, and
        :meth:`relate_documents` for a relation without a new ingestion.

        *replaces* is short for the relation to the old version of this document. The old
        version stays in the graph, and questions leave it out from then on. A changed
        file with the same source deletes the old text instead.
        """
        report = self._ingestion.ingest_document(
            path,
            source=source,
            subject=subject,
            metadata=metadata,
            relations=relations,
            replaces=replaces,
        )
        return self._changed(report)

    def ingest_parsed(
        self,
        document: ParsedDocument,
        *,
        subject: Subject | None = None,
        relations: Iterable[DocumentRelation] = (),
        replaces: str | Path | None = None,
    ) -> IngestionReport:
        """Ingest a document that the application has already read.

        Its metadata belongs into ``document.metadata``. See :meth:`ingest_document` for
        the other arguments.
        """
        report = self._ingestion.ingest_parsed(
            document, subject=subject, relations=relations, replaces=replaces
        )
        return self._changed(report)

    def ingest_rows(
        self,
        path: str | Path,
        *,
        mapping: str | Path,
        metadata: dict[str, Any] | None = None,
        relations: Iterable[DocumentRelation] = (),
        replaces: str | Path | None = None,
    ) -> IngestionReport:
        """Ingest the tables of a CSV file or a spreadsheet without a model.

        *mapping* is a YAML file that says what the columns mean, see
        :mod:`runic.rag.extraction.tables`. Its entries for the file name of *path* are used. See
        :meth:`ingest_document` for the other arguments.
        """
        spec = self._ontology.spec
        if spec is None:
            raise ConfigError("Tables need an ontology file.")
        name = Path(path).name
        tables = [table for table in load_tables(mapping, spec) if table.file == name]
        if not tables:
            raise ConfigError(f"{mapping} has no table for the file {name}")
        report = self._ingestion.ingest_table(
            path, tables, metadata=metadata, relations=relations, replaces=replaces
        )
        return self._changed(report)

    def extract_missing(self) -> IngestionReport:
        """Read the stored chunks that have no entities yet; return the report.

        These are the chunks that failed, and those of an ingestion with the
        extraction turned off. The files are not needed. With corrections by hand,
        call :meth:`apply_corrections` afterwards.
        """
        return self._changed(self._ingestion.extract_missing())

    def build_communities(self, *, dry_run: bool = False) -> CommunityBuildReport:
        """Group the things of the graph and let the model summarize each group.

        It reads only the graph and can run at any time, e.g. every night. Unchanged
        communities come from the cache, so they cost nothing again. With *dry_run*
        no model is asked. It needs ``communities.enabled``.
        """
        if self._communities is None:
            raise ConfigError(
                "Communities are turned off. Set RUNIC_RAG_COMMUNITIES__ENABLED=true."
            )
        return self._communities.build(dry_run=dry_run)

    def graphs(self, context: RetrievalContext) -> PromptGraphs:
        """Return the structure graph and the thing graph behind *context*.

        *context* can be stored and passed later.  Chunks that were replaced since
        then are named in ``missing``.
        """
        if not isinstance(self._store, PromptStore):
            raise ConfigError("This store cannot show the graphs of an answer.")
        return prompt_graphs(self._store, context, self._ontology.spec)

    def _changed(self, report: IngestionReport) -> IngestionReport:
        """Let the communities follow an ingestion.

        A document without text is removed, and then *report* has written nothing.
        """
        self._forget_removed_documents()
        if report.chunks or report.entities or report.relations:
            self._mark_communities_outdated()
        return report

    def _forget_removed_documents(self) -> None:
        """Delete what a build has written while a document was being removed."""
        if isinstance(self._store, CommunityStore):
            self._store.forget_removed_documents()

    def _mark_communities_outdated(self) -> None:
        if isinstance(self._store, CommunityStore):
            self._store.mark_communities_outdated()

    def remove_document(self, source: str) -> int:
        """Remove a document and what only it supports; return its chunk count."""
        removed = self._ingestion.remove_document(source)
        self._forget_removed_documents()
        return removed

    def apply_corrections(self, path: str | Path) -> CorrectionReport:
        """Apply the corrections by hand from the file at *path*.

        Call this after each ingestion, because a new reading writes a removed fact
        again. See :mod:`runic.rag.corrections.schema` for the file.
        """
        if self._corrections is None:
            raise ConfigError("Corrections need an ontology file.")
        report = self._corrections.apply(load_corrections(path))
        self._documents.find_again()
        self._mark_communities_outdated()
        return report

    def find_gaps(self) -> dict[str, int]:
        """Return how often a thing has no text or a chunk no place; empty if never.

        See :mod:`runic.rag.graph.gaps` for the kinds of gaps.
        """
        return self._store.find_gaps()

    def query(
        self,
        q: str,
        *,
        mode: str = "auto",
        only: Mapping[str, Any] | None = None,
        as_of: date | str | None = None,
        include_outdated: bool = False,
        include_related: bool | Collection[str] = False,
        widen: Widen | None = None,
    ) -> Answer:
        """Answer *q* using the configured retrievers; return a cited Answer.

        *only* keeps chunks whose fields have these exact values, e.g.
        ``{"source": "manual.pdf"}``.

        A document that is not valid on the day *as_of*, today by default, is left out,
        except if *only* names its source.  *include_outdated* keeps all documents.

        If *only* names the source of a document, *include_related* also covers its
        annexes, also those that it took over from an older version, and the documents
        that amend it.  For an annex it covers its valid contracts.  A list of kinds
        chooses other relations, e.g. ``["references"]``.

        *widen* shows the best hits with their ``section``, ``chapter`` or whole
        ``document``.  Without it, the setting ``retrieval.widen`` counts.
        """
        return self._retrieval.query(
            q,
            mode=mode,
            only=only,
            as_of=as_of,
            include_outdated=include_outdated,
            include_related=include_related,
            widen=widen,
        )

    def retrieve(
        self,
        q: str,
        *,
        mode: str = "auto",
        only: Mapping[str, Any] | None = None,
        as_of: date | str | None = None,
        include_outdated: bool = False,
        include_related: bool | Collection[str] = False,
        widen: Widen | None = None,
    ) -> RetrievalContext:
        """Return the evidence for *q* without asking the model for an answer.

        See :meth:`query` for the arguments.
        """
        return self._retrieval.retrieve(
            q,
            mode=mode,
            only=only,
            as_of=as_of,
            include_outdated=include_outdated,
            include_related=include_related,
            widen=widen,
        )

    def list_documents(
        self, *, as_of: date | str | None = None
    ) -> list[StoredDocument]:
        """Return all documents with their metadata and relations, sorted by source.

        Each one says whether it is valid on the day *as_of*, today by default, which
        document has replaced it, and which annexes it has, also those that it took over
        from an older version.
        """
        return self._documents.listed(as_of)

    def relate_documents(self, source: str, kind: str, target: str) -> bool:
        """State what a document is for another one, without a new ingestion.

        ``relate_documents("annex-c.pdf", "annex_of", "contract-a.pdf")`` says that the
        first document is an annex of the second one. See
        :class:`~runic.rag.core.domain.DocumentRelation` for the kinds. This also confirms a
        relation that was only suggested.

        *source* must be in the graph. *target* can arrive later, and then this returns
        False.
        """
        found = self._documents.relate(source, kind, target)
        self._mark_communities_outdated()
        return found

    def unrelate_documents(self, source: str, kind: str, target: str) -> bool:
        """Take a relation between two documents back, or reject a suggestion.

        It stays away until somebody states it again. Returns False if there was none.
        """
        changed = self._documents.unrelate(source, kind, target)
        if changed:
            self._mark_communities_outdated()
        return changed
