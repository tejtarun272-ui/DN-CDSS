"""Vector retrieval over the knowledge base.

Retrieval design
----------------
**Multi-query, not single-query.** A symptom description may mention burning,
numbness and a three-month duration. Embedding the whole description into one
vector blurs those into an average that matches nothing well. Instead one query
is issued per detected concept (using the concept's canonical label, which is
clean topical text) plus one for the full input, and the result lists are fused.

**Reciprocal Rank Fusion for combining query results.** RRF scores a chunk by
``sum(1 / (k + rank))`` across queries. It needs no score calibration between
queries - only ranks - which is exactly right here because cosine scores from
different query lengths are not directly comparable. Reference: Cormack,
Clarke & Buettcher, SIGIR 2009.

**Two interchangeable index backends.** ``numpy`` performs exact cosine search
with one matrix product; for a corpus of this size (order 10^2 chunks) it is both
faster than building an approximate index and returns exact neighbours, so it is
the default. ``faiss`` is implemented for the scale-out story and for
benchmarking in the dissertation, and is loaded only if the optional dependency
is installed - a missing FAISS degrades to a clear error, never to silent
wrongness.

**Vector-space safety.** Chunks record which model embedded them. If the
configured retrieval model differs from the stored one, the index build raises
rather than comparing vectors from two different spaces.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.config import Settings, VectorStoreBackend, get_settings
from app.core.errors import ConfigurationError, KnowledgeBaseUnavailableError
from app.core.logging import get_logger
from app.db.models import KnowledgeChunk
from app.nlp.encoder import ModelRole, get_model_registry

logger = get_logger(__name__)

#: RRF smoothing constant. 60 is the value used in the original paper and is
#: standard practice; it damps the influence of the top rank just enough that a
#: chunk ranked 2nd by three queries can outrank one ranked 1st by a single query.
RRF_K = 60


@dataclass(slots=True)
class ChunkRecord:
    """A knowledge chunk with its document provenance, held in memory."""

    chunk_id: int
    document_id: int
    doc_key: str
    title: str
    category: str
    content: str
    summary: str | None
    source_organization: str
    source_title: str
    source_url: str
    source_type: str
    source_citation: str | None
    publication_year: int | None
    chunk_index: int
    related_concepts: list[str] = field(default_factory=list)


@dataclass(slots=True)
class RetrievedEvidence:
    """One retrieved chunk with scores and the queries that found it."""

    chunk: ChunkRecord
    rank: int
    score: float
    fused_score: float
    query_key: str
    query_text: str
    contributing_queries: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk.chunk_id,
            "document_id": self.chunk.document_id,
            "doc_key": self.chunk.doc_key,
            "title": self.chunk.title,
            "category": self.chunk.category,
            "content": self.chunk.content,
            "summary": self.chunk.summary,
            "chunk_index": self.chunk.chunk_index,
            "source": {
                "organization": self.chunk.source_organization,
                "title": self.chunk.source_title,
                "url": self.chunk.source_url,
                "type": self.chunk.source_type,
                "citation": self.chunk.source_citation,
                "publication_year": self.chunk.publication_year,
            },
            "rank": self.rank,
            "similarity": round(self.score, 4),
            "fused_score": round(self.fused_score, 6),
            "query_key": self.query_key,
            "query_text": self.query_text,
            "contributing_queries": self.contributing_queries,
        }


@dataclass(slots=True)
class RetrievalOutcome:
    """Everything the retrieval stage produced."""

    evidence: list[RetrievedEvidence]
    queries: list[dict[str, str]]
    latency_ms: float
    embedding_latency_ms: float
    index_size: int
    backend: str


class VectorIndex:
    """Cosine-similarity index over knowledge chunk embeddings."""

    def __init__(
        self,
        records: list[ChunkRecord],
        matrix: np.ndarray,
        embedding_model: str,
        backend: VectorStoreBackend,
    ) -> None:
        self.records = records
        self.matrix = matrix
        self.embedding_model = embedding_model
        self.backend = backend
        self._faiss_index: Any | None = None
        if backend is VectorStoreBackend.FAISS and matrix.size:
            self._faiss_index = self._build_faiss(matrix)

    @staticmethod
    def _build_faiss(matrix: np.ndarray) -> Any:
        try:
            import faiss  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ConfigurationError(
                "VECTOR_STORE_BACKEND=faiss but the faiss package is not installed. "
                "Install it with 'pip install faiss-cpu' or set VECTOR_STORE_BACKEND=numpy.",
                detail={"cause": str(exc)},
            ) from exc
        # Inner product on L2-normalised vectors == cosine similarity.
        index = faiss.IndexFlatIP(matrix.shape[1])
        index.add(matrix)
        return index

    @property
    def size(self) -> int:
        return len(self.records)

    def search(self, query: np.ndarray, top_k: int) -> list[tuple[int, float]]:
        """Return ``(record position, similarity)`` for the top ``top_k`` chunks."""
        if self.size == 0:
            return []
        top_k = min(top_k, self.size)
        if self._faiss_index is not None:
            scores, indices = self._faiss_index.search(query.reshape(1, -1), top_k)
            return [
                (int(index), float(score))
                for index, score in zip(indices[0], scores[0])
                if index >= 0
            ]
        similarities = self.matrix @ query
        # argpartition is O(n) vs O(n log n) for a full sort; we only need top_k.
        top_positions = np.argpartition(-similarities, top_k - 1)[:top_k]
        ordered = top_positions[np.argsort(-similarities[top_positions])]
        return [(int(position), float(similarities[position])) for position in ordered]


def build_vector_index(session: Session, settings: Settings | None = None) -> VectorIndex:
    """Load all embedded chunks into an in-memory index."""
    settings = settings or get_settings()
    expected_model = settings.retrieval_model_name

    rows = list(
        session.execute(
            select(KnowledgeChunk)
            .options(joinedload(KnowledgeChunk.document))
            .where(KnowledgeChunk.embedding.is_not(None))
            .order_by(KnowledgeChunk.document_id, KnowledgeChunk.chunk_index)
        ).scalars()
    )
    if not rows:
        raise KnowledgeBaseUnavailableError(
            "No embedded knowledge chunks are present in the database.",
            detail={"hint": "Run scripts/init_knowledge.py to ingest the knowledge base."},
        )

    mismatched = [row.id for row in rows if row.embedding_model != expected_model]
    if mismatched:
        raise ConfigurationError(
            "Stored chunk embeddings were produced by a different model than "
            f"RETRIEVAL_MODEL_NAME={expected_model!r}. Re-run the knowledge loader "
            "so all vectors live in the same space.",
            detail={
                "expected_model": expected_model,
                "mismatched_chunks": len(mismatched),
                "hint": "python scripts/init_knowledge.py --reembed",
            },
        )

    records: list[ChunkRecord] = []
    vectors: list[np.ndarray] = []
    for row in rows:
        document = row.document
        if document is None or not document.is_active:
            continue
        vector = np.frombuffer(row.embedding or b"", dtype="float32")
        if row.embedding_dim and vector.size != row.embedding_dim:
            continue
        records.append(
            ChunkRecord(
                chunk_id=row.id,
                document_id=document.id,
                doc_key=document.doc_key,
                title=document.title,
                category=document.category,
                content=row.content,
                summary=document.summary,
                source_organization=document.source_organization,
                source_title=document.source_title,
                source_url=document.source_url,
                source_type=document.source_type,
                source_citation=document.source_citation,
                publication_year=document.publication_year,
                chunk_index=row.chunk_index,
                related_concepts=list((document.extra_metadata or {}).get("related_concepts", [])),
            )
        )
        vectors.append(vector)

    if not records:
        raise KnowledgeBaseUnavailableError("No active knowledge chunks available for retrieval.")

    matrix = np.vstack(vectors).astype("float32", copy=False)
    logger.info(
        "vector index built",
        extra={
            "chunks": len(records),
            "dim": int(matrix.shape[1]),
            "backend": str(settings.vector_store_backend),
            "model": expected_model,
        },
    )
    return VectorIndex(records, matrix, expected_model, settings.vector_store_backend)


class VectorIndexCache:
    """Caches the index; invalidated after knowledge ingestion."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._index: VectorIndex | None = None
        self._key: str | None = None

    def get(self, session: Session, settings: Settings | None = None) -> VectorIndex:
        settings = settings or get_settings()
        key = f"{settings.retrieval_model_name}|{settings.vector_store_backend}"
        if self._index is not None and self._key == key:
            return self._index
        with self._lock:
            if self._index is not None and self._key == key:
                return self._index
            self._index = build_vector_index(session, settings)
            self._key = key
            return self._index

    def invalidate(self) -> None:
        with self._lock:
            self._index = None
            self._key = None


