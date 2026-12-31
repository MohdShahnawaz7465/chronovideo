"""ChronoVideo — Hybrid RAG Synthesis, Study Notes, Quiz & Flashcards Engine.

Uses Gemini (via HTTPS requests) or Groq when configured, validates
structured JSON with Pydantic, and falls back honestly to lecture-grounded extractive
templates when API keys are absent or unavailable.
"""

import json
import logging
import os
import re
from typing import Any

import requests
from pydantic import BaseModel, Field, ValidationError

from ..config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GROQ_API_KEY,
    GROQ_TRANSLATION_MODEL,
    is_configured_key,
)
from .embeddings import get_configured_retrieval_method
from .vector_db import vector_store

logger = logging.getLogger("chronovideo.rag")

try:
    from groq import Groq
except ImportError:  # pragma: no cover
    Groq = None


class NoteSectionModel(BaseModel):
    heading: str
    box: str = ""
    time_str: str = "00:00"
    start: float = 0.0
    points: list[str] = Field(default_factory=list)


class StudyNotesModel(BaseModel):
    summary: str
    sections: list[NoteSectionModel]
    code_snippet: str = ""
    complexity: str = ""


class QuizItemModel(BaseModel):
    id: int = 1
    question: str
    options: list[str] = Field(min_length=2, max_length=6)
    correct_index: int = 0
    explanation: str = ""
    review_time_str: str = "00:00"
    review_sec: float = 0.0


class QuizPayloadModel(BaseModel):
    quiz: list[QuizItemModel]


class FlashcardModel(BaseModel):
    id: int = 1
    front: str
    back: str
    category: str = "Core Concept"
    time_str: str = "00:00"
    seconds: float = 0.0


class FlashcardsPayloadModel(BaseModel):
    flashcards: list[FlashcardModel]


