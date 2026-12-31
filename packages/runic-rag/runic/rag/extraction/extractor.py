"""LLM-backed entity/relation extraction adapter (ADR-006 hybrid constraint).

:class:`PydanticAIExtractor` implements the :class:`~runic.rag.extraction.ports.Extractor`
port using a pydantic-ai :class:`~pydantic_ai.Agent`. It enforces the *hybrid*
extraction contract:

* Entity ``type`` is **constrained** to the ontology vocabulary supplied per
  call. A dynamic :class:`enum.Enum` restricts the structured-output schema so
  the model can only emit known types.
* Relation ``rel_type`` is a **free** string (LLM-proposed), defaulting to
  ``"RELATES_TO"`` when the model omits it.

The agent is built once from :class:`~runic.rag.core.config.RagSettings` via
:func:`runic.rag.core.llm.build_agent`; a fresh per-call structured output
type is supplied to :meth:`~pydantic_ai.Agent.run_sync` so a single agent can
serve any ontology. ``gleaning_passes`` (default 0) triggers extra extraction
rounds whose results are merged, improving recall on dense chunks.  How the model is
asked and what happens when it fails is in :mod:`._read_chunk`.
"""

from __future__ import annotations

import enum
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from runic.rag.core.config import RagSettings
from runic.rag.core.domain import Chunk, ExtractedEntity, ExtractedRelation, Extraction
from runic.rag.core.text import DATA_RULE
from runic.rag.extraction.read_chunk import ENDS_PROMPT, ChunkReader

if TYPE_CHECKING:
    from pydantic_ai import Agent

__all__ = ["PydanticAIExtractor"]

_DEFAULT_REL_TYPE = "RELATES_TO"

_SYSTEM_PROMPT = (
    "You are a meticulous information-extraction engine for a knowledge graph. "
    "Read the provided text chunk and extract the entities it mentions and the "
    "directed relations between them.\n"
    "Rules:\n"
    "- Only assign an entity `type` from the allowed set; pick the closest fit.\n"
    "- Use the exact surface name of each entity as it appears in the text.\n"
    "- For relations, set `source` and `target` to entity names you also list "
    "in `entities`, and choose a concise UPPER_SNAKE_CASE `rel_type` verb "
    "phrase (e.g. WORKS_AT, FOUNDED, LOCATED_IN).\n"
    "- Prefer precision: omit anything not supported by the text. If there are "
    "no entities or relations, return empty lists."
) + DATA_RULE

_GLEAN_PROMPT = (
    "Re-read the SAME text chunk and extract ONLY entities and relations you "
    "missed before. Do not repeat anything already returned. Return empty "
    "lists if nothing new is found."
)


class _RelationModel(BaseModel):
    """Structured-output relation (rel_type is a free LLM-proposed string)."""

    source: str
    target: str
    rel_type: str = Field(default=_DEFAULT_REL_TYPE)
    description: str = Field(default="")
    confidence: float = Field(default=1.0)


def _entity_type_enum(entity_types: tuple[str, ...]) -> type[enum.Enum]:
    """Build a string-valued :class:`enum.Enum` over the ontology vocabulary.

    The enum *member values* are the type names, so pydantic serialises and
    validates against the exact strings while the JSON schema advertises them
    as the only permitted choices (the ADR-006 type constraint).
    """
    return enum.Enum(  # type: ignore[return-value]
        "EntityTypeEnum",
        {name: name for name in entity_types},
        type=str,
    )


def _build_output_type(entity_types: tuple[str, ...]) -> type[BaseModel]:
    """Create the per-vocabulary structured-output model for the agent.

    When *entity_types* is empty the ``type`` field degrades to a free string
    so extraction still succeeds without an ontology; otherwise it is a dynamic
    enum constrained to the supplied vocabulary.
    """
    type_field: tuple[Any, Any]
    if entity_types:
        type_enum = _entity_type_enum(entity_types)
        type_field = (type_enum, ...)
    else:
        type_field = (str, ...)

    entity_model = _make_entity_model(type_field)
    # Build ``list[entity_model]`` at runtime; a direct subscript in a type
    # position would be rejected by the static type checker (dynamic class).
    entity_list = list.__class_getitem__(entity_model)
    relation_list = list.__class_getitem__(_RelationModel)

    namespace: dict[str, Any] = {
        "__annotations__": {
            "entities": entity_list,
            "relations": relation_list,
        },
        "entities": Field(default_factory=list),
        "relations": Field(default_factory=list),
        "__doc__": "Structured extraction output for one chunk.",
    }
    return type("ExtractionOutput", (BaseModel,), namespace)


