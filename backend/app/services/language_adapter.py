"""ChronoVideo — Multi-Language Notes & Concept Adapter.

Translates technical lecture study notes into Hinglish, Hindi, Spanish, French, German,
Japanese, Bengali, Tamil, and Telugu via Groq while validating the returned JSON schema
with Pydantic and keeping code, formulas, and timestamps intact.
"""

import json
import logging
import os
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ..config import (
    CACHE_MAX_SIZE,
    CACHE_TTL_SECONDS,
    GROQ_TRANSLATION_MODEL,
)
from .cache import TTLCache
from .file_processor import get_groq_api_key

try:
    from groq import Groq
except ImportError:  # pragma: no cover
    Groq = None

logger = logging.getLogger("chronovideo.lang")

LANGUAGE_DESCRIPTIONS: dict[str, str] = {
    "en": "English",
    "hinglish": "Hinglish (Natural conversational Hindi written in Roman script, keeping CS terms in English)",
    "hi": "Hindi (Devanagari script, preserving technical terms, code, and formulas in Latin script)",
    "es": "Spanish (natural academic Spanish for engineering students)",
    "fr": "French (clear academic French for technical students)",
    "de": "German (precise academic German for university students)",
    "ja": "Japanese (polite technical Japanese keeping code terms in English)",
    "bn": "Bengali (clean engineering Bengali keeping formulas and code in English)",
    "ta": "Tamil (clear student-friendly Tamil keeping technical terms in English)",
    "te": "Telugu (clear student-friendly Telugu keeping technical terms in English)",
}

# Bounded thread-safe translation cache
_translation_cache: TTLCache[dict[str, Any]] = TTLCache(
    max_size=CACHE_MAX_SIZE,
    ttl_seconds=CACHE_TTL_SECONDS,
)


class TranslatedSection(BaseModel):
    heading: str = ""
    box: str = ""
    points: list[str] = Field(default_factory=list)


class TranslatedNotesPayload(BaseModel):
    summary: str = ""
    sections: list[TranslatedSection] = Field(default_factory=list)


def adapt_notes_language(
    video_id: str,
    style: str,
    notes_data: dict[str, Any],
    target_lang: str = "en",
) -> dict[str, Any]:
    """Adapts study notes into target_lang. Returns original English notes on failure."""
    lang = (target_lang or "en").lower().strip()
    if not lang or lang == "en":
        return notes_data

    cache_key = f"{video_id}_{style}_{lang}"
    cached = _translation_cache.get(cache_key)
    if cached is not None:
        return cached

    groq_key = get_groq_api_key()
    if not groq_key or Groq is None:
        logger.warning("Groq not configured for translation to '%s'; returning English notes.", lang)
        return {**notes_data, "language": "en", "translation_fallback": True}

    raw_sections = notes_data.get("sections", [])
    if not raw_sections:
        return {**notes_data, "language": "en", "translation_fallback": True}

    lang_desc = LANGUAGE_DESCRIPTIONS.get(lang, lang)
    payload_to_translate = {
        "summary": notes_data.get("summary", ""),
        "sections": [
            {
                "heading": s.get("heading", ""),
                "box": s.get("box", ""),
                "points": s.get("points", []),
            }
            for s in raw_sections
        ],
    }

    prompt = (
        f"You are a bilingual technical tutor for university students.\n"
        f"Translate and naturally adapt the following study notes JSON into {lang_desc}.\n\n"
        "STRICT REQUIREMENTS:\n"
        "1. Preserve the exact JSON keys: 'summary' and 'sections' (each with 'heading', 'box', 'points').\n"
        "2. Keep all code, syntax, variable names, math symbols (O(N), alpha, grad C, LIFO), and CS terms in English.\n"
        "3. Output ONLY a valid raw JSON object.\n\n"
        f"Input JSON:\n{json.dumps(payload_to_translate, ensure_ascii=False)}"
    )

    try:
        model = os.getenv("GROQ_TRANSLATION_MODEL", GROQ_TRANSLATION_MODEL)
        client = Groq(api_key=groq_key, timeout=18.0)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            response_format={"type": "json_object"},
        )
        content = (resp.choices[0].message.content or "").strip()
        validated = TranslatedNotesPayload.model_validate_json(content)

        merged_sections: list[dict[str, Any]] = []
        for i, original_sec in enumerate(raw_sections):
            new_sec = dict(original_sec)
            if i < len(validated.sections):
                t_sec = validated.sections[i]
                if t_sec.heading:
                    new_sec["heading"] = t_sec.heading
                if t_sec.box:
                    new_sec["box"] = t_sec.box
                if t_sec.points:
                    new_sec["points"] = t_sec.points
            merged_sections.append(new_sec)

        translated_summary = validated.summary or notes_data.get("summary", "")

        rebuilt_md = [f"# {notes_data.get('title', 'Lecture Notes')}\n"]
        if translated_summary:
            rebuilt_md.append(f"> {translated_summary}\n")
        for s in merged_sections:
            t_str = s.get("time_str", "")
            prefix = f"[{t_str}] " if t_str else ""
            rebuilt_md.append(f"## {prefix}{s.get('heading', '')}\n")
            if s.get("box"):
                rebuilt_md.append(f"> **KEY CONCEPT:** {s['box']}\n")
            for p in s.get("points", []):
                clean_p = str(p).strip().lstrip("•·-↳ ").strip()
                if clean_p:
                    rebuilt_md.append(f"- {clean_p}")
            rebuilt_md.append("")

        code_snippet = notes_data.get("code_snippet", "")
        if code_snippet:
            rebuilt_md.append(f"## Implementation Code\n```cpp\n{code_snippet}\n```\n")
        complexity = notes_data.get("complexity", "")
        if complexity:
            rebuilt_md.append(f"## Complexity Analysis\n{complexity}\n")

        final_notes = {
            **notes_data,
            "language": lang,
            "summary": translated_summary,
            "sections": merged_sections,
            "markdown": "\n".join(rebuilt_md),
            "translation_fallback": False,
        }
        _translation_cache.set(cache_key, final_notes)
        return final_notes
    except (ValidationError, json.JSONDecodeError) as exc:
        logger.warning("LLM translation returned invalid JSON for '%s': %s", lang, exc)
    except Exception as exc:
        logger.error("Error adapting notes to '%s': %s", lang, exc)

    return {**notes_data, "language": "en", "translation_fallback": True}
