"""GraphStore — the single place backend Cypher dialect lives (concept §9.1).

This module wraps a :class:`runic.ogm.Session` (built from a driver) and isolates
every backend-specific detail: vector/fulltext procedure strings, the vector
write literal (``vecf32`` on FalkorDB, raw list elsewhere), vector-index
dimension handling, and cosine score normalisation.

It supports every runic backend. FalkorDB and Neo4j use native vector +
fulltext procedures and RelateDB its ``SEARCH`` clause; Memgraph, ArcadeDB and
Apache AGE use a portable pure-Python brute-force path (standard-Cypher MATCH + cosine/token scoring) that
works everywhere. Backend selection is table-driven (a small dialect map) rather
than ``if/elif`` sprawl, and bootstrap tolerates backends whose engines reject or
do not support index DDL (the brute-force read paths cover them).

The public surface conforms exactly to the :class:`runic.rag.core.ports.GraphStore`
and :class:`runic.rag.core.ports.Writer` protocols.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from runic.cypher import escape_identifier, property_ref
from runic.ogm import Session
from runic.ogm.schema import extract_declared_specs
from runic.rag.core.domain import ChunkHit, EntityHit, RelationHit, ScoredKey
from runic.rag.core.text import content_words
from runic.rag.core.values import entry_start, value_sources
from runic.rag.core.vectors import cosine_score
from runic.rag.graph.chunks import (
    RELATION_COLUMNS,
    STILL_READ,
    ChunkReads,
    relation_hit,
)
from runic.rag.graph.communities import CommunityReads
from runic.rag.graph.content import ContentWrites
from runic.rag.graph.corrections import CorrectionWrites
from runic.rag.graph.dialects import _DIALECTS, _Dialect, _is_index_missing
from runic.rag.graph.documents import DocumentReads, DocumentWrites
from runic.rag.graph.extraction import ExtractionReads
from runic.rag.graph.gaps import find_gaps
from runic.rag.graph.lists import ListReads
from runic.rag.graph.prompt import PromptReads
from runic.rag.ontology.models import EntityCommunity
from runic.rag.ontology.ontology import Ontology

if TYPE_CHECKING:
    from collections.abc import Collection, Generator, Sequence

    from runic.rag.core.config import RagSettings

log = logging.getLogger(__name__)

__all__ = ["GraphStore"]


# The most relations that are read in one step from the things of a question.
_MAX_FOLLOWED = 2000

# Every stored field of a chunk except its key and its embedding.
_CHUNK_FIELDS = (
    "text",
    "source",
    "seq",
    "title",
    "section_path",
    "page",
    "kind",
    "language",
    "embedding_model",
    "own_text",
)


# ── Writer (unit of work) ─────────────────────────────────────────────────────


# Each document states one description, so its new one takes the place of the old one.
_STATED = (
    "{0}.value_sources = [v IN coalesce({0}.value_sources, []) "
    "WHERE NOT v STARTS WITH $own] + $stated"
)


def _stated(source: str, description: str) -> dict[str, Any]:
    """Return the parameters of :data:`_STATED`."""
    known = source and description
    return {
        "own": entry_start(source, "description"),
        "stated": value_sources(source, {"description": description}) if known else [],
    }


class _Writer(ContentWrites, CorrectionWrites, DocumentWrites):
    """One graph unit-of-work backed by a single OGM session (ADR-005).

    ``vector_expr`` is the backend-specific Cypher for storing a ``$vec``
    parameter — ``vecf32($vec)`` on FalkorDB, plain ``$vec`` everywhere else.
    """

    def __init__(
        self, session: Session, vector_expr: str, *, multi_label: bool = True
    ) -> None:
        self._session = session
        self._vector_expr = vector_expr
        self._multi_label = multi_label

    def add_chunk(self, chunk_node: Any) -> None:
        """MERGE a Chunk node by its id, updating mutable properties.

        A chunk whose entities are in the graph stays ``done``, because a later
        failure does not remove them.
        """
        embedding = chunk_node.embedding
        fields = {name: getattr(chunk_node, name, None) for name in _CHUNK_FIELDS}
        assignments = ", ".join(f"c.{name} = ${name}" for name in _CHUNK_FIELDS)
        self._session.execute(
            f"MERGE (c:Chunk {{id: $id}}) SET {assignments}, "
            "c.extraction_status = CASE WHEN c.extraction_status = 'done' "
            "THEN 'done' ELSE $extraction_status END, "
            f"c.embedding = CASE WHEN $vec IS NULL THEN c.embedding "
            f"ELSE {self._vector_expr} END",
            {
                "id": chunk_node.id,
                "extraction_status": getattr(chunk_node, "extraction_status", None),
                "vec": list(embedding) if embedding is not None else None,
                **fields,
            },
        )

    def upsert_entity(
        self,
        key: str,
        name: str,
        type: str,  # noqa: A002 - mirrors domain vocabulary
        description: str,
        embedding: list[float] | None,
        *,
        source: str = "",
    ) -> None:
        """MERGE an entity by canonical_key (get-or-create + field update)."""
        self._session.execute(
            "MERGE (e:Entity {canonical_key: $key}) "
            "SET e.name = $name, e.type = $type, e.description = $description, "
            f"{_STATED.format('e')}, "
            f"e.embedding = CASE WHEN $vec IS NULL THEN e.embedding "
            f"ELSE {self._vector_expr} END",
            {
                "key": key,
                "name": name,
                "type": type,
                "description": description,
                "vec": list(embedding) if embedding is not None else None,
                **_stated(source, description),
            },
        )

    def relate(
        self,
        src_key: str,
        rel_type: str,
        dst_key: str,
        description: str,
        confidence: float,
        *,
        source_chunk: str,
        source: str = "",
    ) -> None:
        """MERGE an idempotent RELATES_TO edge carrying relation metadata."""
        self._session.execute(
            "MATCH (s:Entity {canonical_key: $src}), (d:Entity {canonical_key: $dst}) "
            "MERGE (s)-[r:RELATES_TO {rel_type: $rel_type}]->(d) "
            "SET r.description = $description, r.confidence = $confidence, "
            "r.source_chunk = $source_chunk, "
            "r.sources = CASE WHEN $source_chunk IN coalesce(r.sources, []) "
            "THEN r.sources ELSE coalesce(r.sources, []) + [$source_chunk] END, "
            "r.documents = [d IN coalesce(r.documents, []) WHERE d <> $source] "
            f"+ $documents, {_STATED.format('r')}",
            {
                "src": src_key,
                "dst": dst_key,
                "rel_type": rel_type,
                "description": description,
                "confidence": confidence,
                "source_chunk": source_chunk,
                "source": source,
                "documents": [source] if source else [],
                **_stated(source, description),
            },
        )

    def mention(self, chunk_id: str, entity_key: str) -> None:
        """MERGE an idempotent Chunk-[:MENTIONS]->Entity edge."""
        self._session.execute(
            "MATCH (c:Chunk {id: $cid}), (e:Entity {canonical_key: $ekey}) "
            "MERGE (c)-[:MENTIONS]->(e)",
            {"cid": chunk_id, "ekey": entity_key},
        )


# ── GraphStore ─────────────────────────────────────────────────────────────────


class GraphStore(
    ChunkReads,
    CommunityReads,
    DocumentReads,
    ExtractionReads,
    ListReads,
    PromptReads,
):
    """Backend-isolating graph adapter wrapping a :class:`runic.ogm.Session`.

    Parameters
    ----------
    driver:
        An OGM driver (e.g. from :func:`runic.ogm.driver.factory.create_driver`).
    settings:
        Runtime configuration; ``backend`` selects the dialect and
        ``embedding.dim`` is the REAL vector-index dimension (never 0).
    schema_models:
        OGM model classes to bootstrap. Defaults to the generic ontology models.
    typed_relations:
        True for an ontology file, where each relation has its own edge type.
        :meth:`expand` then follows every relation, in both directions.
    word_language:
        Language of the word index over chunks, e.g. ``german``.
    """

    def __init__(
        self,
        driver: Any,
        settings: RagSettings,
        schema_models: list[type] | None = None,
        *,
        adapter: Any = None,
        typed_relations: bool = False,
        word_language: str | None = None,
    ) -> None:
        self._driver = driver
        self._settings = settings
        self._typed_relations = typed_relations
        self._word_language = word_language
        self._models: list[type] = schema_models or Ontology.default().schema_models()
        self._dialect: _Dialect | None = _DIALECTS.get(settings.database.backend)
        # An optional pre-built migrate adapter (constructor injection / DIP).
        # When omitted, one is derived from the driver/settings per backend.
        self._adapter: Any = adapter

    # ── Schema bootstrap ──────────────────────────────────────────────────────

    def bootstrap_schema(self) -> None:
        """Ensure entity types, then create indexes idempotently (FACTS 2/5).

        VECTOR indexes are created with the REAL ``settings.embedding.dim`` (never
        the placeholder 0 that ``SchemaManager.sync_schema`` would use). Already
        existing indexes/constraints are tolerated.
        """
        models = list(self._models)
        if self._settings.communities.enabled:
            models.append(EntityCommunity)
        adapter = self._build_adapter()
        if adapter is None:
            # A silent no-op here would leave every vector/fulltext query to
            # degrade invisibly; fail loudly so the misconfiguration is seen.
            from runic.rag.core.exceptions import ConfigError

            msg = (
                f"Cannot bootstrap schema: no migrate adapter for backend "
                f"{self._settings.database.backend!r}. For FalkorDB the driver must expose "
                f"falkordb_connection(); for Neo4j/Memgraph/ArcadeDB/AGE the "
                f"connection settings must be configured (or pass adapter=)."
            )
            raise ConfigError(msg)

        from runic.migrate import SchemaManager

        # Vertex/edge types are created implicitly by the MERGE writes, so this
        # pre-creation is best-effort: some backends reject or don't support the
        # DDL via Bolt (ArcadeDB ``CREATE VERTEX TYPE``) or at all (AGE). Log and
        # continue — the writes still create the labels on demand.
        try:
            SchemaManager(adapter).ensure_entity_types(models)
        except Exception as exc:  # noqa: BLE001 - types created on write; non-fatal
            log.warning(
                "ensure_entity_types skipped for %s (types created on write): %s",
                self._settings.database.backend,
                exc,
            )

        dim = self._settings.embedding.dim
        if dim <= 0:
            msg = (
                "embedding.dim must be > 0 for vector indexes. Set "
                "RUNIC_RAG_EMBEDDING__DIM to the dimension of your embedder."
            )
            raise ValueError(msg)

        # Subtypes share the "Entity" label, so dedupe specs across all models
        # to avoid re-creating identical indexes (and duplicate fulltext props).
        all_specs = set()
        for model in models:
            all_specs |= extract_declared_specs(model)

        fulltext_by_label: dict[str, list[str]] = {}
        for spec in all_specs:
            self._apply_spec(adapter, spec, dim, fulltext_by_label)

        self._create_fulltext_indexes(adapter, fulltext_by_label)

    def _create_fulltext_indexes(
        self, adapter: Any, props_by_label: dict[str, list[str]]
    ) -> None:
        """Create each label's fulltext index, tolerating one that exists.

        An additive backend rejects the whole statement if any property in it is
        already indexed, which :meth:`_ignore_exists` would swallow, leaving the
        new properties out.  So the live indexes are read first for those.
        """
        from runic.migrate.schema import fulltext_targets

        additive = getattr(adapter, "fulltext_index_is_additive", False)
        existing = (
            adapter.get_existing_specs() if additive and props_by_label else set()
        )
        for label, props in props_by_label.items():
            targets = fulltext_targets(adapter, label, props, existing)
            if targets:
                language = self._word_language if label == "Chunk" else None
                options = {"language": language} if language else {}
                self._ignore_exists(
                    lambda lbl=label, p=targets, o=options: (
                        adapter.create_fulltext_index(lbl, *p, **o)
                    )
                )

    def _apply_spec(
        self,
        adapter: Any,
        spec: Any,
        dim: int,
        fulltext_by_label: dict[str, list[str]],
    ) -> None:
        """Route one IndexSpec to the matching adapter DDL call (idempotent).

        VECTOR/FULLTEXT indexes are created only for backends whose dialect uses
        the native proc; brute-force backends need no such index.
        """
        native_vector = self._dialect is not None and self._dialect.native_vector
        native_fulltext = (
            self._dialect is not None and self._dialect.fulltext_proc is not None
        )
        if spec.index_type == "VECTOR":
            if native_vector:
                self._ignore_exists(
                    lambda: adapter.create_vector_index(
                        spec.label, spec.property, dim, "cosine"
                    )
                )
        elif spec.index_type == "FULLTEXT":
            if native_fulltext:
                props = fulltext_by_label.setdefault(spec.label, [])
                if spec.property not in props:
                    props.append(spec.property)
        elif spec.index_type == "RANGE":
            self._best_effort(
                lambda: adapter.create_range_index(spec.label, spec.property),
                "range index",
            )
        elif spec.index_type == "UNIQUE":
            self._best_effort(
                lambda: adapter.create_constraint(
                    "UNIQUE", "NODE", spec.label, [spec.property]
                ),
                "unique constraint",
            )

    @staticmethod
    def _best_effort(action: Any, what: str) -> None:
        """Run an OPTIONAL schema action; log and continue on any failure.

        Range indexes and unique constraints are query-time optimisations (PK
        uniqueness is also enforced by the MERGE writes), so a backend that
        rejects or cannot express the DDL (ArcadeDB/AGE over Bolt) must not fail
        bootstrap — every read/write path works without them.
        """
        try:
            action()
        except Exception as exc:  # noqa: BLE001 - optional optimisation; non-fatal
            text = str(exc).lower()
            if "already" in text or "duplicate" in text or "equivalent" in text:
                log.debug("%s already present: %s", what, exc)
            else:
                log.warning("Skipped optional %s (backend rejected DDL): %s", what, exc)

    @staticmethod
    def _ignore_exists(action: Any) -> None:
        """Run *action*, tolerating idempotency and unsupported-DDL errors.

        Swallows 'already exists' style idempotency errors and
        ``NotImplementedError`` — a backend that lacks this Cypher-level DDL
        (e.g. AGE has no index/constraint DDL); the portable read paths cover it.
        """
        try:
            action()
        except NotImplementedError as exc:
            log.info(
                "Backend lacks this DDL; relying on the portable fallback: %s", exc
            )
        except Exception as exc:  # noqa: BLE001 - normalise idempotency
            text = str(exc).lower()
            # Match positive "already present" signals only — NOT a bare "exist",
            # which also appears in "does not exist" (a genuine failure).
            if "already" in text or "duplicate" in text or "equivalent" in text:
                log.debug("Index/constraint already present: %s", exc)
                return
            raise

    def _build_adapter(self) -> Any | None:
        """Build a migrate adapter for the configured backend."""
        if self._adapter is not None:
            return self._adapter

        from runic.migrate.adapters import create_adapter

        backend = self._settings.database.backend
        if backend == "falkordb":
            from runic.migrate.adapters.falkordb import FalkorDBAdapter

            conn = getattr(self._driver, "falkordb_connection", None)
            if callable(conn):
                db, graph = conn()
                return FalkorDBAdapter(db, graph)
            return None
        connection = self._settings.database.connection()
        if backend == "neo4j":
            connection["username"] = connection["username"] or "neo4j"
        if backend == "neptune":
            connection["graph_name"] = self._settings.database.value("graph")
        # Neptune has no default address: without one there is nothing to connect to.
        required = {"neptune": "endpoint", "neptune_analytics": "graph_id"}.get(backend)
        if required and not connection[required]:
            return None
        return create_adapter(backend, **connection)

    # ── Writer ────────────────────────────────────────────────────────────────

    @contextmanager
    def writer(self) -> Generator[_Writer]:
        """Open ONE session as a unit of work; commit on clean exit."""
        expr = (
            self._dialect.vector_write("$vec") if self._dialect is not None else "$vec"
        )
        with Session(self._driver) as session:
            yield _Writer(
                session,
                expr,
                multi_label=getattr(self._driver, "supports_multi_label", True),
            )
            session.commit()

    # ── Vector search ───────────────────────────────────────────────────────────

    def vector_search(
        self,
        *,
        label: str,
        prop: str,
        query_vec: list[float],
        k: int,
        type_filter: str | None = None,
    ) -> list[ScoredKey]:
        """KNN search returning canonical keys with normalized similarity [0, 1].

        Uses the raw backend proc (FACT 3); falls back to brute-force Python
        cosine (FACT 6) when the backend lacks a vector index or the proc errors.
        """
        if self._dialect is None or not self._dialect.native_vector:
            return self._brute_force(label, prop, query_vec, k, type_filter)
        try:
            return self._proc_vector_search(label, prop, query_vec, k, type_filter)
        except Exception as exc:  # noqa: BLE001 - classify before degrading
            if _is_index_missing(exc):
                log.warning(
                    "Vector index for %s.%s missing; brute-force fallback "
                    "(did you call bootstrap_schema?): %s",
                    label,
                    prop,
                    exc,
                )
                return self._brute_force(label, prop, query_vec, k, type_filter)
            log.exception(
                "Vector search failed for %s.%s (not a missing-index error)",
                label,
                prop,
            )
            raise

    def _proc_vector_search(
        self,
        label: str,
        prop: str,
        query_vec: list[float],
        k: int,
        type_filter: str | None,
    ) -> list[ScoredKey]:
        dialect = self._dialect
        assert dialect is not None  # narrowed by caller  # noqa: S101
        # Over-fetch so a type filter still yields k results after WHERE pruning.
        fetch_k = k * 4 if type_filter else k
        proc = dialect.vector_proc(label, prop, fetch_k)
        cypher = proc
        where = ""
        if type_filter:
            where = " WHERE node.type = $type_filter OR $type_filter IN labels(node)"
        cypher = (
            f"{proc}{where} "
            "RETURN node.canonical_key AS key, node.id AS cid, score AS score "
            f"LIMIT {fetch_k}"
        )
        params: dict[str, Any] = {"q": list(query_vec)}
        if "$k" in proc:
            params["k"] = fetch_k
        if type_filter:
            params["type_filter"] = type_filter

        result = self._driver.execute(cypher, params)
        scored: list[ScoredKey] = []
        for row in result.rows:
            key = row[0] if row[0] is not None else row[1]
            if key is None:
                continue
            scored.append(ScoredKey(key=str(key), score=dialect.normalize(row[2])))
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[:k]

    def _brute_force(
        self,
        label: str,
        prop: str,
        query_vec: list[float],
        k: int,
        type_filter: str | None,
    ) -> list[ScoredKey]:
        """Pure-Python cosine over all (key, embedding) rows for the label."""
        key_prop = "canonical_key" if label == "Entity" else "id"
        where = ""
        params: dict[str, Any] = {}
        if type_filter:
            where = "WHERE n.type = $type_filter OR $type_filter IN labels(n) "
            params["type_filter"] = type_filter
        cypher = (
            f"MATCH (n:{escape_identifier(label)}) {where}"
            f"RETURN {property_ref('n', key_prop)} AS key, "
            f"{property_ref('n', prop)} AS emb"
        )
        result = self._driver.execute(cypher, params)
        scored: list[ScoredKey] = []
        for row in result.rows:
            key, emb = row[0], row[1]
            if key is None or emb is None:
                continue
            scored.append(
                ScoredKey(key=str(key), score=cosine_score(query_vec, list(emb)))
            )
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[:k]

    # ── Fulltext search ──────────────────────────────────────────────────────────

    def fulltext_search(
        self,
        *,
        label: str,
        prop: str,
        query: str,
        k: int,
    ) -> list[ScoredKey]:
        """Fulltext search via the native proc (FACT 4), or a portable fallback.

        Backends without a native fulltext proc (Memgraph/ArcadeDB/AGE) fall back
        to a pure-Python token-overlap scan so retrieval still works everywhere.
        """
        if self._dialect is None or self._dialect.fulltext_proc is None:
            return self._brute_force_fulltext(label, prop, query, k)
        if self._dialect.fulltext_query is not None:
            query = self._dialect.fulltext_query(query)
            if not query:
                return []
        key_prop = "canonical_key" if label == "Entity" else "id"
        proc = self._dialect.fulltext_proc(label)
        cypher = (
            f"{proc} RETURN {property_ref('node', key_prop)} AS key, "
            f"score AS score LIMIT {int(k)}"
        )
        params: dict[str, Any] = {"q": query}
        if "$k" in proc:
            params["k"] = int(k)
        try:
            result = self._driver.execute(cypher, params)
        except Exception as exc:  # noqa: BLE001 - classify before returning empty
            if _is_index_missing(exc):
                log.warning(
                    "Fulltext index for %s missing; returning no hits "
                    "(did you call bootstrap_schema?): %s",
                    label,
                    exc,
                )
                return []
            log.exception(
                "Fulltext search failed for %s (not a missing-index error)",
                label,
            )
            raise
        hits: list[ScoredKey] = []
        for row in result.rows:
            if row[0] is None:
                continue
            hits.append(ScoredKey(key=str(row[0]), score=float(row[1])))
        return hits

    def _brute_force_fulltext(
        self, label: str, prop: str, query: str, k: int
    ) -> list[ScoredKey]:
        """Portable token-overlap fulltext: fetch candidates, score in Python.

        For ``Entity`` it matches the query terms against ``name`` + ``description``;
        for any other label it matches the single *prop* field. Used on backends
        with no native fulltext index (Memgraph/ArcadeDB/AGE).
        """
        terms = content_words(query)
        if not terms:
            return []
        key_prop = "canonical_key" if label == "Entity" else "id"
        if label == "Entity":
            cypher = (
                f"MATCH (n:{escape_identifier(label)}) "
                f"RETURN {property_ref('n', key_prop)} AS key, "
                "n.name AS a, n.description AS b"
            )
        else:
            cypher = (
                f"MATCH (n:{escape_identifier(label)}) "
                f"RETURN {property_ref('n', key_prop)} AS key, "
                f"{property_ref('n', prop)} AS a, '' AS b"
            )
        result = self._driver.execute(cypher, {})
        scored: list[ScoredKey] = []
        for row in result.rows:
            if row[0] is None:
                continue
            text = f"{row[1] or ''} {row[2] or ''}".lower()
            score = float(sum(text.count(term) for term in terms))
            if score > 0:
                scored.append(ScoredKey(key=str(row[0]), score=score))
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[:k]

    def embedding_models(self) -> list[str]:
        """Return the names of the models that embedded the stored chunks."""
        result = self._driver.execute(
            "MATCH (c:Chunk) WHERE c.embedding_model IS NOT NULL "
            "RETURN DISTINCT c.embedding_model AS model",
            {},
        )
        return [str(row[0]) for row in result.rows]

    # ── Hydration / traversal ─────────────────────────────────────────────────────

    def get_entities(self, keys: list[str]) -> list[EntityHit]:
        """Hydrate entities for the given canonical keys (score defaults to 1.0)."""
        if not keys:
            return []
        result = self._driver.execute(
            "MATCH (e:Entity) WHERE e.canonical_key IN $keys "
            "RETURN e.canonical_key, e.name, e.type, e.description",
            {"keys": keys},
        )
        return [
            EntityHit(
                canonical_key=str(row[0]),
                name=str(row[1] or ""),
                type=str(row[2] or ""),
                description=str(row[3] or ""),
                score=1.0,
            )
            for row in result.rows
            if row[0] is not None
        ]

    def expand(
        self, keys: list[str], *, max_hops: int
    ) -> tuple[list[EntityHit], list[RelationHit]]:
        """Bounded multi-hop traversal (ADR-018: one traversal query, no N+1).

        Typed relations are followed step by step in both directions, because a
        question can start at either end, e.g. "What stands in hall 7?".
        """
        if not keys or max_hops < 1:
            return self.get_entities(keys), []
        if self._typed_relations:
            return self._expand_typed(keys, max_hops)
        hops = max(1, int(max_hops))
        result = self._driver.execute(
            f"MATCH (s:Entity) WHERE s.canonical_key IN $keys "
            f"MATCH path = (s)-[:RELATES_TO*1..{hops}]->(t:Entity) "
            "WITH relationships(path) AS rels "
            "UNWIND rels AS r "
            "WITH DISTINCT startNode(r) AS a, endNode(r) AS b, r "
            f"RETURN {RELATION_COLUMNS}, a.description AS sd, b.description AS td",
            {"keys": keys},
        )
        entities: dict[str, EntityHit] = {}
        for hit in self.get_entities(keys):
            entities[hit.canonical_key] = hit
        relations: list[RelationHit] = []
        for row in result.rows:
            hit = relation_hit(row)
            source, target = row[-2:]
            self._collect_hit(
                entities, hit.source_key, hit.source_name, hit.source_type, source
            )
            self._collect_hit(
                entities, hit.target_key, hit.target_name, hit.target_type, target
            )
            relations.append(hit)
        return list(entities.values()), relations

    def find_gaps(self) -> dict[str, int]:
        """Return how often each kind of gap occurs (see :mod:`runic.rag.graph.gaps`)."""
        return find_gaps(self._driver)

    def _expand_typed(
        self, keys: list[str], max_hops: int
    ) -> tuple[list[EntityHit], list[RelationHit]]:
        """Follow relations of any type and return both ends of each."""
        relations = self.relations_along(keys, [], max_hops=max_hops)
        ends = [key for hit in relations for key in (hit.source_key, hit.target_key)]
        return self.get_entities(list(dict.fromkeys([*keys, *ends]))), relations

    def relations_along(
        self,
        keys: Sequence[str],
        relations: Sequence[str],
        *,
        max_hops: int,
        without: Collection[str] = (),
    ) -> list[RelationHit]:
        """Follow *relations* from *keys*, with at most ``_MAX_FOLLOWED`` in each step.

        An empty list allows all.  Only relations connect two entities, so no list
        of types is needed then.  The caller chooses the best ones.  What only the
        documents in *without* state is left out.
        """
        limit = _MAX_FOLLOWED
        hits: dict[tuple[str, str, str], RelationHit] = {}
        reached = set(keys)
        edge = set(reached)
        for _ in range(max_hops):
            found = [
                hit
                for end in ("a", "b")
                for hit in self._relations_at(
                    end, sorted(edge), limit, relations, without
                )
            ]
            for hit in found[:limit]:
                key = (hit.source_key, hit.rel_type, hit.target_key)
                hits.setdefault(key, hit)
            ends = [k for h in found[:limit] for k in (h.source_key, h.target_key)]
            edge = set(ends) - reached
            if not edge:
                break
            reached |= edge
        return list(hits.values())

    def _relations_at(
        self,
        end: str,
        keys: list[str],
        limit: int,
        only: Sequence[str],
        without: Collection[str],
    ) -> list[RelationHit]:
        result = self._driver.execute(
            f"MATCH (a:Entity)-[r]->(b:Entity) WHERE {end}.canonical_key IN $keys "
            f"AND (size($types) = 0 OR type(r) IN $types) AND {STILL_READ} "
            f"RETURN {RELATION_COLUMNS} ORDER BY sk, rel, tk LIMIT {limit}",
            {"keys": keys, "types": list(only), "without": list(without)},
        )
        return [relation_hit(row, without) for row in result.rows]

    @staticmethod
    def _collect_hit(
        sink: dict[str, EntityHit],
        key: Any,
        name: Any,
        type_: Any,
        description: Any,
    ) -> None:
        """Add an EntityHit (score 1.0) to *sink* if *key* is new."""
        if key is None or str(key) in sink:
            return
        sink[str(key)] = EntityHit(
            canonical_key=str(key),
            name=str(name or ""),
            type=str(type_ or ""),
            description=str(description or ""),
            score=1.0,
        )

    def chunks_for_entities(self, keys: list[str], *, limit: int) -> list[ChunkHit]:
        """Chunks that MENTION any given entity, newest/lowest-seq first."""
        if not keys:
            return []
        result = self._driver.execute(
            "MATCH (c:Chunk)-[:MENTIONS]->(e:Entity) "
            "WHERE e.canonical_key IN $keys "
            "WITH DISTINCT c "
            "RETURN c.id, c.text, c.source, c.seq, c.own_text "
            "ORDER BY c.seq ASC "
            f"LIMIT {int(limit)}",
            {"keys": keys},
        )
        return [
            ChunkHit(
                id=str(row[0]),
                text=str(row[1] or ""),
                source=str(row[2] or ""),
                score=1.0,
                own_text=None if row[4] is None else str(row[4]),
            )
            for row in result.rows
            if row[0] is not None
        ]
