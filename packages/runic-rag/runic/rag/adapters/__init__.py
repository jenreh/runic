"""The public path of the adapters. Each one is in its feature."""

from __future__ import annotations


from runic.rag.adapters import documents
from runic.rag.core.llm import build_agent, build_chat_model
from runic.rag.documents.chunking import BlockChunker, ParagraphChunker
from runic.rag.extraction.extractor import PydanticAIExtractor
from runic.rag.documents.figures import PydanticAIFigureDescriber
from runic.rag.extraction.ontology_extractor import OntologyExtractor
from runic.rag.retrieval.chunk_search import ChunkRetriever
from runic.rag.retrieval.questions import OntologyQuestions
from runic.rag.documents.readers import make_reader
from runic.rag.retrieval.reranking import RRFReranker
from runic.rag.extraction.resolution import (
    LlmTiebreaker,
    TwoStageResolver,
    normalize_text,
)
from runic.rag.retrieval.retrievers import (
    FulltextRetriever,
    HighLevelRetriever,
    LocalRetriever,
    ThemeKeywords,
    VectorRetriever,
)
from runic.rag.retrieval.synthesis import PydanticAISynthesizer


__all__ = [
    "BlockChunker",
    "ChunkRetriever",
    "FulltextRetriever",
    "HighLevelRetriever",
    "LlmTiebreaker",
    "LocalRetriever",
    "OntologyExtractor",
    "OntologyQuestions",
    "ParagraphChunker",
    "PydanticAIExtractor",
    "PydanticAIFigureDescriber",
    "PydanticAISynthesizer",
    "RRFReranker",
    "ThemeKeywords",
    "TwoStageResolver",
    "VectorRetriever",
    "build_agent",
    "build_chat_model",
    "documents",
    "make_reader",
    "normalize_text",
]