def call_gemini_api(prompt: str, timeout_sec: int = 10, json_mode: bool = False) -> str:
    """Calls Gemini REST API directly via requests with the key in an HTTP header."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip() or GEMINI_API_KEY
    if not is_configured_key(api_key):
        return ""

    model = os.getenv("GEMINI_MODEL", GEMINI_MODEL)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    gen_config: dict[str, Any] = {"temperature": 0.2, "maxOutputTokens": 1536}
    if json_mode:
        gen_config["responseMimeType"] = "application/json"

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": gen_config,
    }
    try:
        resp = requests.post(
            url,
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            json=payload,
            timeout=timeout_sec,
        )
        if resp.status_code != 200:
            logger.warning("Gemini API returned HTTP %s", resp.status_code)
            return ""
        data = resp.json()
        candidates = data.get("candidates") or []
        if candidates:
            parts = candidates[0].get("content", {}).get("parts") or []
            if parts:
                return str(parts[0].get("text", "")).strip()
    except (requests.RequestException, ValueError, KeyError) as exc:
        logger.warning("Gemini API call failed: %s", exc)
    return ""


def call_groq_chat(prompt: str, timeout_sec: int = 15, json_mode: bool = False) -> str:
    """Optional Groq chat completion fallback when Gemini is not configured."""
    api_key = os.getenv("GROQ_API_KEY", "").strip() or GROQ_API_KEY
    if not is_configured_key(api_key) or Groq is None:
        return ""

    model = os.getenv("GROQ_TRANSLATION_MODEL", GROQ_TRANSLATION_MODEL)
    try:
        client = Groq(api_key=api_key, timeout=float(timeout_sec))
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions.create(**kwargs)
        return (resp.choices[0].message.content or "").strip()
    except Exception as exc:
        logger.warning("Groq chat call failed: %s", exc)
        return ""


def _call_llm(prompt: str, timeout_sec: int = 12, json_mode: bool = False) -> tuple[str, str | None]:
    """Tries Gemini first, then Groq. Returns (text, provider_name)."""
    text = call_gemini_api(prompt, timeout_sec=timeout_sec, json_mode=json_mode)
    if text:
        return text, "gemini"
    text = call_groq_chat(prompt, timeout_sec=timeout_sec, json_mode=json_mode)
    if text:
        return text, "groq"
    return "", None


def _strip_code_fence(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def synthesize_temporal_answer(video_id: str, query: str) -> dict[str, Any]:
    """2-stage hybrid RAG: retrieves top chunks via semantic/hashed dense + BM25, then synthesizes."""
    top_chunks = vector_store.search_similar_moments(video_id, query, top_k=3)
    if not top_chunks:
        return {
            "query": query,
            "answer": "No relevant moments could be found matching this query in the indexed video.",
            "primary_timestamp": "00:00",
            "primary_seconds": 0.0,
            "citations": [],
            "source": "empty",
            "is_fallback": True,
            "retrieval_method": get_configured_retrieval_method(),
        }

    retrieval_method = top_chunks[0].get("retrieval_method", "hybrid_hash384_bm25")

    best_chunk = top_chunks[0]
    best_time = best_chunk.get("time_str", "00:00")
    best_sec = best_chunk.get("start_sec", 0.0)
    context_str = "\n".join(f"[{c['time_str']}] {c['text']}" for c in top_chunks)

    prompt = (
        "You are a software engineer explaining a lecture clearly and concisely (2-3 sentences).\n"
        "Avoid filler like 'Based on the provided transcript' or 'As an AI'.\n"
        "Cite timestamps in square brackets like [MM:SS] naturally.\n\n"
        f"Transcript context:\n{context_str}\n\nUser question:\n{query}\n"
    )

    llm_output, provider = _call_llm(prompt, timeout_sec=8, json_mode=False)
    is_fallback = not llm_output or len(llm_output.strip()) < 10
    if is_fallback:
        answer = f"{best_chunk['text']}\n\n*Covered around [{best_time}] in the lecture (extractive fallback).*"
        source = "extractive_fallback"
    else:
        answer = llm_output.strip()
        source = f"{provider}_rag"

    citations = [
        {
            "timestamp": c["time_str"],
            "seconds": c["start_sec"],
            "text": c["text"][:140] + ("..." if len(c["text"]) > 140 else ""),
            "similarity": c.get("similarity", 0.0),
        }
        for c in top_chunks
    ]

    return {
        "query": query,
        "answer": answer,
        "primary_timestamp": best_time,
        "primary_seconds": best_sec,
        "citations": citations,
        "source": source,
        "is_fallback": is_fallback,
        "retrieval_method": retrieval_method,
    }


_BULLET_CLEAN_RE = re.compile(r"^(?:[•·●▪▸\-*]+|\u21b3|->|→)\s*")
_TS_ONLY_RE = re.compile(r"^\s*\[?\d{1,2}:\d{2}(?::\d{2})?(?:\s*[-–—]\s*\d{1,2}:\d{2}(?::\d{2})?)?\]?\s*$")


def _clean_point_text(text: str) -> tuple[str, bool]:
    raw = str(text or "").strip()
    is_sub = raw.startswith(("↳", "->", "→"))
    cleaned = _BULLET_CLEAN_RE.sub("", raw).strip()
    cleaned = _BULLET_CLEAN_RE.sub("", cleaned).strip()
    return cleaned, is_sub


def sections_to_markdown(
    title: str,
    summary: str,
    sections: list[dict[str, Any]],
    code_snippet: str = "",
    complexity: str = "",
) -> str:
    """Converts structured notebook sections into GitHub-flavored Markdown."""
    md = [f"# {title}\n", f"> {summary}\n", "\n---\n"]
    for s in sections:
        md.append(f"### {s.get('heading', '')} `[{s.get('time_str', '00:00')}]`\n")
        box = str(s.get("box", "")).strip()
        if box and not _TS_ONLY_RE.match(box):
            md.append(f"> **KEY RULE:** {box}\n")
        for p in s.get("points", []):
            cleaned, is_sub = _clean_point_text(p)
            if not cleaned:
                continue
            if is_sub:
                md.append(f"  - {cleaned}")
            else:
                md.append(f"- {cleaned}")
        md.append("")
    if code_snippet:
        md.append("---\n## Code Implementation\n")
        md.append(f"```\n{code_snippet}\n```\n")
    if complexity:
        md.append("## Complexity Analysis\n")
        md.append(f"{complexity}\n")
    return "\n".join(md)


def _extract_sentences(text: str, max_items: int = 4) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip()) if len(p.strip()) >= 15]
    if not parts and text.strip():
        return [text.strip()]
    cleaned: list[str] = []
    for p in parts[:max_items]:
        c, _ = _clean_point_text(p)
        if c:
            cleaned.append(c)
    return cleaned


def _build_extractive_notes(
    title: str,
    segments: list[dict[str, Any]],
    chapters: list[dict[str, Any]],
    style: str,
) -> dict[str, Any]:
    """Builds grounded notes directly from actual lecture transcript segments & chapters."""
    sections: list[dict[str, Any]] = []
    chap_list = chapters or []
    seg_list = segments or []

    max_sections = 3 if style == "short" else 6
    max_points = 3 if style == "short" else (6 if style == "asis" else 5)

    if chap_list:
        for chap in chap_list[:max_sections]:
            c_start = float(chap.get("start_sec", 0.0))
            c_end = float(chap.get("end_sec", c_start + 9999.0))
            matching = [
                s for s in seg_list if c_start - 0.1 <= float(s.get("start_sec", 0.0)) <= c_end + 0.1
            ]
            combined_text = " ".join(s.get("text", "") for s in matching).strip()
            sentences = _extract_sentences(combined_text or chap.get("summary", ""), max_items=max_points)
            box_line = ""
            for cand in sentences:
                if not _TS_ONLY_RE.match(cand):
                    box_line = cand[:160]
                    break
            sections.append(
                {
                    "heading": chap.get("title", "Lecture Section"),
                    "box": box_line,
                    "start": c_start,
                    "time_str": chap.get("time_str", "00:00"),
                    "points": sentences or [f"Topic introduced at {chap.get('time_str', '00:00')}."],
                }
            )
    elif seg_list:
        for seg in seg_list[:max_sections]:
            sentences = _extract_sentences(seg.get("text", ""), max_items=max_points)
            sections.append(
                {
                    "heading": f"Segment at {seg.get('time_str', '00:00')}",
                    "box": (sentences[0][:160] if sentences else ""),
                    "start": float(seg.get("start_sec", 0.0)),
                    "time_str": seg.get("time_str", "00:00"),
                    "points": sentences,
                }
            )

    summary = (
        f"Extractive study notes for {title} built directly from indexed transcript segments "
        "(configure GEMINI_API_KEY or GROQ_API_KEY for AI-synthesized notes)."
    )
    return {
        "title": title,
        "summary": summary,
        "style": style,
        "sections": sections,
        "code_snippet": "",
        "complexity": "",
        "markdown": sections_to_markdown(title, summary, sections),
        "source": "extractive_fallback",
        "is_fallback": True,
    }


def generate_lecture_study_notes(
    video_id: str,
    title: str,
    segments: list[dict[str, Any]],
    chapters: list[dict[str, Any]],
    style: str = "detailed",
) -> dict[str, Any]:
    """Generates structured study notes via LLM when available, else extracts from transcript."""
    context_lines = [f"[{s.get('time_str', '00:00')}] {s.get('text', '')}" for s in (segments or [])[:25]]
    if context_lines:
        style_guide = {
            "short": "concise 1-page exam revision cheat sheet (3 sections, 3 bullets each)",
            "asis": "close step-by-step walkthrough following the instructor's exact sequence",
            "detailed": "comprehensive study notebook with clear callout rules and worked bullet points",
        }.get(style, "comprehensive study notebook")

        prompt = (
            f"Create {style_guide} for the lecture '{title}'.\n"
            "Return ONLY valid JSON matching:\n"
            '{"summary": str, "sections": [{"heading": str, "box": str, "time_str": "MM:SS", '
            '"start": float, "points": [str]}], "code_snippet": str, "complexity": str}\n\n'
            "Use ONLY facts grounded in the transcript below:\n"
            + "\n".join(context_lines)
        )
        raw, provider = _call_llm(prompt, timeout_sec=18, json_mode=True)
        if raw:
            try:
                parsed = StudyNotesModel.model_validate_json(_strip_code_fence(raw))
                sections_dicts = [s.model_dump() for s in parsed.sections]
                md = sections_to_markdown(
                    title, parsed.summary, sections_dicts, parsed.code_snippet, parsed.complexity
                )
                return {
                    "title": title,
                    "summary": parsed.summary,
                    "style": style,
                    "sections": sections_dicts,
                    "code_snippet": parsed.code_snippet,
                    "complexity": parsed.complexity,
                    "markdown": md,
                    "source": f"{provider}_llm",
                    "is_fallback": False,
                }
            except (ValidationError, json.JSONDecodeError) as exc:
                logger.warning("LLM notes JSON validation failed (%s); falling back to extractive notes.", exc)

    return _build_extractive_notes(title, segments, chapters, style)


def generate_lecture_quiz_with_meta(
    video_id: str,
    title: str,
    segments: list[dict[str, Any]],
    chapters: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str, bool]:
    """Generates quiz questions along with (source, is_fallback) metadata."""
    context_lines = [f"[{s.get('time_str', '00:00')}] {s.get('text', '')}" for s in (segments or [])[:20]]
    if context_lines:
        prompt = (
            f"Write 4 technical multiple-choice questions for '{title}' strictly from the transcript.\n"
            "Return ONLY valid JSON: "
            '{"quiz": [{"id": 1, "question": str, "options": [str, str, str, str], '
            '"correct_index": 0, "explanation": str, "review_time_str": "MM:SS", "review_sec": 0}]}\n\n'
            + "\n".join(context_lines)
        )
        raw, provider = _call_llm(prompt, timeout_sec=15, json_mode=True)
        if raw:
            try:
                parsed = QuizPayloadModel.model_validate_json(_strip_code_fence(raw))
                if parsed.quiz:
                    items = []
                    for q in parsed.quiz:
                        d = q.model_dump()
                        max_idx = max(0, len(d["options"]) - 1)
                        d["correct_index"] = max(0, min(int(d["correct_index"]), max_idx))
                        items.append(d)
                    return items, f"{provider}_llm", False
            except (ValidationError, json.JSONDecodeError) as exc:
                logger.warning("LLM quiz JSON validation failed (%s); using extractive fallback.", exc)

    # Honest lecture-grounded fallback (never serves a Binary Tree quiz for an unrelated topic!)
    items = []
    source_chaps = chapters or []
    for idx, chap in enumerate(source_chaps[:4], 1):
        chap_title = chap.get("title", f"Section {idx}")
        summary = chap.get("summary", "").strip() or f"Concept covered around {chap.get('time_str', '00:00')}."
        distractors = [c.get("title", f"Other section {j}") for j, c in enumerate(source_chaps, 1) if j != idx][:3]
        while len(distractors) < 3:
            distractors.append("Topic not covered in this lecture segment")
        items.append(
            {
                "id": idx,
                "question": f"Which lecture section covers the following excerpt: \"{summary[:100]}\"?",
                "options": [chap_title, *distractors[:3]],
                "correct_index": 0,
                "explanation": f"This excerpt appears in '{chap_title}' starting at [{chap.get('time_str', '00:00')}].",
                "review_time_str": chap.get("time_str", "00:00"),
                "review_sec": float(chap.get("start_sec", 0.0)),
            }
        )
    return items, "extractive_fallback", True


def generate_lecture_quiz(
    video_id: str,
    title: str,
    segments: list[dict[str, Any]],
    chapters: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Generates interactive multiple-choice quiz questions grounded in the lecture."""
    items, _, _ = generate_lecture_quiz_with_meta(video_id, title, segments, chapters)
    return items


