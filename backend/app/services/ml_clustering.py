"""ChronoVideo — Deterministic Feature Hashing, BM25, and Adaptive Topic Clustering.

Uses deterministic signed BLAKE2b feature hashing (384-dim, L2-normalized) so vectors remain
identical across process restarts (unlike Python's salted built-in hash()). Pair with BM25
scoring in ChronoVectorStore for true hybrid lexical + hashed-vector retrieval without heavy
GPU/PyTorch dependencies.
"""

import hashlib
import math
import re
from collections import Counter
from typing import Any

EMBEDDING_DIM = 384

STOPWORDS = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "are", "from", "was", "were",
        "have", "has", "had", "not", "but", "you", "your", "our", "their", "they",
        "what", "when", "where", "which", "who", "how", "why", "can", "will", "just",
        "into", "also", "more", "some", "such", "then", "than", "here", "there", "all",
        "each", "one", "two", "very", "use", "using", "used", "about", "like", "now",
        "today", "going", "let", "lets", "welcome", "back", "video", "lecture", "okay",
        "yeah", "well", "really", "actually", "basically", "thing", "things", "something",
    }
)


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    """Extracts lowercase alphanumeric tokens (length >= 2, preserving CS terms like dp/ai/ml)."""
    tokens = re.findall(r"[a-zA-Z0-9\+\#]{2,}", (text or "").lower())
    if drop_stopwords:
        return [t for t in tokens if t not in STOPWORDS]
    return tokens


def _format_ts(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs else f"{mins:02d}:{secs:02d}"


def tokenize_and_vectorize(text: str, vocab_size: int = EMBEDDING_DIM) -> list[float]:
    """Deterministic L2-normalized signed feature-hashing vector (BLAKE2b).

    Includes unigrams and bigrams to capture short technical phrases such as
    "learning rate", "cost function", and "binary tree".
    """
    tokens = tokenize(text, drop_stopwords=True)
    vec = [0.0] * vocab_size
    if not tokens:
        return vec

    features = list(tokens)
    if len(tokens) >= 2:
        features.extend(f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1))

    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "big")
        idx = h % vocab_size
        sign = 1.0 if ((h >> 32) & 1) == 0 else -1.0
        vec[idx] += sign

    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 0.0:
        vec = [x / norm for x in vec]
    return vec


def cosine_similarity(v1: list[float], v2: list[float]) -> float:
    """Computes cosine similarity clamped to [0.0, 1.0]."""
    dot = sum(a * b for a, b in zip(v1, v2, strict=True))
    norm1 = math.sqrt(sum(a * a for a in v1))
    norm2 = math.sqrt(sum(b * b for b in v2))
    if norm1 == 0.0 or norm2 == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm1 * norm2)))


def compute_bm25_scores(
    query: str,
    documents: list[str],
    k1: float = 1.5,
    b: float = 0.75,
) -> list[float]:
    """Computes Okapi BM25 lexical relevance scores for query against documents."""
    n_docs = len(documents)
    if n_docs == 0:
        return []
    q_tokens = tokenize(query, drop_stopwords=True)
    if not q_tokens:
        q_tokens = tokenize(query, drop_stopwords=False)
    if not q_tokens:
        return [0.0] * n_docs

    doc_tokens = [tokenize(doc, drop_stopwords=True) for doc in documents]
    doc_lens = [len(dt) for dt in doc_tokens]
    avgdl = (sum(doc_lens) / n_docs) if n_docs > 0 else 1.0
    avgdl = max(avgdl, 1.0)

    df: Counter[str] = Counter()
    tfs: list[Counter[str]] = []
    for dt in doc_tokens:
        tf = Counter(dt)
        tfs.append(tf)
        for term in tf:
            df[term] += 1

    scores: list[float] = []
    for idx, tf in enumerate(tfs):
        dl = doc_lens[idx]
        score = 0.0
        for term in q_tokens:
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            doc_freq = df.get(term, 0)
            idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / avgdl))
            score += idf * (freq * (k1 + 1.0)) / denom
        scores.append(score)
    return scores


def _extract_keyword_title(text: str, default_idx: int) -> str:
    """Builds a concise human-readable title from the chapter's most salient keywords."""
    tokens = [t for t in tokenize(text, drop_stopwords=True) if len(t) >= 3 and not t.isdigit()]
    if not tokens:
        return f"Section {default_idx}"
    counts = Counter(tokens)
    top_words = [word.capitalize() for word, _ in counts.most_common(3)]
    return " & ".join(top_words[:2]) if len(top_words) >= 2 else top_words[0]


