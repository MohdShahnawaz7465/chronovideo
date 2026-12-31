"""ChronoVideo — Semantic Embeddings Service (Gemini REST API + safe fallback).

Uses Google Gemini's official `batchEmbedContents` endpoint (`gemini-embedding-001`,
default 768-dim via Matryoshka Representation Learning, L2-normalized) with the API key
sent strictly in the `x-goog-api-key` HTTP header.

Returns `None` cleanly whenever `GEMINI_API_KEY` is unset, invalid, rate-limited, or
unreachable so callers can fall back seamlessly to deterministic BLAKE2b hashing + BM25.
"""

import logging
import math
import os

import requests

from ..config import (
    GEMINI_API_KEY,
    GEMINI_EMBEDDING_DIM,
    GEMINI_EMBEDDING_MODEL,
    is_configured_key,
)

logger = logging.getLogger("chronovideo.embeddings")

MAX_BATCH_SIZE = 50


def l2_normalize(vec: list[float]) -> list[float]:
    """L2-normalizes a vector (required when truncating Gemini embeddings below 3072 dims)."""
    norm = math.sqrt(sum(x * x for x in vec))
    if norm <= 0.0:
        return vec
    return [x / norm for x in vec]


def _get_gemini_key() -> str:
    return os.getenv("GEMINI_API_KEY", "").strip() or GEMINI_API_KEY


def get_embedding_model() -> str:
    return os.getenv("GEMINI_EMBEDDING_MODEL", GEMINI_EMBEDDING_MODEL).strip() or "gemini-embedding-001"


def get_embedding_dim() -> int:
    raw = os.getenv("GEMINI_EMBEDDING_DIM", str(GEMINI_EMBEDDING_DIM)).strip()
    try:
        val = int(raw)
    except ValueError:
        val = GEMINI_EMBEDDING_DIM
    return max(128, min(3072, val))


def is_gemini_embeddings_enabled() -> bool:
    """Returns True when a real (non-placeholder) GEMINI_API_KEY is available."""
    return is_configured_key(_get_gemini_key())


def get_configured_retrieval_method() -> str:
    """Reports the configured retrieval mode for health checks."""
    return "hybrid_gemini_bm25" if is_gemini_embeddings_enabled() else "hybrid_hash384_bm25"


def embed_texts_gemini(
    texts: list[str],
    task_type: str = "RETRIEVAL_DOCUMENT",
    dim: int | None = None,
    timeout_sec: float = 12.0,
) -> list[list[float]] | None:
    """Embeds a list of texts via Gemini `batchEmbedContents`.

    Returns L2-normalized vectors aligned with `texts`, or `None` on missing key/error.
    """
    api_key = _get_gemini_key()
    if not is_configured_key(api_key) or not texts:
        return None

    model = get_embedding_model()
    out_dim = dim if dim is not None else get_embedding_dim()
    model_resource = model if model.startswith("models/") else f"models/{model}"
    url = f"https://generativelanguage.googleapis.com/v1beta/{model_resource}:batchEmbedContents"
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}

    all_vectors: list[list[float]] = []

    for start in range(0, len(texts), MAX_BATCH_SIZE):
        batch = texts[start : start + MAX_BATCH_SIZE]
        payload = {
            "requests": [
                {
                    "model": model_resource,
                    "content": {"parts": [{"text": (t or "").strip() or " "}]},
                    "taskType": task_type,
                    "outputDimensionality": out_dim,
                }
                for t in batch
            ]
        }

        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout_sec)
            if resp.status_code != 200:
                logger.warning("Gemini embeddings returned HTTP %s", resp.status_code)
                return None
            data = resp.json()
            embeddings = data.get("embeddings")
            if not isinstance(embeddings, list) or len(embeddings) != len(batch):
                logger.warning("Gemini embeddings response length mismatch.")
                return None

            for item in embeddings:
                values = item.get("values") if isinstance(item, dict) else None
                if not isinstance(values, list) or len(values) != out_dim:
                    logger.warning("Gemini embedding vector dimension mismatch (expected %d).", out_dim)
                    return None
                all_vectors.append(l2_normalize([float(v) for v in values]))
        except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
            logger.warning("Gemini embeddings request failed: %s", exc)
            return None

    return all_vectors


def embed_query_gemini(
    query: str,
    dim: int | None = None,
    timeout_sec: float = 8.0,
) -> list[float] | None:
    """Embeds a single search query with `RETRIEVAL_QUERY` task type."""
    cleaned = (query or "").strip()
    if not cleaned:
        return None
    vectors = embed_texts_gemini([cleaned], task_type="RETRIEVAL_QUERY", dim=dim, timeout_sec=timeout_sec)
    if not vectors:
        return None
    return vectors[0]
