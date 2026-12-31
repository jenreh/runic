"""Settings of the steps of ingestion and retrieval."""

from __future__ import annotations

from pydantic import Field

from runic.rag.core.config._base import SettingsSection, section_config
from runic.rag.core.domain import Widen

__all__ = [
    "ChunkingSettings",
    "CommunitySettings",
    "ExtractionSettings",
    "FigureSettings",
    "LimitSettings",
    "ResolutionSettings",
    "RetrievalSettings",
]


class ChunkingSettings(SettingsSection):
    """``RUNIC_RAG_CHUNKING__*``."""

    model_config = section_config("CHUNKING")

    # Characters with the default BlockChunker, tokens with the ParagraphChunker.
    # Only the ParagraphChunker uses the overlap.
    size: int = 1200
    overlap: int = 200


class CommunitySettings(SettingsSection):
    """Groups of things with summaries, for questions about a whole collection."""

    model_config = section_config("COMMUNITIES")

    # True → build_communities() and the mode "global" work.
    enabled: bool = False
    # A community with more things is split into smaller ones.
    max_size: int = Field(default=10, ge=2)
    # A smaller community gets no summary.
    min_size: int = Field(default=3, ge=2)


class ExtractionSettings(SettingsSection):
    """How the model reads the chunks."""

    model_config = section_config("EXTRACTOR")

    # False → only the structure and the embeddings, without a chat model.  The mode
    # ``auto`` then only searches the chunks.
    enabled: bool = True
    # Further tries after a temporary error of the model, with growing waits.
    retries: int = Field(default=5, ge=0)
    # Further readings of a chunk for what was missed; None → 1 with an ontology
    # file, else 0.
    gleaning_passes: int | None = None


class FigureSettings(SettingsSection):
    """What happens with the pictures of a document."""

    model_config = section_config("FIGURES")

    # True → the chat model describes each picture.  This costs money, and a provider in
    # the cloud gets the pictures.
    describe: bool = False


class ResolutionSettings(SettingsSection):
    """When two mentions are the same entity."""

    model_config = section_config("RESOLUTION")

    threshold: float = 0.92
    tiebreak_low: float = 0.82
    tiebreak_high: float = 0.92
    llm_tiebreak: bool = False


class LimitSettings(SettingsSection):
    """Concurrency, rate and cost of the model calls."""

    model_config = section_config("LIMITS")

    concurrency: int = 8
    requests_per_minute: int = 0
    # 0 means unlimited.
    max_llm_calls: int = 0
    max_tokens: int = 0


class RetrievalSettings(SettingsSection):
    """What a question finds and what the model gets."""

    model_config = section_config("RETRIEVAL")

    max_hops: int = 2
    top_k: int = 10
    # Communities given to the model in the mode ``global``.
    top_communities: int = Field(default=10, ge=1)
    # Chunks given to the model.  In the tests with three document sets, 20 chunks held
    # the answer of 169 of 181 questions, and 10 of 139.
    top_chunks: int = Field(default=20, ge=1)
    # Hits that every document gets first when the question names none of them.
    chunks_per_document: int = 1
    # The best hits that are shown together with their neighbours.
    context_hits: int = 3
    context_before: int = 1
    context_after: int = 1
    context_page: bool = False
    context_section: bool = False
    # How far these hits are widened, also over the neighbours.
    widen: Widen = "none"
    # Also show the part or the document that such a hit refers to.
    context_references: bool = False
    # Characters of all chunks given to the model; 0 means unlimited.  A chunk that does
    # not fit is left out as a whole.
    context_max_chars: int = Field(default=120_000, ge=0)
    # Relations given to the model.
    max_facts: int = 60
    # Things or documents that the model reads at most for a complete list.
    max_listed: int = 400
    # Let the model choose the relations and the kind of a question in the mode
    # ``auto``. It needs an ontology file and one more model call.
    plan_questions: bool = True
