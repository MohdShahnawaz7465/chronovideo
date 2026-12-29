"""ChronoVideo — Vector Database & Hybrid Retrieval Service.

Combines deterministic 384-dim BLAKE2b feature-hashing cosine search (persisted in ChromaDB
with an in-memory fallback) and Okapi BM25 lexical reranking.
"""

import logging
import re
from pathlib import Path
from typing import Any

from ..config import CACHE_MAX_SIZE, CACHE_TTL_SECONDS, CHROMA_DIR
from .cache import TTLCache
from .ml_clustering import compute_bm25_scores, cosine_similarity, tokenize_and_vectorize

logger = logging.getLogger("chronovideo.vectordb")

try:
    import chromadb
except ImportError:  # pragma: no cover
    chromadb = None

HYBRID_DENSE_WEIGHT = 0.65
HYBRID_BM25_WEIGHT = 0.35


def safe_collection_name(video_id: str) -> str:
    """Produces a ChromaDB-compliant collection name (3..63 chars, [a-zA-Z0-9_-])."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", f"video_{video_id}").strip("_-")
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

        if chromadb is not None:
            try:
                self.client = chromadb.PersistentClient(path=str(self.storage_dir))
                logger.info("ChromaDB initialized at %s", self.storage_dir)
            except Exception as exc:
                logger.warning("ChromaDB init failed (%s); falling back to in-memory store.", exc)

    def get_or_create_collection(self, video_id: str):
        """Returns the ChromaDB collection for a video, or None if unavailable."""
        if not self.client:
            return None
        try:
            return self.client.get_or_create_collection(
                name=safe_collection_name(video_id),
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as exc:
            logger.warning("ChromaDB collection error for %s: %s", video_id, exc)
            return None

    def index_video_chunks(self, video_id: str, chunks: list[dict[str, Any]]) -> int:
        """Indexes temporal segments into memory cache and persistent ChromaDB."""
        if not chunks:
            return 0

        vectors = [tokenize_and_vectorize(c.get("text", "")) for c in chunks]
        self.memory_store.set(
            video_id,
            [{**c, "vector": vec} for c, vec in zip(chunks, vectors, strict=True)],
        )

        collection = self.get_or_create_collection(video_id)
        if collection is not None:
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
                collection.upsert(
                    ids=ids,
                    documents=documents,
                    metadatas=metadatas,
                    embeddings=vectors,
                )
                return len(ids)
            except Exception as exc:
                logger.warning("ChromaDB upsert failed for %s (%s); kept in memory store.", video_id, exc)

        return len(chunks)

    def _rerank_hybrid(self, query: str, candidates: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
        """Combines hashed-vector cosine similarity with normalized BM25 lexical scores."""
        if not candidates:
            return []
        docs = [c["text"] for c in candidates]
        bm25_scores = compute_bm25_scores(query, docs)
        max_bm25 = max(bm25_scores) if bm25_scores else 0.0

        reranked: list[dict[str, Any]] = []
        for cand, bm25 in zip(candidates, bm25_scores, strict=True):
            norm_bm25 = (bm25 / max_bm25) if max_bm25 > 0.0 else 0.0
            dense_sim = float(cand.get("dense_similarity", 0.0))
            hybrid = HYBRID_DENSE_WEIGHT * dense_sim + HYBRID_BM25_WEIGHT * norm_bm25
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
                }
            )
        reranked.sort(key=lambda x: x["similarity"], reverse=True)
        return reranked[:top_k]

    def search_similar_moments(self, video_id: str, query: str, top_k: int = 4) -> list[dict[str, Any]]:
        """Hybrid retrieval: widens candidate pool via ChromaDB/memory, then reranks with BM25."""
        if not query or not query.strip():
            return []

        pool_k = max(top_k * 3, 12)
        query_vec = tokenize_and_vectorize(query)
        candidates: list[dict[str, Any]] = []

        # 1. Try ChromaDB HNSW candidate pool
        collection = self.get_or_create_collection(video_id)
        if collection is not None:
            try:
                count = collection.count()
                if count > 0:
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
                logger.warning("ChromaDB query failed for %s (%s); using memory fallback.", video_id, exc)

        # 2. Fallback to deterministic in-memory store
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
                        "dense_similarity": cosine_similarity(query_vec, item["vector"]),
                    }
                )

        return self._rerank_hybrid(query, candidates, top_k)


# Global singleton vector store
vector_store = ChronoVectorStore()