def generate_smart_chapter_title(text: str, default_idx: int) -> str:
    """Generates a clean chapter title using domain cues with keyword extraction fallback."""
    lower = (text or "").lower()

    if default_idx == 1 and any(k in lower for k in ("welcome", "today", "intro", "overview")):
        return "Introduction & Problem Setup"

    keyword_titles: list[tuple[tuple[str, ...], str]] = [
        (("space complexity", "o(h)"), "Space Complexity Analysis"),
        (("time complexity", "o(n)"), "Time Complexity Analysis"),
        (("c++", "std::stack"), "C++ Code Walkthrough"),
        (("java", "arraylist"), "Java Code Implementation"),
        (("dry run", "sample tree", "trace"), "Worked Example & Dry Run"),
        (("push the right child first", "push right"), "The LIFO Child Push Rule"),
        (("recursion", "call stack"), "Recursion vs Explicit Stack"),
        (("preorder",), "Preorder Traversal Logic"),
        (("inorder",), "Inorder Traversal Logic"),
        (("postorder",), "Postorder Traversal Logic"),
        (("binary search",), "Binary Search Partitioning"),
        (("dynamic programming", "memoization"), "Dynamic Programming & Memoization"),
        (("graph", "bfs", "dfs"), "Graph Traversal & Adjacency"),
        (("gradient descent", "update rule"), "Gradient Descent Optimization"),
        (("cost function", "squared error", "loss"), "Cost Function & Error Landscape"),
        (("learning rate", "step size"), "Learning Rate & Step Size"),
        (("backpropagation", "partial derivative"), "Backpropagation & Derivatives"),
        (("stochastic", "mini-batch", "sgd"), "Batch vs Stochastic GD"),
        (("transformer", "attention"), "Attention Mechanism"),
        (("tokenization", "tokens"), "Tokenization & Vocabulary"),
        (("fine-tuning", "pre-training"), "Pre-training & Fine-Tuning"),
        (("eigenvalue", "eigenvector"), "Eigenvalues & Eigenvectors"),
        (("matrix", "linear equation"), "Matrices & Linear Systems"),
    ]
    for triggers, title in keyword_titles:
        if any(t in lower for t in triggers):
            return title

    return _extract_keyword_title(text, default_idx)


def _seg_start(seg: dict[str, Any]) -> float:
    if "start_sec" in seg:
        return float(seg["start_sec"])
    return float(seg.get("start", 0.0))


def _seg_end(seg: dict[str, Any]) -> float:
    if "end_sec" in seg:
        return float(seg["end_sec"])
    return _seg_start(seg) + float(seg.get("duration", 0.0))


def _seg_time_str(seg: dict[str, Any]) -> str:
    return seg.get("time_str") or _format_ts(_seg_start(seg))


def detect_topic_chapters(
    segments: list[dict[str, Any]],
    alpha: float = 0.5,
    distance_threshold: float | None = None,
    max_chunks_per_chapter: int = 4,
) -> list[dict[str, Any]]:
    """Adaptive unsupervised change-point detection over consecutive segment vectors.

    Computes consecutive cosine distances D(t, t+1) = 1 - cos(v_t, v_{t+1}) and marks a
    chapter boundary when D(t, t+1) > mu_D + alpha * sigma_D (clamped to [0.35, 0.90]),
    or when an explicit distance_threshold override is provided.
    """
    if not segments:
        return []

    if len(segments) <= 2:
        start_sec = _seg_start(segments[0])
        end_sec = _seg_end(segments[-1])
        first_text = segments[0].get("text", "")
        summary = (first_text[:140] + "...") if len(first_text) > 140 else first_text
        return [
            {
                "chapter_id": "chap_01",
                "title": generate_smart_chapter_title(first_text, 1) if first_text else "Full Lecture Overview",
                "start_sec": round(start_sec, 2),
                "end_sec": round(end_sec, 2),
                "time_str": _seg_time_str(segments[0]),
                "summary": summary,
            }
        ]

    vectors = [tokenize_and_vectorize(s.get("text", "")) for s in segments]
    distances = [
        1.0 - cosine_similarity(vectors[i], vectors[i + 1])
        for i in range(len(segments) - 1)
    ]

    if distance_threshold is not None:
        cutoff = distance_threshold
    else:
        mu = sum(distances) / len(distances)
        var = sum((d - mu) ** 2 for d in distances) / len(distances)
        sigma = math.sqrt(var)
        cutoff = max(0.35, min(0.90, mu + alpha * sigma))

    chapters: list[dict[str, Any]] = []
    chap_start = 0
    chap_num = 1

    def _emit(start_idx: int, end_idx: int, num: int) -> dict[str, Any]:
        chap_text = " ".join(segments[k].get("text", "").strip() for k in range(start_idx, end_idx + 1)).strip()
        summary = (chap_text[:160] + "...") if len(chap_text) > 160 else chap_text
        return {
            "chapter_id": f"chap_{num:02d}",
            "title": generate_smart_chapter_title(chap_text, num),
            "start_sec": round(_seg_start(segments[start_idx]), 2),
            "end_sec": round(_seg_end(segments[end_idx]), 2),
            "time_str": _seg_time_str(segments[start_idx]),
            "summary": summary,
        }

    for i, dist in enumerate(distances):
        span = i - chap_start + 1
        if (dist > cutoff and span >= 2) or span >= max_chunks_per_chapter:
            chapters.append(_emit(chap_start, i, chap_num))
            chap_num += 1
            chap_start = i + 1

    if chap_start < len(segments):
        chapters.append(_emit(chap_start, len(segments) - 1, chap_num))

    return chapters
