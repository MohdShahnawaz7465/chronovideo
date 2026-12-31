"""ChronoVideo — Vector Database & Hybrid Retrieval Service.

Primary dense encoder: Google Gemini `gemini-embedding-001` (Matryoshka 768-dim, L2-normalized)
for true synonym & conceptual semantic search when `GEMINI_API_KEY` is configured.

Fallback dense encoder: Deterministic 384-dim BLAKE2b feature hashing (works offline with
zero external dependencies and stays consistent across process restarts).

Both encoders persist in separate ChromaDB collections (never mixing vector spaces!) and
rerank candidates with Okapi BM25 lexical scoring for crisp technical term recall.
"""

import logging
import re
from pathlib import Path
from typing import Any

from ..config import CACHE_MAX_SIZE, CACHE_TTL_SECONDS, CHROMA_DIR
from .cache import TTLCache
from .embeddings import embed_query_gemini, embed_texts_gemini, get_embedding_dim
from .ml_clustering import compute_bm25_scores, cosine_similarity, tokenize_and_vectorize

logger = logging.getLogger("chronovideo.vectordb")

try:
    import chromadb
except ImportError:  # pragma: no cover
    chromadb = None

# Stronger semantic weight when real Gemini embeddings are active; balanced for BLAKE2b fallback
GEMINI_DENSE_WEIGHT = 0.75
GEMINI_BM25_WEIGHT = 0.25
HYBRID_DENSE_WEIGHT = 0.65
HYBRID_BM25_WEIGHT = 0.35


def safe_collection_name(video_id: str, namespace: str | None = None) -> str:
    """Produces a ChromaDB-compliant collection name (3..63 chars, [a-zA-Z0-9_-])."""
    prefix = f"video_{namespace}_{video_id}" if namespace else f"video_{video_id}"
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", prefix).strip("_-")
    if len(cleaned) < 3:
        cleaned = f"{cleaned}_col"
    return cleaned[:63]