_index_cache = VectorIndexCache()


def invalidate_vector_index() -> None:
    """Force an index rebuild (called after ingestion)."""
    _index_cache.invalidate()


def get_vector_index(session: Session, settings: Settings | None = None) -> VectorIndex:
    return _index_cache.get(session, settings)


@dataclass(frozen=True, slots=True)
class RetrievalQuery:
    """One sub-query issued against the index."""

    key: str
    text: str


def build_queries(
    concept_labels: list[tuple[str, str]], full_text: str, limit: int = 8
) -> list[RetrievalQuery]:
    """Compose the query set: one per detected concept, plus the full input.

    Concept labels rather than raw mentions are used for concept queries because
    the labels are clean topical English/Hindi that sits close to the knowledge
    documents in embedding space, whereas a raw mention carries conversational
    noise ("mere pairon mein").
    """
    queries = [
        RetrievalQuery(key=concept_key, text=label)
        for concept_key, label in concept_labels[:limit]
        if label.strip()
    ]
    trimmed = full_text.strip()
    if trimmed:
        queries.append(RetrievalQuery(key="__full_text__", text=trimmed))
    return queries


def retrieve(
    session: Session,
    queries: list[RetrievalQuery],
    settings: Settings | None = None,
) -> RetrievalOutcome:
    """Run every query, fuse the rankings, and return ranked evidence."""
    settings = settings or get_settings()
    started = time.perf_counter()
    index = get_vector_index(session, settings)

    if not queries:
        return RetrievalOutcome(
            evidence=[],
            queries=[],
            latency_ms=0.0,
            embedding_latency_ms=0.0,
            index_size=index.size,
            backend=str(settings.vector_store_backend),
        )

    encoder = get_model_registry().get_encoder(ModelRole.RETRIEVAL, settings)
    encoded = encoder.encode([query.text for query in queries])

    # position -> fused score, and the per-query detail behind it
    fused: dict[int, float] = {}
    best_similarity: dict[int, tuple[float, str, str]] = {}
    contributions: dict[int, list[dict[str, Any]]] = {}

    for query_position, query in enumerate(queries):
        hits = index.search(encoded.embeddings[query_position], settings.retrieval_per_query_k)
        for rank, (position, similarity) in enumerate(hits, start=1):
            if similarity < settings.retrieval_min_score:
                continue
            fused[position] = fused.get(position, 0.0) + 1.0 / (RRF_K + rank)
            contributions.setdefault(position, []).append(
                {
                    "query_key": query.key,
                    "query_text": query.text,
                    "rank": rank,
                    "similarity": round(similarity, 4),
                }
            )
            current = best_similarity.get(position)
            if current is None or similarity > current[0]:
                best_similarity[position] = (similarity, query.key, query.text)

    ordered = sorted(fused.items(), key=lambda item: item[1], reverse=True)[
        : settings.retrieval_top_k
    ]

    evidence: list[RetrievedEvidence] = []
    for rank, (position, fused_score) in enumerate(ordered, start=1):
        similarity, query_key, query_text = best_similarity[position]
        evidence.append(
            RetrievedEvidence(
                chunk=index.records[position],
                rank=rank,
                score=similarity,
                fused_score=fused_score,
                query_key=query_key,
                query_text=query_text,
                contributing_queries=sorted(
                    contributions.get(position, []), key=lambda item: item["rank"]
                ),
            )
        )

    latency_ms = (time.perf_counter() - started) * 1000.0
    logger.info(
        "retrieval complete",
        extra={
            "queries": len(queries),
            "results": len(evidence),
            "index_size": index.size,
            "latency_ms": round(latency_ms, 1),
        },
    )
    return RetrievalOutcome(
        evidence=evidence,
        queries=[{"key": query.key, "text": query.text} for query in queries],
        latency_ms=latency_ms,
        embedding_latency_ms=encoded.latency_ms,
        index_size=index.size,
        backend=str(settings.vector_store_backend),
    )


__all__ = [
    "ChunkRecord",
    "RRF_K",
    "RetrievalOutcome",
    "RetrievalQuery",
    "RetrievedEvidence",
    "VectorIndex",
    "VectorIndexCache",
    "build_queries",
    "build_vector_index",
    "get_vector_index",
    "invalidate_vector_index",
    "retrieve",
]
