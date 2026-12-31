"""runic.rag — Graph-RAG SDK built on runic.ogm and runic.migrate.

This package layers entity/relation extraction, embedding, graph storage, and
hybrid (vector + fulltext + graph-expansion) retrieval on top of the runic
graph OGM. The public surface is the :class:`GraphRAG` facade plus the domain
value objects, configuration, ontology, OGM models, default adapters, and ports
needed to extend or test the pipeline.
"""

from __future__ import annotations

from runic.rag.communities.domain import (
    Cluster,
    CommunityBuildReport,
    CommunityFacts,
    CommunitySummary,
)
from runic.rag.communities.leiden import LeidenDetector
from runic.rag.communities.ports import CommunityDetector, CommunitySummarizer
from runic.rag.communities.summaries import PydanticAICommunitySummarizer
from runic.rag.documents.chunking import BlockChunker, ParagraphChunker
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
from runic.rag.core.config import RagSettings, load_settings
from runic.rag.core.domain import (
    Annex,
    Answer,
    Block,
    Chunk,
    ChunkHit,
    Citation,
    CommunityHit,
    DocumentLayout,
    DocumentName,
    DocumentRelation,
    EntityHit,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    FailedChunk,
    GraphEdge,
    GraphNode,
    LayoutItem,
    LeftOut,
    ListItem,
    ParsedDocument,
    PromptGraphs,
    QuestionPlan,
    ReadFact,
    RelationHit,
    RetrievalContext,
    ScoredKey,
    SmallGraph,
    StoredDocument,
    Subject,
)
from runic.rag.core.exceptions import (
    BudgetExceededError,
    ConfigError,
    CorrectionError,
    ExtractionError,
    OntologyError,
    RagError,
    ReadingError,
)
from runic.rag.facade import GraphRAG
from runic.rag.ontology.models import (
    Concept,
    ContentDocument,
    ContentElement,
    ContentPage,
    ContentSection,
    Entity,
    EntityCommunity,
    Event,
    FactEdge,
    Location,
    Organization,
    Person,
    Product,
    RelationEdge,
)
from runic.rag.ontology.models import Chunk as ChunkNode
from runic.rag.ontology.ontology import Ontology
from runic.rag.ontology.file import OntologyFile, load_ontology
from runic.rag.core.ports import Embedder, GraphStore, Writer
from runic.rag.documents.ports import Chunker, DocumentReader, FigureDescriber
from runic.rag.extraction.ports import EntityResolver, Extractor, SubjectExtractor
from runic.rag.retrieval.ports import (
    ChunkSearch,
    QuestionReader,
    Reranker,
    Retriever,
    Synthesizer,
)
from runic.rag.corrections.service import CorrectionReport
from runic.rag.ingestion.report import IngestionReport
from runic.rag.graph.store import GraphStore as GraphStoreAdapter


__all__ = [  # noqa: RUF022
    # Facade
    "GraphRAG",
    # Configuration
    "RagSettings",
    "load_settings",
    # Ontology
    "Ontology",
    "OntologyFile",
    "load_ontology",
    # Domain value objects
    "DocumentLayout",
    "DocumentName",
    "DocumentRelation",
    "LayoutItem",
    "Annex",
    "Answer",
    "Block",
    "Chunk",
    "ChunkHit",
    "Citation",
    "CorrectionReport",
    "EntityHit",
    "ExtractedEntity",
    "ExtractedRelation",
    "Extraction",
    "FailedChunk",
    "IngestionReport",
    "LeftOut",
    "ListItem",
    "ParsedDocument",
    "QuestionPlan",
    "ReadFact",
    "RelationHit",
    "RetrievalContext",
    "ScoredKey",
    "StoredDocument",
    "Subject",
    # Communities and the graphs of an answer
    "Cluster",
    "CommunityBuildReport",
    "CommunityDetector",
    "CommunityFacts",
    "CommunityHit",
    "CommunitySummarizer",
    "CommunitySummary",
    "EntityCommunity",
    "GraphEdge",
    "GraphNode",
    "LeidenDetector",
    "PromptGraphs",
    "PydanticAICommunitySummarizer",
    "SmallGraph",
    # Exceptions
    "BudgetExceededError",
    "ConfigError",
    "CorrectionError",
    "ExtractionError",
    "OntologyError",
    "RagError",
    "ReadingError",
    # OGM models
    "ChunkNode",
    "Concept",
    "ContentDocument",
    "ContentElement",
    "ContentPage",
    "ContentSection",
    "Entity",
    "Event",
    "FactEdge",
    "Location",
    "Organization",
    "Person",
    "Product",
    "RelationEdge",
    # Default adapters
    "BlockChunker",
    "FulltextRetriever",
    "HighLevelRetriever",
    "LocalRetriever",
    "OntologyExtractor",
    "OntologyQuestions",
    "ParagraphChunker",
    "ChunkRetriever",
    "PydanticAIExtractor",
    "PydanticAIFigureDescriber",
    "PydanticAISynthesizer",
    "RRFReranker",
    "TwoStageResolver",
    "VectorRetriever",
    # Ports + store
    "Chunker",
    "DocumentReader",
    "Embedder",
    "EntityResolver",
    "Extractor",
    "FigureDescriber",
    "GraphStore",
    "GraphStoreAdapter",
    "ChunkSearch",
    "QuestionReader",
    "Reranker",
    "Retriever",
    "SubjectExtractor",
    "Synthesizer",
    "Writer",
]
