"""Unit tests for deterministic feature hashing, BM25 hybrid retrieval, and clustering."""

import math
import subprocess
import sys

from backend.app.services.cache import SlidingWindowRateLimiter, TTLCache
from backend.app.services.ml_clustering import (
    EMBEDDING_DIM,
    compute_bm25_scores,
    cosine_similarity,
    detect_topic_chapters,
    tokenize_and_vectorize,
)
from backend.app.services.vector_db import ChronoVectorStore, safe_collection_name


def test_feature_hashing_is_deterministic_across_hashseeds():
    """Vectors must stay identical across process restarts (different PYTHONHASHSEED)."""
    code = (
        "import json; from backend.app.services.ml_clustering import tokenize_and_vectorize; "
        "print(json.dumps(tokenize_and_vectorize('gradient descent learning rate')))"
    )
    out1 = subprocess.check_output([sys.executable, "-c", code], env={"PYTHONHASHSEED": "1"}, text=True)
    out2 = subprocess.check_output([sys.executable, "-c", code], env={"PYTHONHASHSEED": "99999"}, text=True)
    assert out1 == out2

    vec = tokenize_and_vectorize("gradient descent learning rate")
    assert len(vec) == EMBEDDING_DIM == 384
    norm = math.sqrt(sum(x * x for x in vec))
    assert abs(norm - 1.0) < 1e-6


def test_cosine_similarity_and_bm25():
    v1 = tokenize_and_vectorize("binary tree preorder traversal stack")
    v2 = tokenize_and_vectorize("preorder traversal using stack on binary tree")
    v3 = tokenize_and_vectorize("eigenvalues matrices linear algebra determinant")
    assert cosine_similarity(v1, v2) > cosine_similarity(v1, v3)

    docs = [
        "Introduction to neural networks and loss functions.",
        "The learning rate alpha controls gradient descent step size.",
        "Unrelated topic about database sharding and replication.",
    ]
    scores = compute_bm25_scores("learning rate gradient descent", docs)
    assert scores[1] > scores[0]
    assert scores[1] > scores[2]


def test_detect_topic_chapters_handles_normalized_and_raw_segments():
    segs = [
        {"chunk_id": "c1", "start_sec": 0, "end_sec": 30, "time_str": "00:00", "text": "Welcome to binary tree preorder traversal."},
        {"chunk_id": "c2", "start_sec": 30, "end_sec": 60, "time_str": "00:30", "text": "Preorder visits root left right with explicit stack."},
        {"chunk_id": "c3", "start_sec": 60, "end_sec": 90, "time_str": "01:00", "text": "Gradient descent minimizes cost function with learning rate."},
        {"chunk_id": "c4", "start_sec": 90, "end_sec": 120, "time_str": "01:30", "text": "Negative gradient steps downhill along partial derivatives."},
        {"chunk_id": "c5", "start_sec": 120, "end_sec": 150, "time_str": "02:00", "text": "Time complexity is O(N) and space complexity is O(H)."},
    ]
    chapters = detect_topic_chapters(segs)
    assert len(chapters) >= 2
    assert chapters[0]["chapter_id"] == "chap_01"
    assert chapters[0]["time_str"] == "00:00"
    assert chapters[-1]["end_sec"] == 150.0

    # Raw Whisper-style dict with 'start'/'duration' instead of 'start_sec'/'end_sec'
    raw = [
        {"start": 10.0, "duration": 20.0, "text": "First topic segment about stacks."},
        {"start": 30.0, "duration": 25.0, "text": "Second topic segment about queues."},
        {"start": 55.0, "duration": 30.0, "text": "Third topic segment about graphs."},
    ]
    raw_chaps = detect_topic_chapters(raw)
    assert raw_chaps[0]["start_sec"] == 10.0
    assert raw_chaps[0]["time_str"] == "00:10"


def test_vector_store_hybrid_search(tmp_path):
    store = ChronoVectorStore(storage_dir=tmp_path / "chroma")
    chunks = [
        {"chunk_id": "c1", "start_sec": 0.0, "end_sec": 40.0, "time_str": "00:00", "text": "Welcome to optimization and machine learning."},
        {"chunk_id": "c2", "start_sec": 40.0, "end_sec": 80.0, "time_str": "00:40", "text": "Backpropagation computes partial derivatives using the chain rule."},
        {"chunk_id": "c3", "start_sec": 80.0, "end_sec": 120.0, "time_str": "01:20", "text": "Stacks operate in LIFO order for tree traversals."},
    ]
    assert store.index_video_chunks("testvid_123", chunks) == 3
    results = store.search_similar_moments("testvid_123", "chain rule backpropagation", top_k=2)
    assert len(results) == 2
    assert results[0]["chunk_id"] == "c2"
    assert "bm25_score" in results[0]
    # Release ChromaDB handles cleanly (important on Windows)
    if store.client is not None and hasattr(store.client, "clear_system_cache"):
        store.client.clear_system_cache()
    store.client = None


def test_safe_collection_name():
    name = safe_collection_name("local/../../weird-id!")
    assert len(name) >= 3 and len(name) <= 63
    assert "/" not in name and "!" not in name


def test_ttl_cache_and_rate_limiter():
    cache: TTLCache[str] = TTLCache(max_size=2, ttl_seconds=60)
    cache.set("a", "1")
    cache.set("b", "2")
    cache.set("c", "3")  # evicts 'a'
    assert "a" not in cache
    assert cache.get("b") == "2"
    assert cache.get("c") == "3"

    limiter = SlidingWindowRateLimiter(limit_per_minute=2, window_seconds=60)
    assert limiter.allow("127.0.0.1")[0] is True
    assert limiter.allow("127.0.0.1")[0] is True
    allowed, retry = limiter.allow("127.0.0.1")
    assert allowed is False and retry >= 1
