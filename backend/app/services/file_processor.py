"""ChronoVideo — Local File Processor Service.

Handles local Audio (.mp3, .wav, .m4a, ...), Video (.mp4, .mkv, .webm, ...), and PDF Slide
uploads using PyMuPDF (fitz) for slides and Groq Whisper + ffmpeg for speech transcription.
"""

import logging
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any

from ..config import (
    GROQ_API_KEY,
    GROQ_WHISPER_MODEL,
    is_configured_key,
)
from ..config import UPLOAD_DIR as CONFIG_UPLOAD_DIR
from .ingestion import format_seconds, group_into_temporal_chunks
from .ml_clustering import detect_topic_chapters

logger = logging.getLogger("chronovideo.files")

try:
    import fitz  # PyMuPDF
except ImportError:  # pragma: no cover
    fitz = None

try:
    import imageio_ffmpeg
except ImportError:  # pragma: no cover
    imageio_ffmpeg = None

try:
    from groq import Groq
except ImportError:  # pragma: no cover
    Groq = None

# Export string path for router/tests (always anchored to config.UPLOAD_DIR)
UPLOAD_DIR = str(CONFIG_UPLOAD_DIR.resolve())
os.makedirs(UPLOAD_DIR, exist_ok=True)

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}
PDF_EXTENSIONS = {".pdf"}


class MediaConfigError(RuntimeError):
    """Raised when required media/PDF processing dependencies or API keys are missing."""


def get_groq_api_key() -> str:
    """Returns configured GROQ_API_KEY from environment/config (never reads foreign paths)."""
    key = os.getenv("GROQ_API_KEY", "").strip() or GROQ_API_KEY
    return key if is_configured_key(key) else ""


def get_ffmpeg_path() -> str | None:
    """Returns path to ffmpeg binary from PATH or imageio-ffmpeg."""
    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        return sys_ffmpeg
    if imageio_ffmpeg is not None:
        try:
            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as exc:
            logger.debug("imageio-ffmpeg lookup failed: %s", exc)
    return None


def process_uploaded_pdf(file_path: str, original_filename: str) -> dict[str, Any]:
    """Extracts text and consistent chapter metadata from an uploaded PDF slide deck."""
    if fitz is None:
        raise MediaConfigError("PyMuPDF (fitz) is not installed on the server.")

    raw_segments: list[dict[str, Any]] = []
    chunks: list[dict[str, Any]] = []
    chapters: list[dict[str, Any]] = []

    with fitz.open(file_path) as doc:
        total_pages = len(doc)
        if total_pages == 0:
            raise ValueError("Uploaded PDF document is empty.")

        for page_idx in range(total_pages):
            text = doc[page_idx].get_text().strip()
            page_num = page_idx + 1
            if not text:
                text = f"[Slide Page {page_num}: Diagram / Code Figure]"

            raw_segments.append(
                {"start": float(page_num), "duration": 1.0, "text": text, "page": page_num}
            )

            lines = [line.strip() for line in text.splitlines() if line.strip()]
            first_line = lines[0] if lines else f"Page {page_num}"
            if len(first_line) > 55:
                first_line = first_line[:52] + "..."

            time_label = f"p.{page_num}"
            summary = (text[:140] + "...") if len(text) > 140 else text
            chunks.append(
                {
                    "chunk_id": f"chunk_p{page_num:03d}",
                    "start_sec": float(page_num),
                    "end_sec": float(page_num),
                    "time_str": time_label,
                    "end_time_str": time_label,
                    "text": text,
                    "page": page_num,
                }
            )
            chapters.append(
                {
                    "chapter_id": f"chap_p{page_num:02d}",
                    "id": f"ch_p{page_num}",
                    "title": first_line,
                    "start_sec": float(page_num),
                    "end_sec": float(page_num),
                    "time_str": time_label,
                    "summary": summary,
                }
            )

    title = os.path.splitext(original_filename)[0].replace("_", " ").replace("-", " ").title()
    metadata = {
        "title": title,
        "author": "Lecture Slides (PDF)",
        "thumbnail_url": "",
        "duration": f"{total_pages} slides",
        "type": "pdf",
        "total_pages": total_pages,
        "filename": original_filename,
    }
    suggestions = [
        ch["title"] for ch in chapters[:8] if ch.get("title") and not ch["title"].lower().startswith("page ")
    ]

    return {
        "metadata": metadata,
        "segments": chunks,
        "raw_segments": raw_segments,
        "chapters": chapters,
        "suggestions": suggestions,
    }


