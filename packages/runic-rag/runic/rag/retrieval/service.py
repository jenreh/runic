"""Query-side orchestration for runic.rag (CQRS-light read model).

:class:`RetrievalService` answers a natural-language query end to end:

1. pick a *retrieval mode* (``local``, ``hybrid``, ``chunks`` or ``auto``),
2. run the retriever(s) that mode selects,
3. fuse / rerank their contexts into a single
   :class:`~runic.rag.core.domain.RetrievalContext`,
4. search the chunks, and add what the graph knows about the best ones: their
   neighbours and the relations of the things in them, and
5. hand that context to the :class:`~runic.rag.retrieval.ports.Synthesizer` for a cited
   :class:`~runic.rag.core.domain.Answer`.

Step 4 runs in every mode when a :class:`~runic.rag.retrieval.ports.ChunkSearch` is
wired.  It alone decides about the text of the context then, and the entity
retrievers of step 2 only add entities and relations.  An entity search finds no
text from which nothing was extracted, so it would push better chunks out.

With an ontology file, the mode ``auto`` first asks a small model for a *plan*.  The
plan names the relations that fit the question, and the graph is only followed along
them, from the things that the question names.  If the question asks for a complete
list or a count, :class:`~runic.rag.retrieval.lists.ListService` answers it, because a
search only returns the best hits.  The mode ``list`` always does this.

Each question has a :class:`~runic.rag.versions.scope.Scope`, which leaves out the
documents that are not valid.  All steps use the same one.

Mode selection is **dict dispatch** (``_MODES``) rather than an ``if/elif``
ladder, so new modes are added open/closed (ADR-017) by registering a planner
function — no edits to :meth:`RetrievalService.query`.

Every collaborator is a port injected via the constructor (DIP); the service
itself never touches a backend or the network, which makes it trivially
unit-testable with the fakes in ``tests/runic/rag/fakes.py``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from itertools import chain, zip_longest
from typing import TYPE_CHECKING, Any

from runic.rag.core.domain import QuestionPlan, RetrievalContext
from runic.rag.core.exceptions import ConfigError
from runic.rag.core.model_check import StoredModelCheck
from runic.rag.retrieval.ports import ChunkStore
from runic.rag.retrieval.widening import checked_step, with_context
from runic.rag.versions.ports import DocumentStore
from runic.rag.versions.scope import Scope, as_day

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping
    from datetime import date

    from runic.rag.core.config import RagSettings
    from runic.rag.core.domain import Answer, RelationHit, Widen
    from runic.rag.core.ports import Embedder, GraphStore
    from runic.rag.retrieval.lists import ListService
    from runic.rag.retrieval.ports import ChunkSearch, Reranker, Retriever, Synthesizer

log = logging.getLogger(__name__)

__all__ = [
    "RetrievalService",
]

# Canonical retriever names this service knows how to plan around. Adapters are
# registered under these keys; a missing key simply drops that strategy.
_LOCAL = "local"
_VECTOR = "vector"
_FULLTEXT = "fulltext"
_HIGHLEVEL = "highlevel"

# The modes in which a model plans the question, if an ontology file is used.
_AUTO = "auto"
_LIST = "list"
# Searches the summaries of communities in place of the chunks.
_GLOBAL = "global"

# Hybrid breadth: every strategy whose context feeds the RRF fusion step.
_HYBRID_RETRIEVERS: tuple[str, ...] = (_VECTOR, _FULLTEXT, _HIGHLEVEL)

# A planner maps the service + query to the ordered retriever names to run.
_Planner = Callable[["RetrievalService", str], list[str]]


class RetrievalService:
    """Compose retrievers, a reranker, and a synthesizer into a query pipeline.

    Args:
        store: The graph store port (held for future direct lookups / parity
            with the ingestion service; the injected retrievers own all reads).
        retrievers: A mapping of retriever name → :class:`Retriever`. Expected
            keys are ``"local"``, ``"vector"``, ``"fulltext"``, ``"highlevel"``;
            absent keys are skipped, so a partial wiring still works.
        reranker: Fuses multiple contexts into one (RRF by default).
        synthesizer: Turns the fused context into a cited :class:`Answer`.
        embedder: The embedder port (held for parity / future query embedding;
            the retrievers embed internally).
        settings: Runtime configuration (``top_k`` drives retrieval breadth).
        chunk_search: Searches the chunks directly, in every mode. Without it only
            the chunks of the found entities are used.
        lists: Plans questions and answers those for a complete list or a count.
            It needs an ontology file.
        communities: Searches the summaries of communities for the mode ``global``.
            Without it this mode raises a :class:`ConfigError`.
    """

    def __init__(
        self,
        *,
        store: GraphStore,
        retrievers: Mapping[str, Retriever],
        reranker: Reranker,
        synthesizer: Synthesizer,
        embedder: Embedder,
        settings: RagSettings,
        chunk_search: ChunkSearch | None = None,
        lists: ListService | None = None,
        communities: Callable[[str, Scope], RetrievalContext] | None = None,
    ) -> None:
        self._store = store
        self._lists = lists
        self._communities = communities
        self._chunk_search = chunk_search
        self._retrievers = dict(retrievers)
        self._reranker = reranker
        self._synthesizer = synthesizer
        self._embedder = embedder
        self._settings = settings
        self._model_check = StoredModelCheck(store, settings.embedding.model)

    def query(
        self,
        q: str,
        *,
        mode: str = "auto",
        only: Mapping[str, Any] | None = None,
        as_of: date | str | None = None,
        include_outdated: bool = False,
        include_related: bool | Collection[str] = False,
        widen: Widen | None = None,
    ) -> Answer:
        """Answer *q*, selecting the retriever set by *mode* (dict dispatch).

        See :meth:`retrieve` for the arguments.
        """
        step = self._step(widen)
        _check_global(mode, only, as_of, include_outdated, include_related)
        scope = self._scope(only, as_of, include_outdated, include_related)
        plan = self._plan(q, mode, scope)
        if self._lists is not None and plan is not None and plan.kind != "fact":
            answer = self._lists.answer(q, plan, scope)
            if answer is not None:
                return scope.labelled(answer)
        context = self._retrieve(q, mode, scope, plan, step)
        return scope.labelled(self._synthesizer.synthesize(q, context))

    def retrieve(
        self,
        q: str,
        *,
        mode: str = "auto",
        only: Mapping[str, Any] | None = None,
        as_of: date | str | None = None,
        include_outdated: bool = False,
        include_related: bool | Collection[str] = False,
        widen: Widen | None = None,
    ) -> RetrievalContext:
        """Return the context for *q* without asking the model for an answer.

        ``mode`` must be one of :data:`_MODES`. The chosen planner returns the
        ordered retriever names to run; their contexts are reranked and fused.

        *only* keeps chunks whose fields have these exact values, e.g.
        ``{"source": "manual.pdf"}``. An entity can belong to several documents,
        so the entity retrievers do not run then, and every relation comes from
        one of the chunks.

        Documents that are not valid on the day *as_of*, today by default, are left
        out, except the one that *only* names by its source.  *include_outdated* keeps
        them all.

        *include_related* also covers the documents that belong to the one that *only*
        names by its source, see :meth:`~runic.rag.facade.GraphRAG.query`.

        *widen* takes the place of the setting with this name.
        """
        step = self._step(widen)
        _check_global(mode, only, as_of, include_outdated, include_related)
        scope = self._scope(only, as_of, include_outdated, include_related)
        return self._retrieve(q, mode, scope, self._plan(q, mode, scope), step)

    def _step(self, widen: str | None) -> Widen:
        return checked_step(widen or self._settings.retrieval.widen)

    def _scope(
        self,
        only: Mapping[str, Any] | None,
        as_of: date | str | None,
        include_outdated: bool,
        include_related: bool | Collection[str],
    ) -> Scope:
        """Return what the question may use."""
        if isinstance(self._store, DocumentStore):
            return Scope.on(
                as_day(as_of),
                self._store.documents(),
                only=only,
                include_outdated=include_outdated,
                include_related=include_related,
            )
        if as_of is not None or include_outdated or include_related:
            raise ConfigError("This store does not know which documents are valid.")
        return Scope(only=only, is_filtered=bool(only))

    def _plan(self, q: str, mode: str, scope: Scope) -> QuestionPlan | None:
        """Let a model plan *q* in the modes that need it."""
        if self._lists is None or (
            mode == _AUTO and not self._settings.extractor.enabled
        ):
            if mode == _LIST:
                raise ConfigError("The mode 'list' needs an ontology file.")
            return None
        if mode == _LIST:
            plan = self._lists.plan(q, scope)
            return plan.model_copy(update={"kind": "list"})
        if mode == _AUTO and self._settings.retrieval.plan_questions:
            return self._lists.plan(q, scope)
        return None

    def _retrieve(
        self,
        q: str,
        mode: str,
        scope: Scope,
        plan: QuestionPlan | None,
        widen: Widen,
    ) -> RetrievalContext:
        planner = self._MODES.get(mode)
        if planner is None:
            valid = ", ".join(sorted(self._MODES))
            raise ValueError(
                f"Unknown retrieval mode {mode!r}; expected one of {valid}"
            )
        if scope.is_filtered and self._chunk_search is None:
            raise ValueError("A filter needs the chunk search, which is not wired")

        self._model_check.run()
        if mode == _GLOBAL:
            return self._global(q, scope)
        if scope.is_filtered:
            contexts = []
        elif self._lists is not None and plan is not None:
            contexts = [self._lists.facts_around(q, plan, scope)]
        else:
            contexts = self._run_retrievers(q, planner(self, q), scope)
        if self._chunk_search is not None:
            contexts = [c.model_copy(update={"chunks": []}) for c in contexts]
        fused = self._fuse(q, contexts, top_k=self._settings.retrieval.top_k)
        if self._chunk_search is not None:
            fused = self._add_chunks(
                self._chunk_search, fused, scope, plan or QuestionPlan(), widen
            )
        log.debug(
            "query mode=%s ran %d retriever(s) -> %d entities, %d chunks, %d relations",
            mode,
            len(contexts),
            len(fused.entities),
            len(fused.chunks),
            len(fused.relations),
        )
        return scope.with_documents(fused)

    def _global(self, q: str, scope: Scope) -> RetrievalContext:
        if self._communities is None:
            raise ConfigError(
                "The mode 'global' needs communities. Set "
                "RUNIC_RAG_COMMUNITIES__ENABLED=true and build them."
            )
        return scope.with_documents(self._communities(q, scope))

    # ── Chunks and what the graph knows about them ───────────────────────────

    def _add_chunks(
        self,
        search: ChunkSearch,
        found: RetrievalContext,
        scope: Scope,
        plan: QuestionPlan,
        widen: Widen,
    ) -> RetrievalContext:
        """Return *found* with the chunks for its question and their context.

        The words of *plan* are searched too, because the documents can use other
        words than the question, or another language.
        """
        q = found.query
        limit = self._settings.retrieval.top_chunks
        searches = [q, " ".join(plan.words)] if plan.words else [q]
        results = [
            search.retrieve(text, top_k=limit, only=scope.only, without=scope.without)
            for text in searches
        ]
        hits = self._fuse(q, results, top_k=limit).chunks
        if not isinstance(self._store, ChunkStore):
            return found.model_copy(update={"chunks": hits})
        if scope.is_filtered:
            # Another document can state another value of the same thing.
            scope = scope.limited_to({hit.source for hit in hits})
        facts = self._store.facts_of_chunks(
            [hit.id for hit in hits],
            limit=self._settings.retrieval.max_facts,
            only_here=scope.is_filtered,
            relations=plan.relations,
            without=scope.without,
        )
        return found.model_copy(
            update={
                "chunks": with_context(
                    self._store, hits, self._settings.retrieval, widen, scope.without
                ),
                "relations": self._limited(_alternate(facts, found.relations)),
            }
        )

    def _limited(self, relations: Iterable[RelationHit]) -> list[RelationHit]:
        """Return each relation once, and at most ``max_facts`` of them."""
        unique: dict[tuple[str, str, str], RelationHit] = {}
        for hit in relations:
            unique.setdefault((hit.source_key, hit.rel_type, hit.target_key), hit)
        return list(unique.values())[: self._settings.retrieval.max_facts]

    # ── Planners (registered in _MODES) ──────────────────────────────────────

    def _plan_local(self, q: str) -> list[str]:  # noqa: ARG002 - signature parity
        """Local mode: the neighbourhood-expanding retriever only."""
        return [_LOCAL]

    def _plan_hybrid(self, q: str) -> list[str]:  # noqa: ARG002 - signature parity
        """Hybrid mode: every available breadth strategy, fused by the reranker."""
        return list(_HYBRID_RETRIEVERS)

    def _plan_chunks(self, q: str) -> list[str]:  # noqa: ARG002 - signature parity
        """Chunks mode: the chunk search only, without any entity search."""
        return []

    def _plan_auto(self, q: str) -> list[str]:
        """Auto mode: a light classifier picks local vs hybrid for *q*.

        Short, entity-pointed questions favour the cheaper local neighbourhood
        walk; broader/thematic questions fan out across the hybrid strategies.
        Without the extraction there are no entities, so only the chunks are searched.
        """
        if not self._settings.extractor.enabled:
            return self._plan_chunks(q)
        if self._is_local_query(q):
            return self._plan_local(q)
        return self._plan_hybrid(q)

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _is_local_query(q: str) -> bool:
        """Heuristic query classifier: True ⇒ a focused, local-style question.

        Cheap and dependency-free: a question is "local" when it is short
        (few tokens) and lacks the broad/thematic cue words that signal a
        cross-cutting query better served by the hybrid fan-out.
        """
        tokens = q.split()
        broad_cues = {
            "all",
            "across",
            "compare",
            "overall",
            "themes",
            "trends",
            "summarize",
            "summary",
            "relationship",
            "relationships",
            "everything",
        }
        lowered = {token.strip("?.,").lower() for token in tokens}
        if lowered & broad_cues:
            return False
        return len(tokens) <= 8

    def _run_retrievers(
        self, q: str, names: list[str], scope: Scope
    ) -> list[RetrievalContext]:
        """Run each named retriever that is wired, preserving order.

        A retriever does not know which documents are valid.  So it returns more hits
        than needed, and the store takes the ones of the other documents out.
        """
        top_k = self._settings.retrieval.top_k * (2 if scope.without else 1)
        contexts: list[RetrievalContext] = []
        for name in names:
            retriever = self._retrievers.get(name)
            if retriever is None:
                log.debug("retriever %r not wired; skipping", name)
                continue
            found = retriever.retrieve(q, top_k=top_k)
            if scope.without and isinstance(self._store, DocumentStore):
                found = self._store.leave_out(found, scope.without)
            contexts.append(found)
        return contexts

    def _fuse(
        self, q: str, contexts: list[RetrievalContext], *, top_k: int
    ) -> RetrievalContext:
        """Collapse *contexts* into one reranked context for synthesis."""
        if not contexts:
            return RetrievalContext(query=q)
        return self._reranker.rerank(q, contexts, top_k=top_k)

    # Dict dispatch table (ADR-017 / OCP): mode name → planner. Registering a
    # new mode here is the only change needed to support it; `query` stays
    # closed against modification.
    _MODES: dict[str, _Planner] = {
        _LOCAL: _plan_local,
        "hybrid": _plan_hybrid,
        "chunks": _plan_chunks,
        _AUTO: _plan_auto,
        _GLOBAL: _plan_chunks,
        # Without a list in the graph the chunks answer the question.
        _LIST: _plan_chunks,
    }


def _check_global(
    mode: str,
    only: Mapping[str, Any] | None,
    as_of: date | str | None,
    include_outdated: bool,
    include_related: bool | Collection[str],
) -> None:
    """A summary can mix documents, so the mode ``global`` cannot choose some."""
    chooses = only is not None or as_of is not None
    if mode == _GLOBAL and (chooses or include_outdated or include_related):
        raise ValueError(
            "The mode 'global' cannot be used with only=, as_of=, include_outdated "
            "or include_related, because a summary can mix documents."
        )


def _alternate[T](one: Iterable[T], other: Iterable[T]) -> list[T]:
    """Take from both in turn, so a limit does not cut off all of one of them."""
    pairs = chain.from_iterable(zip_longest(one, other))
    return [item for item in pairs if item is not None]
