"""Writes what was found in the chunks, with and without an ontology file.

Both classes do all requests to a model when they are created and before a unit of
work begins, so a failed request leaves the graph as it was.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from runic.rag.core.domain import (
    ITEM_LENGTH,
    Chunk,
    ExtractedEntity,
    Extraction,
    LeftOut,
)
from runic.rag.core.exceptions import ConfigError
from runic.rag.core.text import plain_name
from runic.rag.extraction.facts import UNKNOWN_END
from runic.rag.ingestion.ports import ContentWriter
from runic.rag.ingestion.report import IngestionReport

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from runic.rag.core.ports import GraphStore, Writer
    from runic.rag.extraction.facts import GraphFacts
    from runic.rag.extraction.ports import EntityResolver

__all__ = ["EntityFacts", "FoundFacts", "TypedFacts"]

type Embed = Callable[[list[str]], dict[str, list[float]]]
type Found = Sequence[tuple[Chunk, Extraction]]


class FoundFacts(Protocol):
    """Facts that are ready to be written."""

    def write(self, writer: Writer, *, replaced: bool = False) -> IngestionReport:
        """Write them and return the counts.

        With *replaced* the unit of work has removed an old version of the document.
        """
        ...


class EntityFacts:
    """Entities with a free relation between them, for a graph without a file.

    A name is resolved to one key, so its spellings meet in one entity.
    """

    def __init__(
        self, found: Found, *, embed: Embed, resolver: EntityResolver, store: GraphStore
    ) -> None:
        self._found = found
        self._resolver = resolver
        self._store = store
        self._entities: dict[str, ExtractedEntity] = {}
        for _, extraction in found:
            for entity in extraction.entities:
                self._entities.setdefault(entity.name, entity)
        texts = {
            name: _thing_text(name, entity.description)
            for name, entity in self._entities.items()
        }
        by_text = embed(list(texts.values()))
        self._vectors = {name: by_text[text] for name, text in texts.items()}
        self._keys = {
            name: resolver.find_duplicate(entity, self._vectors[name], store)
            or resolver.canonical_key(entity)
            for name, entity in self._entities.items()
        }

    def write(self, writer: Writer, *, replaced: bool = False) -> IngestionReport:
        """Write the entities, their mentions and their relations."""
        keys = self._keys_still_known() if replaced else self._keys
        # DISTINCT elements, so the report matches what the MERGEs create.
        written: set[str] = set()
        mentions: set[tuple[str, str]] = set()
        for chunk, extraction in self._found:
            for entity in extraction.entities:
                key = keys[entity.name]
                writer.upsert_entity(
                    key,
                    entity.name,
                    entity.type,
                    entity.description,
                    self._vectors[entity.name],
                    source=chunk.source,
                )
                written.add(key)
                if (chunk.id, key) not in mentions:
                    writer.mention(chunk.id, key)
                    mentions.add((chunk.id, key))
        relations, left_out = self._write_relations(writer, keys)
        return IngestionReport(
            entities=len(written),
            relations=relations,
            mentions=len(mentions),
            left_out=left_out,
        )

    def _keys_still_known(self) -> dict[str, str]:
        """Replace the key of a duplicate that went with the old version."""
        hits = self._store.get_entities(list(set(self._keys.values())))
        known = {hit.canonical_key for hit in hits}
        return {
            name: key
            if key in known
            else self._resolver.canonical_key(self._entities[name])
            for name, key in self._keys.items()
        }

    def _write_relations(
        self, writer: Writer, keys: dict[str, str]
    ) -> tuple[int, list[LeftOut]]:
        """Write the relations between known entities, and report the others."""
        by_spelling = {plain_name(name): key for name, key in keys.items()}
        written: set[tuple[str, str, str]] = set()
        left_out: list[LeftOut] = []
        for chunk, extraction in self._found:
            for relation in extraction.relations:
                source, target = (
                    keys.get(end) or by_spelling.get(plain_name(end))
                    for end in (relation.source, relation.target)
                )
                if source is None or target is None:
                    item = f"{relation.source} {relation.rel_type} {relation.target}"
                    left_out.append(
                        LeftOut(
                            reason=UNKNOWN_END,
                            item=item[:ITEM_LENGTH],
                            chunk_id=chunk.id,
                        )
                    )
                    continue
                edge = (source, relation.rel_type, target)
                if edge in written:
                    continue
                writer.relate(
                    *edge,
                    relation.description,
                    relation.confidence,
                    source_chunk=chunk.id,
                    source=chunk.source,
                )
                written.add(edge)
        return len(written), left_out


class TypedFacts:
    """Checked things and relations of an ontology file, each with its own type."""

    def __init__(
        self,
        facts: GraphFacts,
        chunks: Sequence[Chunk],
        *,
        embed: Embed,
        source: str,
        version: str,
        model: str,
    ) -> None:
        self._facts = facts
        self._chunks = chunks
        self._stamp = {"source": source, "version": version, "model": model}
        texts = {t.key: _thing_text(t.name, t.description) for t in facts.things}
        by_text = embed(list(texts.values()))
        self._vectors = {key: by_text[text] for key, text in texts.items()}

    def write(self, writer: Writer, *, replaced: bool = False) -> IngestionReport:  # noqa: ARG002 - a key only depends on the name and the type
        """Write the things, their mentions and their relations."""
        if not isinstance(writer, ContentWriter):
            raise ConfigError("This store cannot write typed facts.")
        facts = self._facts
        writer.write_facts(facts, self._vectors, **self._stamp)
        return IngestionReport(
            entities=len(facts.things),
            relations=len(facts.relations),
            mentions=len(facts.mentions),
            left_out=facts.left_out,
            facts=facts.statements(self._chunks),
        )


def _thing_text(name: str, description: str) -> str:
    """Return the text whose embedding stands for a thing."""
    return f"{name}: {description}" if description else name