def process_uploaded_media(file_path: str, original_filename: str, ext: str) -> dict[str, Any]:
    """Transcribes audio/video lectures using ffmpeg + Groq Whisper and clusters temporal chunks."""
    ffmpeg_exe = get_ffmpeg_path()
    if not ffmpeg_exe:
        raise MediaConfigError("ffmpeg is not available on the server for audio extraction.")

    groq_key = get_groq_api_key()
    if not groq_key or Groq is None:
        raise MediaConfigError("GROQ_API_KEY is not configured for Whisper transcription.")

    client = Groq(api_key=groq_key, timeout=60.0)
    temp_dir = tempfile.mkdtemp(prefix="chrono_audio_")

    try:
        converted_audio = os.path.join(temp_dir, "lecture_audio.mp3")
        cmd = [
            ffmpeg_exe,
            "-y",
            "-i",
            file_path,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "48k",
            converted_audio,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if res.returncode != 0 or not os.path.exists(converted_audio):
            raise RuntimeError(f"ffmpeg audio conversion failed: {res.stderr[:200]}")

        with open(converted_audio, "rb") as fh:
            whisper_res = client.audio.transcriptions.create(
                file=(os.path.basename(converted_audio), fh.read()),
                model=os.getenv("GROQ_WHISPER_MODEL", GROQ_WHISPER_MODEL),
                response_format="verbose_json",
            )

        raw_segments: list[dict[str, Any]] = []
        seg_list = getattr(whisper_res, "segments", None)
        if seg_list is None and isinstance(whisper_res, dict):
            seg_list = whisper_res.get("segments", [])

        if seg_list:
            for seg in seg_list:
                s_dict = seg if isinstance(seg, dict) else getattr(seg, "__dict__", {})
                start = float(s_dict.get("start", 0.0))
                end = float(s_dict.get("end", start + 3.0))
                txt = str(s_dict.get("text", "")).strip()
                if txt:
                    raw_segments.append(
                        {
                            "start": round(start, 2),
                            "duration": round(max(0.5, end - start), 2),
                            "text": txt,
                        }
                    )
        else:
            full_txt = getattr(whisper_res, "text", "") or ""
            raw_segments.append(
                {
                    "start": 0.0,
                    "duration": 60.0,
                    "text": full_txt.strip() or "Lecture audio recorded.",
                }
            )

        total_duration = raw_segments[-1]["start"] + raw_segments[-1]["duration"] if raw_segments else 60.0
        chunks = group_into_temporal_chunks(raw_segments, target_duration=40.0)
        # Pass normalized temporal chunks so chapter timestamps are populated accurately
        chapters = detect_topic_chapters(chunks)

        title = os.path.splitext(original_filename)[0].replace("_", " ").replace("-", " ").title()
        metadata = {
            "title": title,
            "author": "Local Recorded Lecture",
            "thumbnail_url": "",
            "duration": format_seconds(total_duration),
            "type": "media",
            "media_type": "video" if ext in VIDEO_EXTENSIONS else "audio",
            "filename": original_filename,
            "total_seconds": total_duration,
        }
        suggestions = [ch["title"] for ch in chapters if ch.get("title")][:8]

        return {
            "metadata": metadata,
            "segments": chunks,
            "raw_segments": raw_segments,
            "chapters": chapters,
            "suggestions": suggestions,
        }
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def generate_pdf_study_notes(
    title: str,
    raw_segments: list[dict[str, Any]],
    style: str = "detailed",
) -> dict[str, Any]:
    """Generates structured 3-mode study notes from extracted PDF slide text."""
    sections: list[dict[str, Any]] = []

    for i, seg in enumerate(raw_segments):
        page_num = seg.get("page", i + 1)
        text = str(seg.get("text", "")).strip()
        lines = [line.strip() for line in text.splitlines() if line.strip()]

        slide_title = lines[0] if lines else f"Slide Page {page_num}"
        body_lines = lines[1:] if len(lines) > 1 else lines

        box_text = ""
        points: list[str] = []
        for line in body_lines:
            if not box_text and any(
                k in line.lower() for k in ("definition", "rule", "formula", "theorem", "key", "important")
            ):
                box_text = line
            else:
                formatted = re.sub(r"\b([A-Z][a-zA-Z0-9_\-\+]{2,})\b", r"**\1**", line)
                points.append(formatted)

        if not box_text and body_lines:
            box_text = f"Key takeaway from slide {page_num}: {body_lines[0]}"
        if not points:
            points = [f"Reference slide content on page {page_num}."]

        sections.append(
            {
                "heading": slide_title,
                "box": box_text,
                "start": float(page_num),
                "time_str": f"p.{page_num}",
                "points": points[:6],
            }
        )

    if style == "short":
        summary = f"Quick 1-page revision cheat sheet extracted from {len(raw_segments)} lecture slides."
        sections = sections[:4]
        for sec in sections:
            sec["points"] = sec["points"][:3]
    elif style == "asis":
        summary = "As-presented slide sequence preserving the instructor's exact slide hierarchy."
    else:
        summary = f"Comprehensive study notes synthesizing {len(raw_segments)} lecture slides with key rules."

    md_lines = [
        f"# {title}",
        f"*{summary}*\n",
        f"**Source**: Uploaded Lecture Slides ({len(raw_segments)} pages)\n",
        "---",
        "## Core Concepts & Slide Breakdown\n",
    ]
    for sec in sections:
        md_lines.append(f"### [{sec['time_str']}] {sec['heading']}")
        if sec.get("box"):
            md_lines.append(f"> **KEY RULE**: {sec['box']}\n")
        for pt in sec.get("points", []):
            md_lines.append(f"- {pt}")
        md_lines.append("")

    return {
        "title": title,
        "summary": summary,
        "style": style,
        "sections": sections,
        "markdown": "\n".join(md_lines),
        "source": "pdf_extraction",
        "is_fallback": False,
    }
