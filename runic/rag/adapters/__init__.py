"""runic.rag adapters — concrete implementations of the runic.rag ports.

Adapters wrap external concerns (LLMs, embedding providers, graph dialects,
document loaders) behind the Protocols defined in :mod:`runic.rag.ports`. This
module re-exports the public adapter classes so callers and the facade can wire
them from one place.
"""

from __future__ import annotations

from runic.rag.adapters import documents
from runic.rag.adapters._llm import build_agent, build_chat_model
from runic.rag.adapters.chunking import BlockChunker, ParagraphChunker
from runic.rag.adapters.embedding import OllamaEmbedder, OpenAIEmbedder
from runic.rag.adapters.extraction import PydanticAIExtractor
from runic.rag.adapters.local_embedding import SentenceTransformerEmbedder
from runic.rag.adapters.ontology_extraction import OntologyExtractor
from runic.rag.adapters.passages import PassageRetriever
from runic.rag.adapters.pdf import PyMuPDFReader, Pypdfium2Reader, make_pdf_reader
from runic.rag.adapters.questions import OntologyQuestions
from runic.rag.adapters.reranking import CrossEncoderReranker, RRFReranker
from runic.rag.adapters.resolution import (
    LlmTiebreaker,
    TwoStageResolver,
    normalize_text,
)
from runic.rag.adapters.retrieval import (
    FulltextRetriever,
    HighLevelRetriever,
    LocalRetriever,
    ThemeKeywords,
    VectorRetriever,
)
from runic.rag.adapters.synthesis import PydanticAISynthesizer

__all__ = [
    "BlockChunker",
    "CrossEncoderReranker",
    "FulltextRetriever",
    "HighLevelRetriever",
    "LlmTiebreaker",
    "LocalRetriever",
    "OllamaEmbedder",
    "OntologyExtractor",
    "OntologyQuestions",
    "OpenAIEmbedder",
    "ParagraphChunker",
    "PassageRetriever",
    "PyMuPDFReader",
    "PydanticAIExtractor",
    "PydanticAISynthesizer",
    "Pypdfium2Reader",
    "RRFReranker",
    "SentenceTransformerEmbedder",
    "ThemeKeywords",
    "TwoStageResolver",
    "VectorRetriever",
    "build_agent",
    "build_chat_model",
    "documents",
    "make_pdf_reader",
    "normalize_text",
]
