"""runic.rag — Graph-RAG SDK built on runic.ogm and runic.migrate.

This package layers entity/relation extraction, embedding, graph storage, and
hybrid (vector + fulltext + graph-expansion) retrieval on top of the runic
graph OGM. The public surface is the :class:`GraphRAG` facade plus the domain
value objects, configuration, ontology, OGM models, default adapters, and ports
needed to extend or test the pipeline.
"""

from __future__ import annotations

from runic.rag.adapters import (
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
    PassageRetriever,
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
    EntityHit,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    LeftOut,
    ListItem,
    ParsedDocument,
    QuestionPlan,
    ReadFact,
    RelationHit,
    RetrievalContext,
    ScoredKey,
    Subject,
)
from runic.rag.exceptions import (
    BudgetExceededError,
    ConfigError,
    CorrectionError,
    OntologyError,
    RagError,
)
from runic.rag.facade import GraphRAG
from runic.rag.models import (
    Concept,
    ContentDocument,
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
    DocumentChunker,
    DocumentParser,
    PdfReader,
    Embedder,
    EntityResolver,
    Extractor,
    GraphStore,
    PassageSearch,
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
    "IngestionReport",
    "LeftOut",
    "ListItem",
    "ParsedDocument",
    "QuestionPlan",
    "ReadFact",
    "RelationHit",
    "RetrievalContext",
    "ScoredKey",
    "Subject",
    # Exceptions
    "BudgetExceededError",
    "ConfigError",
    "CorrectionError",
    "OntologyError",
    "RagError",
    # OGM models
    "ChunkNode",
    "Concept",
    "ContentDocument",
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
    "PassageRetriever",
    "PydanticAIExtractor",
    "PydanticAISynthesizer",
    "RRFReranker",
    "TwoStageResolver",
    "VectorRetriever",
    # Ports + store
    "Chunker",
    "DocumentChunker",
    "DocumentParser",
    "PdfReader",
    "Embedder",
    "EntityResolver",
    "Extractor",
    "GraphStore",
    "GraphStoreAdapter",
    "PassageSearch",
    "QuestionReader",
    "Reranker",
    "Retriever",
    "SubjectExtractor",
    "Synthesizer",
    "Writer",
]