def generate_lecture_flashcards_with_meta(
    video_id: str,
    title: str,
    segments: list[dict[str, Any]],
    chapters: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str, bool]:
    """Generates flashcards along with (source, is_fallback) metadata."""
    context_lines = [f"[{s.get('time_str', '00:00')}] {s.get('text', '')}" for s in (segments or [])[:20]]
    if context_lines:
        prompt = (
            f"Write 4 concise study flashcards for '{title}' strictly from the transcript.\n"
            "Return ONLY valid JSON: "
            '{"flashcards": [{"id": 1, "front": str, "back": str, "category": str, '
            '"time_str": "MM:SS", "seconds": 0}]}\n\n'
            + "\n".join(context_lines)
        )
        raw, provider = _call_llm(prompt, timeout_sec=15, json_mode=True)
        if raw:
            try:
                parsed = FlashcardsPayloadModel.model_validate_json(_strip_code_fence(raw))
                if parsed.flashcards:
                    return [c.model_dump() for c in parsed.flashcards], f"{provider}_llm", False
            except (ValidationError, json.JSONDecodeError) as exc:
                logger.warning("LLM flashcards JSON validation failed (%s); using extractive fallback.", exc)

    cards: list[dict[str, Any]] = []
    for idx, chap in enumerate((chapters or [])[:5], 1):
        cards.append(
            {
                "id": idx,
                "front": chap.get("title", f"Concept {idx}"),
                "back": chap.get("summary", "").strip() or f"Review segment at {chap.get('time_str', '00:00')}.",
                "category": "Chapter Concept",
                "time_str": chap.get("time_str", "00:00"),
                "seconds": float(chap.get("start_sec", 0.0)),
            }
        )
    return cards, "extractive_fallback", True