class ChronoVectorStore:
    def __init__(self, storage_dir: Path | None = None):
        self.storage_dir = storage_dir or CHROMA_DIR
        self.client = None
        self.memory_store: TTLCache[list[dict[str, Any]]] = TTLCache(
            max_size=CACHE_MAX_SIZE,
            ttl_seconds=CACHE_TTL_SECONDS,
        )
        self.semantic_store: TTLCache[dict[str, Any]] = TTLCache(
            max_size=CACHE_MAX_SIZE,
            ttl_seconds=CACHE_TTL_SECONDS,
        )

        if chromadb is not None:
            try:
                self.client = chromadb.PersistentClient(path=str(self.storage_dir))
                logger.info("ChromaDB initialized at %s", self.storage_dir)
            except Exception as exc:
                logger.warning("ChromaDB init failed (%s); falling back to in-memory store.", exc)

    def get_or_create_collection(self, video_id: str, namespace: str | None = None):
        """Returns the ChromaDB collection for a video/namespace, or None if unavailable."""
        if not self.client:
            return None
        try:
            return self.client.get_or_create_collection(
                name=safe_collection_name(video_id, namespace=namespace),
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as exc:
            logger.warning("ChromaDB collection error for %s (%s): %s", video_id, namespace, exc)
            return None

    def get_active_backend(self, video_id: str) -> str:
        """Reports which retrieval space is indexed for the given video."""
        sem = self.semantic_store.get(video_id)
        if sem is not None:
            return "hybrid_gemini_bm25"
        dim = get_embedding_dim()
        collection = self.get_or_create_collection(video_id, namespace=f"gem{dim}")
        if collection is not None:
            try:
                if collection.count() > 0:
                    return "hybrid_gemini_bm25"
            except Exception:
                pass
        return "hybrid_hash384_bm25"

    def _upsert_collection(
        self,
        collection: Any,
        video_id: str,
        chunks: list[dict[str, Any]],
        vectors: list[list[float]],
    ) -> int | None:
        if collection is None:
            return None
        try:
            ids = [c["chunk_id"] for c in chunks]
            documents = [c["text"] for c in chunks]
            metadatas = [
                {
                    "start_sec": float(c["start_sec"]),
                    "end_sec": float(c["end_sec"]),
                    "time_str": c["time_str"],
                    "video_id": video_id,
                }
                for c in chunks
            ]
            collection.upsert(ids=ids, documents=documents, metadatas=metadatas, embeddings=vectors)
            return len(ids)
        except Exception as exc:
            logger.warning("ChromaDB upsert failed for %s (%s); kept in memory store.", video_id, exc)
            return None

    def index_video_chunks(self, video_id: str, chunks: list[dict[str, Any]]) -> int:
        """Indexes temporal segments into BLAKE2b fallback and (when available) Gemini space."""
        if not chunks:
            return 0

        # 1. Always build deterministic 384-dim BLAKE2b fallback index
        hash_vectors = [tokenize_and_vectorize(c.get("text", "")) for c in chunks]
        self.memory_store.set(
            video_id,
            [{**c, "vector": vec} for c, vec in zip(chunks, hash_vectors, strict=True)],
        )
        hash_collection = self.get_or_create_collection(video_id)
        hash_count = self._upsert_collection(hash_collection, video_id, chunks, hash_vectors)

        # 2. Try real Gemini semantic embeddings in an isolated collection namespace
        dim = get_embedding_dim()
        texts = [c.get("text", "") for c in chunks]
        gem_vectors = embed_texts_gemini(texts, task_type="RETRIEVAL_DOCUMENT", dim=dim)
        if gem_vectors is not None and len(gem_vectors) == len(chunks):
            self.semantic_store.set(
                video_id,
                {
                    "dim": dim,
                    "items": [{**c, "vector": vec} for c, vec in zip(chunks, gem_vectors, strict=True)],
                },
            )
            gem_collection = self.get_or_create_collection(video_id, namespace=f"gem{dim}")
            gem_count = self._upsert_collection(gem_collection, video_id, chunks, gem_vectors)
            logger.info("Indexed %d chunks for %s using Gemini embeddings (%d-dim).", len(chunks), video_id, dim)
            return gem_count if gem_count is not None else len(chunks)

        return hash_count if hash_count is not None else len(chunks)

    def _query_collection(
        self,
        collection: Any,
        query_vec: list[float],
        pool_k: int,
    ) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        if collection is None:
            return candidates
        try:
            count = collection.count()
            if count <= 0:
                return candidates
            results = collection.query(
                query_embeddings=[query_vec],
                n_results=min(pool_k, count),
                include=["documents", "metadatas", "distances"],
            )
            if results and results.get("ids") and results["ids"][0]:
                for i, cid in enumerate(results["ids"][0]):
                    meta = results["metadatas"][0][i]
                    dist = results["distances"][0][i] if results.get("distances") else 0.5
                    dense_sim = max(0.0, min(1.0, 1.0 - float(dist)))
                    candidates.append(
                        {
                            "chunk_id": cid,
                            "text": results["documents"][0][i],
                            "start_sec": meta["start_sec"],
                            "end_sec": meta["end_sec"],
                            "time_str": meta["time_str"],
                            "dense_similarity": dense_sim,
                        }
                    )
        except Exception as exc:
            logger.warning("ChromaDB query failed (%s); falling back to memory store.", exc)
        return candidates

    def _rerank_hybrid(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        top_k: int,
        retrieval_method: str,
        dense_weight: float,
        bm25_weight: float,
    ) -> list[dict[str, Any]]:
        """Combines dense cosine similarity with normalized Okapi BM25 lexical scores."""
        if not candidates:
            return []
        docs = [c["text"] for c in candidates]
        bm25_scores = compute_bm25_scores(query, docs)
        max_bm25 = max(bm25_scores) if bm25_scores else 0.0

        reranked: list[dict[str, Any]] = []
        for cand, bm25 in zip(candidates, bm25_scores, strict=True):
            norm_bm25 = (bm25 / max_bm25) if max_bm25 > 0.0 else 0.0
            dense_sim = float(cand.get("dense_similarity", 0.0))
            hybrid = dense_weight * dense_sim + bm25_weight * norm_bm25
            reranked.append(
                {
                    "chunk_id": cand["chunk_id"],
                    "text": cand["text"],
                    "start_sec": cand["start_sec"],
                    "end_sec": cand["end_sec"],
                    "time_str": cand["time_str"],
                    "similarity": round(hybrid, 3),
                    "dense_similarity": round(dense_sim, 3),
                    "bm25_score": round(bm25, 3),
                    "retrieval_method": retrieval_method,
                }
            )
        reranked.sort(key=lambda x: x["similarity"], reverse=True)
        return reranked[:top_k]

    def search_similar_moments(self, video_id: str, query: str, top_k: int = 4) -> list[dict[str, Any]]:
        """Hybrid retrieval: tries Gemini semantic space first, falls back to BLAKE2b + BM25."""
        if not query or not query.strip():
            return []

        pool_k = max(top_k * 3, 12)

        # 1. Try Gemini semantic embeddings if this lecture has a Gemini index
        sem_entry = self.semantic_store.get(video_id)
        dim = int(sem_entry["dim"]) if sem_entry else get_embedding_dim()
        gem_collection = self.get_or_create_collection(video_id, namespace=f"gem{dim}")
        has_gem_index = sem_entry is not None
        if not has_gem_index and gem_collection is not None:
            try:
                has_gem_index = gem_collection.count() > 0
            except Exception:
                has_gem_index = False

        if has_gem_index:
            gem_q = embed_query_gemini(query, dim=dim)
            if gem_q is not None:
                candidates = self._query_collection(gem_collection, gem_q, pool_k)
                if not candidates and sem_entry is not None:
                    for item in sem_entry.get("items", []):
                        candidates.append(
                            {
                                "chunk_id": item["chunk_id"],
                                "text": item["text"],
                                "start_sec": item["start_sec"],
                                "end_sec": item["end_sec"],
                                "time_str": item["time_str"],
                                "dense_similarity": cosine_similarity(gem_q, item["vector"]),
                            }
                        )
                if candidates:
                    return self._rerank_hybrid(
                        query,
                        candidates,
                        top_k,
                        retrieval_method="hybrid_gemini_bm25",
                        dense_weight=GEMINI_DENSE_WEIGHT,
                        bm25_weight=GEMINI_BM25_WEIGHT,
                    )

        # 2. Deterministic BLAKE2b + BM25 fallback
        hash_q = tokenize_and_vectorize(query)
        hash_collection = self.get_or_create_collection(video_id)
        candidates = self._query_collection(hash_collection, hash_q, pool_k)
        if not candidates:
            stored = self.memory_store.get(video_id) or []
            for item in stored:
                candidates.append(
                    {
                        "chunk_id": item["chunk_id"],
                        "text": item["text"],
                        "start_sec": item["start_sec"],
                        "end_sec": item["end_sec"],
                        "time_str": item["time_str"],
                        "dense_similarity": cosine_similarity(hash_q, item["vector"]),
                    }
                )

        return self._rerank_hybrid(
            query,
            candidates,
            top_k,
            retrieval_method="hybrid_hash384_bm25",
            dense_weight=HYBRID_DENSE_WEIGHT,
            bm25_weight=HYBRID_BM25_WEIGHT,
        )


# Global singleton vector store
vector_store = ChronoVectorStore()
