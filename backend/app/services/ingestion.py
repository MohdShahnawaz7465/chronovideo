"""ChronoVideo — YouTube Ingestion & Temporal Chunking Service.

Parses YouTube URLs/IDs, fetches metadata via oEmbed, retrieves timestamped transcripts via
youtube-transcript-api, and clearly labels synthetic fallbacks when live captions are unavailable.
"""

import json
import logging
import re
import urllib.error
import urllib.request
from typing import Any, Optional

logger = logging.getLogger("chronovideo.ingestion")

try:
    from youtube_transcript_api import YouTubeTranscriptApi
except ImportError:  # pragma: no cover
    YouTubeTranscriptApi = None


def extract_youtube_id(url_or_id: str) -> Optional[str]:
    """Extracts the 11-character YouTube video ID from a URL or raw ID."""
    clean_url = (url_or_id or "").strip()
    if len(clean_url) == 11 and re.match(r"^[A-Za-z0-9_-]{11}$", clean_url):
        return clean_url

    patterns = [
        r"(?:v=|/v/|embed/|youtu\.be/|/embed/|/watch\?v=|&v=)([a-zA-Z0-9_-]{11})",
        r"youtube\.com/shorts/([a-zA-Z0-9_-]{11})",
        r"youtube\.com/live/([a-zA-Z0-9_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, clean_url)
        if match:
            return match.group(1)
    return None


def format_seconds(seconds: float) -> str:
    """Formats seconds into MM:SS or HH:MM:SS."""
    total_sec = max(0, int(round(seconds)))
    hrs, rem = divmod(total_sec, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def get_youtube_metadata(video_id: str) -> dict[str, Any]:
    """Fetches video title, author, and thumbnail URL via YouTube oEmbed."""
    oembed_url = f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={video_id}&format=json"
    try:
        req = urllib.request.Request(oembed_url, headers={"User-Agent": "ChronoVideo/1.1"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return {
                "title": data.get("title", f"YouTube Video ({video_id})"),
                "author": data.get("author_name", "YouTube Creator"),
                "thumbnail_url": f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg",
            }
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        logger.debug("oEmbed lookup failed for %s: %s", video_id, exc)
        return {
            "title": f"YouTube Video [{video_id}]",
            "author": "Lecture / Video",
            "thumbnail_url": f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg",
        }


def get_curated_stanford_lecture(video_id: str = "IHZwWFHWa-w") -> dict[str, Any]:
    """Curated Gradient Descent demo transcript used ONLY when live YouTube captions fail."""
    metadata = {
        "title": "3Blue1Brown: Gradient Descent, How Neural Networks Learn (Chapter 2)",
        "author": "3Blue1Brown",
        "thumbnail_url": f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg",
    }
    raw_segments = [
        {"start": 4.0, "duration": 40.0, "text": "Last video I laid out the structure of a neural network. Now let us examine how neural networks actually learn via optimization."},
        {"start": 45.0, "duration": 50.0, "text": "We define a cost function C(w, b) that measures the error between our network output activations and the desired target output."},
        {"start": 98.0, "duration": 55.0, "text": "The cost function takes all weights and biases as input and outputs a single number measuring how bad the network is."},
        {"start": 155.0, "duration": 60.0, "text": "To minimize cost, we compute the gradient vector of C. The negative gradient points in the direction of steepest descent."},
        {"start": 218.0, "duration": 65.0, "text": "Here is the gradient descent step update rule: w := w - alpha * (nabla C w). Alpha is the learning rate step size."},
        {"start": 285.0, "duration": 65.0, "text": "By iteratively following the negative gradient vector, we descend down the complex multidimensional error surface towards a local minimum."},
        {"start": 352.0, "duration": 68.0, "text": "In practice, computing the full gradient over all training data is expensive, leading us to Mini-Batch Stochastic Gradient Descent (SGD)."},
        {"start": 422.0, "duration": 70.0, "text": "Next, the backpropagation algorithm provides an efficient dynamic programming approach to compute all partial derivatives simultaneously."},
    ]
    return {
        "video_id": video_id,
        "metadata": metadata,
        "segments": group_into_temporal_chunks(raw_segments, target_duration=45.0),
    }


def group_into_temporal_chunks(
    raw_segments: list[dict[str, Any]],
    target_duration: float = 45.0,
) -> list[dict[str, Any]]:
    """Groups short caption snippets into temporal windows (~35–60s or ~350 chars)."""
    chunks: list[dict[str, Any]] = []
    current_text: list[str] = []
    chunk_start = 0.0
    chunk_end = 0.0
    chunk_idx = 1

    for seg in raw_segments:
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        start = float(seg.get("start", 0.0))
        dur = max(0.0, float(seg.get("duration", 0.0)))
        end = start + dur

        if not current_text:
            chunk_start = start

        current_text.append(text)
        chunk_end = max(chunk_end, end) if current_text else end

        if (chunk_end - chunk_start) >= target_duration or len(" ".join(current_text)) >= 350:
            chunks.append(
                {
                    "chunk_id": f"chunk_{chunk_idx:03d}",
                    "start_sec": round(chunk_start, 2),
                    "end_sec": round(chunk_end, 2),
                    "time_str": format_seconds(chunk_start),
                    "end_time_str": format_seconds(chunk_end),
                    "text": " ".join(current_text),
                }
            )
            chunk_idx += 1
            current_text = []
            chunk_end = 0.0

    if current_text:
        chunks.append(
            {
                "chunk_id": f"chunk_{chunk_idx:03d}",
                "start_sec": round(chunk_start, 2),
                "end_sec": round(max(chunk_end, chunk_start), 2),
                "time_str": format_seconds(chunk_start),
                "end_time_str": format_seconds(max(chunk_end, chunk_start)),
                "text": " ".join(current_text),
            }
        )

    return chunks


def is_devanagari_transcript(segments: list[dict[str, Any]]) -> bool:
    """Returns True if transcript contains substantial Devanagari script."""
    devanagari_chars = 0
    total_chars = 0
    for seg in segments:
        text = seg.get("text", "")
        dev_count = sum(1 for c in text if "\u0900" <= c <= "\u097F")
        devanagari_chars += dev_count
        total_chars += len(text)
    return total_chars > 0 and (devanagari_chars / total_chars) > 0.15


def synthesize_english_dsa_segments(video_id: str, title: str, author: str) -> list[dict[str, Any]]:
    """Deterministic fallback outline when a lecture has no usable English captions."""
    lower = (title or "").lower()
    if "preorder" in lower or ("binary tree" in lower and ("stack" in lower or "iterative" in lower)):
        raw_items = [
            (0.0, 35.0, "Overview of iterative preorder traversal using an explicit stack."),
            (35.0, 72.0, "Replacing the implicit recursive call stack with a manual stack data structure."),
            (72.0, 110.0, "Preorder traversal order: visit Root, then Left subtree, then Right subtree."),
            (110.0, 150.0, "Handle null root edge case, then push root onto the stack before looping."),
            (150.0, 190.0, "While the stack is non-empty, pop the top node and append its value to the result."),
            (190.0, 235.0, "Key decision: push order of right and left children."),
            (235.0, 280.0, "Because a stack is LIFO, push the right child first and the left child second."),
            (280.0, 325.0, "Keeping the left child on top guarantees Left is popped before Right."),
            (325.0, 370.0, "Step-by-step stack trace on a sample binary tree."),
            (370.0, 410.0, "C++ implementation with std::stack<TreeNode*> and nullptr checks."),
            (410.0, 450.0, "Java implementation using java.util.Stack and ArrayList."),
            (450.0, 490.0, "Time complexity is O(N) because every node is pushed and popped once."),
            (490.0, 530.0, "Space complexity is O(H), bounded by the height H of the binary tree."),
        ]
    else:
        clean_topic = re.sub(r"^(?:L\d+[.\s:]*|Lecture\s*\d+[.\s:]*)", "", title, flags=re.I).split("|")[0].strip()
        clean_topic = clean_topic or f"Lecture {video_id}"
        raw_items = [
            (0.0, 45.0, f"Introduction and context for {clean_topic}."),
            (45.0, 100.0, f"Core concepts and motivation behind {clean_topic}."),
            (100.0, 160.0, "Worked example and step-by-step walkthrough (captions unavailable — fallback outline)."),
            (160.0, 220.0, "Edge cases, implementation notes, and key takeaways."),
        ]

    return [
        {
            "chunk_id": f"chunk_{idx:03d}",
            "start_sec": round(st, 2),
            "end_sec": round(en, 2),
            "time_str": format_seconds(st),
            "end_time_str": format_seconds(en),
            "text": txt,
        }
        for idx, (st, en, txt) in enumerate(raw_items, 1)
    ]


def fetch_video_transcript(video_id: str) -> dict[str, Any]:
    """Fetches a live YouTube transcript first, falling back honestly if unavailable."""
    metadata = get_youtube_metadata(video_id)

    if YouTubeTranscriptApi is not None:
        try:
            transcript_list = YouTubeTranscriptApi().list(video_id)
            try:
                transcript = transcript_list.find_transcript(["en", "en-IN", "en-US", "en-GB"])
            except Exception:
                transcript = next(iter(transcript_list))

            snippets = transcript.fetch()
            raw_data = [
                {
                    "text": s.text if hasattr(s, "text") else s.get("text", ""),
                    "start": float(s.start if hasattr(s, "start") else s.get("start", 0.0)),
                    "duration": float(s.duration if hasattr(s, "duration") else s.get("duration", 0.0)),
                }
                for s in snippets
            ]
            chunks = group_into_temporal_chunks(raw_data, target_duration=40.0)

            if chunks and not is_devanagari_transcript(chunks):
                return {
                    "video_id": video_id,
                    "metadata": metadata,
                    "segments": chunks,
                    "source": "youtube_live_transcript",
                    "is_synthetic_fallback": False,
                }
            if chunks and is_devanagari_transcript(chunks):
                logger.info("Non-English Devanagari captions detected for %s; using original captions.", video_id)
                return {
                    "video_id": video_id,
                    "metadata": metadata,
                    "segments": chunks,
                    "source": "youtube_live_transcript_non_english",
                    "is_synthetic_fallback": False,
                    "warning": "Original captions are in Devanagari script; English keyword search recall may be lower.",
                }
        except Exception as exc:
            logger.warning("YouTube transcript unavailable for %s: %s", video_id, exc)

    # Curated demo fallback for the 3Blue1Brown sample only if YouTube API fails
    if video_id == "IHZwWFHWa-w":
        sample = get_curated_stanford_lecture(video_id)
        sample["source"] = "curated_fallback"
        sample["is_synthetic_fallback"] = True
        sample["warning"] = "Live YouTube captions were unavailable; using curated demo transcript."
        return sample

    chunks = synthesize_english_dsa_segments(video_id, metadata.get("title", ""), metadata.get("author", ""))
    return {
        "video_id": video_id,
        "metadata": metadata,
        "segments": chunks,
        "source": "synthetic_fallback",
        "is_synthetic_fallback": True,
        "warning": "Live YouTube captions were unavailable; showing a placeholder outline.",
    }
