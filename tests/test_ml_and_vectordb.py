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

    gem_name = safe_collection_name("abc12345678", namespace="gem768")
    assert gem_name != safe_collection_name("abc12345678")
    assert "gem768" in gem_name


def test_gemini_embeddings_client_and_normalization():
    from unittest.mock import MagicMock, patch

    from backend.app.services.embeddings import embed_texts_gemini, l2_normalize

    normed = l2_normalize([3.0, 4.0])
    assert abs(normed[0] - 0.6) < 1e-6 and abs(normed[1] - 0.8) < 1e-6

    # Missing key returns None safely
    with patch.dict("os.environ", {"GEMINI_API_KEY": ""}, clear=False):
        with patch("backend.app.services.embeddings.GEMINI_API_KEY", ""):
            assert embed_texts_gemini(["hello"]) is None

    # Valid response uses x-goog-api-key header (never query param) and normalizes output
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "embeddings": [
            {"values": [3.0, 4.0] + [0.0] * 126},
            {"values": [0.0, 5.0] + [0.0] * 126},
        ]
    }
    with (
        patch.dict("os.environ", {"GEMINI_API_KEY": "real-test-key"}, clear=False),
        patch("backend.app.services.embeddings.requests.post", return_value=fake_resp) as mock_post,
    ):
        vecs = embed_texts_gemini(["doc 1", "doc 2"], dim=128)
        assert vecs is not None and len(vecs) == 2
        assert len(vecs[0]) == 128
        assert abs(math.sqrt(sum(x * x for x in vecs[0])) - 1.0) < 1e-6
        call_url = mock_post.call_args.args[0]
        call_headers = mock_post.call_args.kwargs["headers"]
        assert "key=" not in call_url
        assert call_headers["x-goog-api-key"] == "real-test-key"

    # HTTP failure returns None cleanly
    err_resp = MagicMock()
    err_resp.status_code = 429
    with (
        patch.dict("os.environ", {"GEMINI_API_KEY": "real-test-key"}, clear=False),
        patch("backend.app.services.embeddings.requests.post", return_value=err_resp),
    ):
        assert embed_texts_gemini(["doc 1"], dim=128) is None


def test_vector_store_gemini_synonym_search_and_fallback(tmp_path):
    from unittest.mock import patch

    store = ChronoVectorStore(storage_dir=tmp_path / "chroma_gem")
    # Chunks share ZERO exact keywords with the synonym query "vehicle steering"
    chunks = [
        {"chunk_id": "c1", "start_sec": 0.0, "end_sec": 30.0, "time_str": "00:00", "text": "How automobiles turn corners using rack and pinion."},
        {"chunk_id": "c2", "start_sec": 30.0, "end_sec": 60.0, "time_str": "00:30", "text": "Sorting arrays quickly using recursive partitions."},
    ]
    gem_doc_vecs = [
        [1.0, 0.0] + [0.0] * 126,  # automobile chunk
        [0.0, 1.0] + [0.0] * 126,  # sorting chunk
    ]
    gem_query_vec = [0.99, 0.14] + [0.0] * 126  # synonym query close to c1

    with (
        patch("backend.app.services.vector_db.get_embedding_dim", return_value=128),
        patch("backend.app.services.vector_db.embed_texts_gemini", return_value=gem_doc_vecs),
        patch("backend.app.services.vector_db.embed_query_gemini", return_value=gem_query_vec),
    ):
        assert store.index_video_chunks("syn_vid_01", chunks) == 2
        assert store.get_active_backend("syn_vid_01") == "hybrid_gemini_bm25"

        results = store.search_similar_moments("syn_vid_01", "vehicle steering", top_k=2)
        assert results[0]["chunk_id"] == "c1"
        assert results[0]["retrieval_method"] == "hybrid_gemini_bm25"

    # When Gemini query embedding fails, cleanly falls back to BLAKE2b + BM25
    with (
        patch("backend.app.services.vector_db.get_embedding_dim", return_value=128),
        patch("backend.app.services.vector_db.embed_query_gemini", return_value=None),
    ):
        fb = store.search_similar_moments("syn_vid_01", "sorting arrays", top_k=2)
        assert fb[0]["chunk_id"] == "c2"
        assert fb[0]["retrieval_method"] == "hybrid_hash384_bm25"

    if store.client is not None and hasattr(store.client, "clear_system_cache"):
        store.client.clear_system_cache()
    store.client = None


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
