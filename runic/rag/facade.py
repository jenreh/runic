"""GraphRAG — the public Tell-Don't-Ask facade for runic.rag (ADR).

:class:`GraphRAG` is the single entry point users touch. It hides all wiring
(Information Hiding): given a driver (or a prebuilt :class:`~runic.rag.store.GraphStore`)
plus the ports it composes an :class:`~runic.rag.services.IngestionService` and a
:class:`~runic.rag.services.RetrievalService` and exposes a few verbs, e.g.
:meth:`bootstrap_schema`, :meth:`ingest_document` and :meth:`query`. Callers tell the
facade what to do; they never reach inside it.

The explicit constructor is the extension seam (DIP): every collaborator is an
injected port, so the whole pipeline is swappable and unit-testable with fakes.
:meth:`with_defaults` is the batteries-included path that builds the production
adapters from :class:`~runic.rag.config.RagSettings`.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from runic.rag.concurrency import BudgetGuard
from runic.rag.config import RagSettings, load_settings, reveal_secret
from runic.rag.corrections import load_corrections
from runic.rag.exceptions import ConfigError
from runic.rag.ontology import Ontology
from runic.rag.services import (
    CorrectionReport,
    CorrectionService,
    IngestionReport,
    IngestionService,
    ListService,
    RetrievalService,
)
from runic.rag.store import GraphStore
from runic.rag.tables import load_tables

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from runic.rag.domain import Answer, ParsedDocument, RetrievalContext, Subject
    from runic.rag.ports import (
        Chunker,
        DocumentChunker,
        DocumentParser,
        Embedder,
        EntityResolver,
        Extractor,
        PassageSearch,
        PdfReader,
        QuestionReader,
        Reranker,
        Retriever,
        Synthesizer,
    )

log = logging.getLogger(__name__)

__all__ = ["GraphRAG"]

# Canonical retriever names the RetrievalService plans around.
_VECTOR = "vector"
_FULLTEXT = "fulltext"
_LOCAL = "local"
_HIGHLEVEL = "highlevel"

# Passages for the model with an ontology file.  In the tests with three document
# sets, 20 passages held the answer of 169 of 181 questions, and 10 of 139.
_TYPED_PASSAGES = 20


class GraphRAG:
    """The public Graph-RAG facade composing ingestion and retrieval.

    Construct via :meth:`with_defaults` for the production adapters, or call the
    constructor directly with explicit ports to swap any stage (the extension
    seam). The facade owns no backend knowledge — it merely wires the injected
    collaborators into the two services and forwards the public verbs.

    Parameters
    ----------
    driver_or_store:
        Either an OGM driver (wrapped in a :class:`~runic.rag.store.GraphStore`)
        or an already-built ``GraphStore`` (used as-is, e.g. with test fakes).
    ontology:
        The entity-type vocabulary + OGM models for bootstrap and extraction.
    chunker, extractor, embedder, resolver:
        Ingestion-side ports.
    retrievers:
        Mapping of retriever name → :class:`~runic.rag.ports.Retriever`.
    reranker, synthesizer:
        Retrieval-side ports.
    settings:
        Runtime configuration shared by both services.
    document_parser, document_chunker:
        Optional file-oriented ingestion ports forwarded to
        :class:`~runic.rag.services.IngestionService`. Both default to ``None``
        (the unchanged built-in :meth:`ingest_document` path); inject e.g. the
        ``runic-rag-docling`` adapters here to parse/chunk documents
        structure-aware. The core imports no document backend.
    pdf_reader:
        Reads ``.pdf`` files in the built-in document path. Without it
        ``settings.pdf_backend`` names the adapter.
    passages:
        Searches the passages directly, in every query mode. Without it a query
        only sees the passages of the entities it finds.
    subject_of:
        Says what a document is about when a call names no subject. The default
        is the title of the document.
    questions:
        The model that plans a question and reads complete lists. It needs an
        ontology file.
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
        document_parser: DocumentParser | None = None,
        document_chunker: DocumentChunker | None = None,
        passages: PassageSearch | None = None,
        subject_of: Callable[[ParsedDocument], Subject] | None = None,
        questions: QuestionReader | None = None,
        pdf_reader: PdfReader | None = None,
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
            document_parser=document_parser,
            document_chunker=document_chunker,
            subject_of=subject_of,
            pdf_reader=pdf_reader,
        )
        spec = ontology.spec
        self._corrections = (
            CorrectionService(self._store, spec, self._ingestion.embed_texts)
            if spec is not None
            else None
        )
        self._retrieval = RetrievalService(
            store=self._store,
            retrievers=retrievers,
            reranker=reranker,
            synthesizer=synthesizer,
            embedder=embedder,
            settings=settings,
            passages=passages,
            lists=ListService(self._store, questions, spec, passages, settings)
            if spec is not None and questions is not None
            else None,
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
        document_parser: DocumentParser | None = None,
        document_chunker: DocumentChunker | None = None,
        extractor: Extractor | None = None,
        embedder: Embedder | None = None,
        synthesizer: Synthesizer | None = None,
        subject_of: Callable[[ParsedDocument], Subject] | None = None,
        questions: QuestionReader | None = None,
        pdf_reader: PdfReader | None = None,
    ) -> GraphRAG:
        """Build a fully-wired :class:`GraphRAG` with the production adapters.

        Loads settings from the environment when *settings* is ``None`` and
        builds a driver from ``settings.backend`` when *driver* is ``None``
        (FalkorDB on localhost by default, otherwise Neo4j). The default adapter
        stack is the paragraph chunker, the pydantic-ai extractor, the OpenAI
        embedder, the two-stage resolver, the four retrievers (vector, fulltext,
        local, high-level), the RRF reranker, and the pydantic-ai synthesizer.

        *document_parser* / *document_chunker* are optional, already-built
        file-oriented ports forwarded to the constructor; both default to
        ``None`` (the unchanged built-in document path). This path imports no
        document backend — an add-on (e.g. ``runic-rag-docling``) builds the
        port and passes it in, so the default stack stays dependency-light.

        *extractor*, *embedder*, *synthesizer* and *questions* replace the default
        adapter of that name. With an ontology file the defaults are the block
        chunker, the extractor for the types of the file and a model that plans
        the questions, and *subject_of* says what a document is about.
        """
        settings = settings or load_settings()
        ontology = ontology or cls._load_ontology(settings)
        driver = driver if driver is not None else cls._build_driver(settings)

        from runic.rag.adapters import (
            BlockChunker,
            FulltextRetriever,
            HighLevelRetriever,
            LocalRetriever,
            OntologyExtractor,
            OntologyQuestions,
            ParagraphChunker,
            PassageRetriever,
            PydanticAIExtractor,
            PydanticAISynthesizer,
            RRFReranker,
            TwoStageResolver,
            VectorRetriever,
        )

        spec = ontology.spec
        if settings.top_passages is None and spec is not None:
            settings = settings.model_copy(update={"top_passages": _TYPED_PASSAGES})
        store = cls.build_store(driver, ontology, settings)
        embedder = embedder or cls._build_embedder(settings)
        # One shared budget spans ingestion AND the query path (extraction,
        # high-level keyword extraction, synthesis) so max_llm_calls/max_tokens
        # cap the whole run rather than each component in isolation.
        budget = BudgetGuard(
            max_llm_calls=settings.max_llm_calls, max_tokens=settings.max_tokens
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
            chunker=BlockChunker(size=spec.content.chunk_size)
            if spec
            else ParagraphChunker(settings),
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
            document_parser=document_parser,
            document_chunker=document_chunker,
            pdf_reader=pdf_reader,
            subject_of=subject_of,
            questions=questions
            or (OntologyQuestions(settings, spec, budget=budget) if spec else None),
            passages=PassageRetriever(
                store,
                embedder,
                settings,
                filters=[f.name for f in spec.metadata_for("passage")] if spec else (),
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

        backend = settings.backend
        if backend == "neo4j":
            return create_driver(
                "neo4j",
                host=_neo4j_host(settings.neo4j_uri),
                port=_neo4j_port(settings.neo4j_uri),
                database=settings.neo4j_database,
                username=settings.neo4j_username or "",
                password=reveal_secret(settings.neo4j_password),
            )
        if backend == "memgraph":
            return create_driver(
                "memgraph",
                host=_neo4j_host(settings.memgraph_uri),
                port=_neo4j_port(settings.memgraph_uri),
                database=settings.memgraph_database,
                username=settings.memgraph_username or "",
                password=reveal_secret(settings.memgraph_password),
            )
        if backend == "relatedb":
            scheme = (settings.relatedb_uri or "").partition("://")[0]
            return create_driver(
                "relatedb",
                host=_neo4j_host(settings.relatedb_uri),
                port=_neo4j_port(settings.relatedb_uri),
                database=settings.relatedb_database,
                username=settings.relatedb_username,
                password=reveal_secret(settings.relatedb_password),
                encrypted="+s" in scheme,
            )
        if backend == "arcadedb":
            return create_driver(
                "arcadedb",
                host=settings.arcadedb_host,
                port=settings.arcadedb_port,
                database=settings.arcadedb_database,
                username=settings.arcadedb_username,
                password=reveal_secret(settings.arcadedb_password),
            )
        if backend == "age":
            return create_driver(
                "age",
                host=settings.age_host,
                port=settings.age_port,
                database=settings.age_database,
                graph=settings.age_graph,
                username=settings.age_username,
                password=reveal_secret(settings.age_password),
            )
        if backend == "neptune":
            return create_driver(
                "neptune",
                endpoint=settings.neptune_endpoint or "",
                port=settings.neptune_port,
                use_iam_auth=settings.neptune_use_iam_auth,
                region=settings.neptune_region,
            )
        if backend == "neptune_analytics":
            return create_driver(
                "neptune_analytics",
                graph_id=settings.neptune_analytics_graph_id or "",
                region=settings.neptune_analytics_region,
            )
        return create_driver(
            "falkordb",
            host=settings.falkordb_host,
            port=settings.falkordb_port,
            graph=settings.falkordb_graph,
        )

    @staticmethod
    def _build_embedder(settings: RagSettings) -> Any:
        """Create the embedder for the configured embedding provider.

        Mirrors :meth:`_build_driver`: ``embedding_provider`` selects
        :class:`~runic.rag.adapters.OllamaEmbedder`,
        :class:`~runic.rag.adapters.SentenceTransformerEmbedder` or the default
        :class:`~runic.rag.adapters.OpenAIEmbedder`, independently of the model
        provider.
        """
        from runic.rag.adapters import (
            OllamaEmbedder,
            OpenAIEmbedder,
            SentenceTransformerEmbedder,
        )

        if settings.embedding_provider == "sentence-transformers":
            return SentenceTransformerEmbedder(settings)
        if settings.embedding_provider == "ollama":
            return OllamaEmbedder(settings)
        return OpenAIEmbedder(settings)

    @property
    def ontology(self) -> Ontology:
        """The entity types of this graph."""
        return self._ontology

    # ── Public verbs (Tell-Don't-Ask) ──────────────────────────────────────────

    def bootstrap_schema(self) -> None:
        """Create the entity types and indexes for the ontology (idempotent)."""
        self._store.bootstrap_schema()

    def ingest_text(self, text: str, *, source: str) -> IngestionReport:
        """Ingest *text* tagged with *source*; return the ingestion report."""
        return self._ingestion.ingest(text, source=source)

    def ingest_document(
        self,
        path: str | Path,
        *,
        subject: Subject | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> IngestionReport:
        """Load and ingest the document at *path*; return the ingestion report.

        *subject* says what the document is about, e.g. one product. *metadata*
        holds values for the metadata fields of the ontology file.
        """
        return self._ingestion.ingest_document(path, subject=subject, metadata=metadata)

    def ingest_parsed(
        self, document: ParsedDocument, *, subject: Subject | None = None
    ) -> IngestionReport:
        """Ingest a document that the application has already read."""
        return self._ingestion.ingest_parsed(document, subject=subject)

    def ingest_rows(self, path: str | Path, *, mapping: str | Path) -> IngestionReport:
        """Ingest the tables of a CSV file or a spreadsheet without a model.

        *mapping* is a YAML file that says what the columns mean, see
        :mod:`runic.rag.tables`. Its entries for the file name of *path* are used.
        """
        spec = self._ontology.spec
        if spec is None:
            raise ConfigError("Tables need an ontology file.")
        name = Path(path).name
        tables = [table for table in load_tables(mapping, spec) if table.file == name]
        if not tables:
            raise ConfigError(f"{mapping} has no table for the file {name}")
        return self._ingestion.ingest_table(path, tables)

    def remove_document(self, source: str) -> int:
        """Remove a document and what only it supports; return its passage count."""
        return self._ingestion.remove_document(source)

    def apply_corrections(self, path: str | Path) -> CorrectionReport:
        """Apply the corrections by hand from the file at *path*.

        Call this after each ingestion, because a new reading writes a removed fact
        again. See :mod:`runic.rag.corrections` for the file.
        """
        if self._corrections is None:
            raise ConfigError("Corrections need an ontology file.")
        return self._corrections.apply(load_corrections(path))

    def find_gaps(self) -> dict[str, int]:
        """Return how often a thing has no text or a passage no place; empty if never.

        See :mod:`runic.rag.gaps` for the kinds of gaps.
        """
        return self._store.find_gaps()

    def query(
        self, q: str, *, mode: str = "auto", only: Mapping[str, Any] | None = None
    ) -> Answer:
        """Answer *q* using the configured retrievers; return a cited Answer.

        *only* keeps passages whose fields have these exact values, e.g.
        ``{"source": "manual.pdf"}``.
        """
        return self._retrieval.query(q, mode=mode, only=only)

    def retrieve(
        self, q: str, *, mode: str = "auto", only: Mapping[str, Any] | None = None
    ) -> RetrievalContext:
        """Return the evidence for *q* without asking the model for an answer."""
        return self._retrieval.retrieve(q, mode=mode, only=only)


def _neo4j_host(uri: str | None) -> str:
    """Extract the host from a ``bolt://host:port`` URI (default localhost)."""
    if not uri:
        return "localhost"
    rest = uri.split("://", 1)[-1]
    return rest.split(":", 1)[0] or "localhost"


def _neo4j_port(uri: str | None) -> int:
    """Extract the port from a ``bolt://host:port`` URI (default 7687)."""
    if not uri or ":" not in uri.split("://", 1)[-1]:
        return 7687
    rest = uri.split("://", 1)[-1]
    tail = rest.split(":", 1)[1].split("/", 1)[0]
    try:
        return int(tail)
    except ValueError:
        return 7687