def _make_entity_model(type_field: tuple[Any, Any]) -> type[BaseModel]:
    """Build the per-call entity model with the given ``type`` field spec."""
    annotation, default = type_field
    namespace: dict[str, Any] = {
        "__annotations__": {
            "name": str,
            "type": annotation,
            "description": str,
        },
        "name": Field(...),
        "type": Field(default) if default is ... else Field(default=default),
        "description": Field(default=""),
        "__doc__": "A single extracted entity (type constrained by ontology).",
    }
    return type("ExtractionEntity", (BaseModel,), namespace)


@lru_cache(maxsize=64)
def _cached_output_type(entity_types: tuple[str, ...]) -> type[BaseModel]:
    """Memoised :func:`_build_output_type` keyed by the type vocabulary."""
    return _build_output_type(entity_types)


def _coerce_type(raw: Any) -> str:
    """Normalise an entity ``type`` (enum member or string) to its string."""
    if isinstance(raw, enum.Enum):
        return str(raw.value)
    return str(raw)


class PydanticAIExtractor:
    """Extractor backed by a pydantic-ai agent with hybrid type constraints.

    Parameters
    ----------
    settings:
        Runtime configuration; ``llm.model``/provider drive the agent and
        ``gleaning_passes`` controls extra recall-boosting rounds.
    agent:
        Optional pre-built agent (constructor injection for tests). When
        omitted, one is built lazily via :func:`._llm.build_agent`.
    """

    def __init__(
        self,
        settings: RagSettings,
        *,
        agent: Agent[None, Any] | None = None,
    ) -> None:
        self._settings = settings
        self._agent = agent
        self.readings = 1 + max(0, settings.extractor.gleaning_passes or 0)
        # Part of the cache key, so another model never gets an old answer.
        self.fingerprint = "|".join(
            [
                settings.llm.provider,
                settings.llm.model,
                str(self.readings - 1),
                _SYSTEM_PROMPT,
                _GLEAN_PROMPT,
                ENDS_PROMPT,
            ]
        )

    @property
    def agent(self) -> Agent[None, Any]:
        """Return the underlying agent, building it on first access."""
        if self._agent is None:
            from runic.rag.core.llm import build_agent

            self._agent = build_agent(
                self._settings,
                output_type=str,
                system_prompt=_SYSTEM_PROMPT,
            )
        return self._agent

    def extract(self, chunk: Chunk, *, entity_types: list[str]) -> Extraction:
        """Extract entities and relations from *chunk* (ports.Extractor).

        Entity types are constrained to *entity_types*; ``rel_type`` stays free.
        Honours ``settings.extractor.gleaning_passes`` by merging extra extraction rounds.
        """
        vocab = tuple(dict.fromkeys(entity_types))  # dedupe, keep order
        output_type = _cached_output_type(vocab)

        reader = ChunkReader(
            agent=self.agent,
            settings=self._settings,
            output_type=output_type,
            convert=_to_extraction,
            ask_again=lambda _: _GLEAN_PROMPT,
            readings=self.readings,
        )
        found = reader.read(chunk)
        # A further reading and the other half of a chunk can repeat an answer.
        entities = {(e.name, e.type): e for e in reversed(found.entities)}
        relations = {
            (r.source, r.target, r.rel_type): r for r in reversed(found.relations)
        }
        return found.model_copy(
            update={
                "entities": list(entities.values())[::-1],
                "relations": list(relations.values())[::-1],
            }
        )


def _to_extraction(output: Any) -> Extraction:
    """Turn the answer of the model into the domain objects.

    Robust to model omissions: ``entities``/``relations`` default to empty and
    per-item attribute access tolerates absent optional fields.
    """
    entities: list[ExtractedEntity] = []
    for raw in getattr(output, "entities", None) or []:
        name = str(getattr(raw, "name", "")).strip()
        if name:
            entities.append(
                ExtractedEntity(
                    name=name,
                    type=_coerce_type(getattr(raw, "type", "")),
                    description=str(getattr(raw, "description", "") or ""),
                )
            )
    relations: list[ExtractedRelation] = []
    for raw in getattr(output, "relations", None) or []:
        source = str(getattr(raw, "source", "")).strip()
        target = str(getattr(raw, "target", "")).strip()
        if source and target:
            relations.append(
                ExtractedRelation(
                    source=source,
                    target=target,
                    rel_type=str(getattr(raw, "rel_type", "") or _DEFAULT_REL_TYPE),
                    description=str(getattr(raw, "description", "") or ""),
                    confidence=float(getattr(raw, "confidence", 1.0) or 1.0),
                )
            )
    return Extraction(entities=entities, relations=relations)