def generate_lecture_flashcards(
    video_id: str,
    title: str,
    segments: list[dict[str, Any]],
    chapters: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Generates concept flashcards grounded in the indexed lecture."""
    cards, _, _ = generate_lecture_flashcards_with_meta(video_id, title, segments, chapters)
    return cards


def generate_video_suggestions(
    metadata: dict[str, Any],
    chapters: list[dict[str, Any]],
    segments: list[dict[str, Any]],
) -> list[str]:
    """Generates video-specific autocomplete search queries from title, chapters, and concepts."""
    title = metadata.get("title", "")
    suggestions: list[str] = []
    lower_title = title.lower()

    if any(k in lower_title for k in ("preorder", "binary tree", "traversal")):
        suggestions.extend(
            [
                "What is iterative preorder traversal?",
                "Why push the right child before the left child?",
                "How does a stack mimic the recursive call stack?",
                "What is the time complexity of preorder traversal?",
                "What is the space complexity with a stack?",
            ]
        )
    elif any(k in lower_title for k in ("gradient descent", "neural network")):
        suggestions.extend(
            [
                "What is gradient descent?",
                "What is the cost function?",
                "What is the learning rate?",
                "Why move in the negative gradient direction?",
            ]
        )
    elif any(k in lower_title for k in ("large language model", "llm", "gpt")):
        suggestions.extend(
            [
                "What is tokenization?",
                "What is pre-training vs fine-tuning?",
                "Where are hallucinations explained?",
            ]
        )
    elif any(k in lower_title for k in ("linear equation", "vector space", "matrix")):
        suggestions.extend(
            [
                "What is the row picture vs column picture?",
                "What are eigenvalues and eigenvectors?",
                "How to solve systems of linear equations?",
            ]
        )
    else:
        clean_topic = re.sub(r"^(?:L\d+[.\s:]*|Lecture\s*\d+[.\s:]*)", "", title, flags=re.I).split("|")[0].strip()
        if clean_topic:
            suggestions.extend(
                [
                    f"What is {clean_topic}?",
                    f"How does {clean_topic} work?",
                    f"Key concepts in {clean_topic}",
                ]
            )

    for chap in chapters or []:
        chap_title = chap.get("title", "").strip()
        if chap_title and len(chap_title) > 3 and not chap_title.startswith("Section "):
            clean_chap = re.sub(r"^(?:\d+[.\s:]*)", "", chap_title).strip()
            suggestions.append(f"Where is {clean_chap} explained?")
            suggestions.append(clean_chap)

    seen: set[str] = set()
    deduped: list[str] = []
    for s in suggestions:
        key = s.lower().strip(" ?.")
        if key and key not in seen:
            seen.add(key)
            deduped.append(s)
    return deduped[:40]
