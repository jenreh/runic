"""The two graphs behind an answer, for a page that shows them."""

from __future__ import annotations

from typing import TYPE_CHECKING

from runic.rag.core.domain import PromptGraphs

if TYPE_CHECKING:
    from runic.rag.core.domain import RetrievalContext
    from runic.rag.ontology.file import OntologyFile
    from runic.rag.retrieval.ports import PromptStore

__all__ = ["prompt_graphs"]


def prompt_graphs(
    store: PromptStore, context: RetrievalContext, spec: OntologyFile | None
) -> PromptGraphs:
    """Return the graphs of *context* as the graph holds them now."""
    ids = [chunk.id for chunk in context.chunks]
    structure = store.structure_graph(ids)
    there = {node.id for node in structure.nodes}
    known = {t.name for t in spec.types} if spec else set()

    def parents(type_name: str) -> list[str]:
        if spec is None or type_name not in known:
            return [type_name]
        return spec.labels_of(type_name)[:0:-1]

    sources = {chunk.source for chunk in context.chunks}
    sources |= {source for hit in context.relations for source in hit.documents}
    things = store.thing_graph(
        [hit.canonical_key for hit in context.entities],
        context.relations,
        context.communities,
        chunks=ids,
        sources=sources,
        parents=parents,
    )
    return PromptGraphs(
        structure=structure,
        ontology=things,
        missing=[key for key in ids if key not in there],
    )
