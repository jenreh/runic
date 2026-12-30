"""runic.rag — Graph-RAG SDK built on runic.ogm and runic.migrate.

This package layers entity/relation extraction, embedding, graph storage, and
hybrid (vector + fulltext + graph-expansion) retrieval on top of the runic
graph OGM. The public surface is the :class:`GraphRAG` facade plus the domain
value objects, configuration, ontology, OGM models, default adapters, and ports
needed to extend or test the pipeline.
"""

from __future__ import annotations

from runic.rag.adapters import (
    DoclingReader,
    DoclingSettings,
    BlockChunker,
    CrossEncoderReranker,
    FulltextRetriever,
    HighLevelRetriever,
    LocalRetriever,
    OllamaEmbedder,
    OntologyExtractor,
    OntologyQuestions,
    OpenAIEmbedder,
    SentenceTransformerEmbedder,
    ParagraphChunker,
    ChunkRetriever,
    PydanticAIExtractor,
    PydanticAISynthesizer,
    RRFReranker,
    TwoStageResolver,
    VectorRetriever,
)
from runic.rag.config import RagSettings, load_settings
from runic.rag.domain import (
    Answer,
    Block,
    Chunk,
    ChunkHit,
    Citation,
    DocumentLayout,
    DocumentRelation,
    EntityHit,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    FailedChunk,
    LayoutItem,
    LeftOut,
    ListItem,
    ParsedDocument,
    QuestionPlan,
    ReadFact,
    RelationHit,
    RetrievalContext,
    ScoredKey,
    StoredDocument,
    Subject,
)
from runic.rag.exceptions import (
    BudgetExceededError,
    ConfigError,
    CorrectionError,
    ExtractionError,
    OntologyError,
    RagError,
    ReadingError,
)
from runic.rag.facade import GraphRAG
from runic.rag.models import (
    Concept,
    ContentDocument,
    ContentElement,
    ContentPage,
    ContentSection,
    Entity,
    Event,
    FactEdge,
    Location,
    Organization,
    Person,
    Product,
    RelationEdge,
)
from runic.rag.models import Chunk as ChunkNode
from runic.rag.ontology import Ontology
from runic.rag.ontology_file import OntologyFile, load_ontology
from runic.rag.ports import (
    Chunker,
    DocumentReader,
    Embedder,
    EntityResolver,
    Extractor,
    GraphStore,
    ChunkSearch,
    QuestionReader,
    Reranker,
    Retriever,
    SubjectExtractor,
    Synthesizer,
    Writer,
)
from runic.rag.services import CorrectionReport, IngestionReport
from runic.rag.store import GraphStore as GraphStoreAdapter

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
    "DocumentRelation",
    "LayoutItem",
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
    "DoclingReader",
    "DoclingSettings",
    "BlockChunker",
    "CrossEncoderReranker",
    "FulltextRetriever",
    "HighLevelRetriever",
    "LocalRetriever",
    "OllamaEmbedder",
    "OntologyExtractor",
    "OntologyQuestions",
    "OpenAIEmbedder",
    "SentenceTransformerEmbedder",
    "ParagraphChunker",
    "ChunkRetriever",
    "PydanticAIExtractor",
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
