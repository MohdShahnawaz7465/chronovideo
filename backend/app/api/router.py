"""ChronoVideo — API Router.

Exposes REST endpoints for indexing, hybrid semantic search, chapter discovery, study notes,
ruled notebook PDF export, quizzes, flashcards, and offline file uploads.
"""

import logging
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..config import (
    APP_VERSION,
    CACHE_MAX_SIZE,
    CACHE_TTL_SECONDS,
    GEMINI_API_KEY,
    GROQ_API_KEY,
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_MB,
    is_configured_key,
)
from ..services.cache import TTLCache
from ..services.embeddings import (
    get_configured_retrieval_method,
    get_embedding_dim,
    get_embedding_model,
    is_gemini_embeddings_enabled,
)
from ..services.file_processor import (
    AUDIO_EXTENSIONS,
    PDF_EXTENSIONS,
    UPLOAD_DIR,
    VIDEO_EXTENSIONS,
    MediaConfigError,
    generate_pdf_study_notes,
    process_uploaded_media,
    process_uploaded_pdf,
)
from ..services.ingestion import extract_youtube_id, fetch_video_transcript, get_youtube_metadata
from ..services.language_adapter import adapt_notes_language
from ..services.ml_clustering import detect_topic_chapters
from ..services.pdf_exporter import export_ruled_notebook_pdf_with_meta, get_available_pdf_backend
from ..services.rag_synthesizer import (
    generate_lecture_flashcards_with_meta,
    generate_lecture_quiz_with_meta,
    generate_lecture_study_notes,
    generate_video_suggestions,
    synthesize_temporal_answer,
)
from ..services.vector_db import vector_store

logger = logging.getLogger("chronovideo.api")

router = APIRouter(prefix="/api", tags=["ChronoVideo"])

# Bounded, thread-safe in-memory session cache
video_cache: TTLCache[dict[str, Any]] = TTLCache(
    max_size=CACHE_MAX_SIZE,
    ttl_seconds=CACHE_TTL_SECONDS,
)

UPLOAD_CHUNK_BYTES = 1024 * 1024  # 1 MiB streaming chunks


def _safe_unlink(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError as exc:
        logger.debug("Failed to delete temp file %s: %s", path, exc)


def _get_or_index_session(video_id: str) -> dict[str, Any]:
    info = video_cache.get(video_id)
    if info is not None:
        return info
    data = fetch_video_transcript(video_id)
    segments = data.get("segments", [])
    chapters = detect_topic_chapters(segments)
    vector_store.index_video_chunks(video_id, segments)
    info = {
        "metadata": data.get("metadata", {}),
        "segments": segments,
        "chapters": chapters,
        "suggestions": generate_video_suggestions(data.get("metadata", {}), chapters, segments),
        "source": data.get("source", "youtube_live_transcript"),
        "is_synthetic_fallback": bool(data.get("is_synthetic_fallback", False)),
        "warning": data.get("warning"),
    }
    video_cache.set(video_id, info)
    return info


def build_health_payload() -> dict[str, Any]:
    gemini_emb = is_gemini_embeddings_enabled()
    return {
        "status": "ok",
        "service": "ChronoVideo API",
        "version": APP_VERSION,
        "gemini_configured": is_configured_key(os.getenv("GEMINI_API_KEY", "").strip() or GEMINI_API_KEY),
        "groq_configured": is_configured_key(os.getenv("GROQ_API_KEY", "").strip() or GROQ_API_KEY),
        "pdf_backend": get_available_pdf_backend(),
        "retrieval_method": get_configured_retrieval_method(),
        "embeddings_provider": f"{get_embedding_model()} ({get_embedding_dim()}d)" if gemini_emb else "blake2b_hash384",
    }


@router.get("/health")
@router.get("/status")
def health_check():
    """Structured JSON health check endpoint for Render/Docker monitoring."""
    return build_health_payload()


class IndexRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=500, description="YouTube URL or 11-char Video ID")


class SearchRequest(BaseModel):
    video_id: str = Field(..., min_length=1, max_length=128)
    query: str = Field(..., min_length=1, max_length=1000)


class NotesRequest(BaseModel):
    video_id: str = Field(..., min_length=1, max_length=128)
    style: str = Field("detailed", pattern="^(detailed|asis|short)$")
    language: str = Field("en", max_length=16)


class ExportPdfBody(BaseModel):
    video_id: str = Field(..., min_length=1, max_length=128)
    style: str = Field("detailed", pattern="^(detailed|asis|short)$")
    language: str = Field("en", max_length=16)
    title: str | None = Field(None, max_length=200)
    instructor: str | None = Field(None, max_length=120)


@router.post("/index")
def index_lecture(req: IndexRequest):
    """Parses, segments, clusters, and indexes a technical lecture (threadpool-safe)."""
    vid = extract_youtube_id(req.url)
    if not vid:
        raise HTTPException(status_code=400, detail="Invalid YouTube URL or Video ID.")

    cached = video_cache.get(vid)
    if cached is not None:
        return {
            "success": True,
            "video_id": vid,
            "metadata": cached.get("metadata", {}),
            "indexed_chunks": len(cached.get("segments", [])),
            "chapters": cached.get("chapters", []),
            "segments": cached.get("segments", []),
            "suggestions": cached.get("suggestions", []),
            "source": cached.get("source", "cache"),
            "is_synthetic_fallback": bool(cached.get("is_synthetic_fallback", False)),
            "warning": cached.get("warning"),
            "retrieval_method": vector_store.get_active_backend(vid),
        }

    data = fetch_video_transcript(vid)
    segments = data.get("segments", [])
    metadata = data.get("metadata", {})
    chapters = detect_topic_chapters(segments)
    indexed_count = vector_store.index_video_chunks(vid, segments)
    suggestions = generate_video_suggestions(metadata, chapters, segments)

    session = {
        "metadata": metadata,
        "segments": segments,
        "chapters": chapters,
        "suggestions": suggestions,
        "source": data.get("source", "youtube_live_transcript"),
        "is_synthetic_fallback": bool(data.get("is_synthetic_fallback", False)),
        "warning": data.get("warning"),
    }
    video_cache.set(vid, session)

    return {
        "success": True,
        "video_id": vid,
        "metadata": metadata,
        "indexed_chunks": indexed_count,
        "chapters": chapters,
        "segments": segments,
        "suggestions": suggestions,
        "source": session["source"],
        "is_synthetic_fallback": session["is_synthetic_fallback"],
        "warning": session["warning"],
        "retrieval_method": vector_store.get_active_backend(vid),
    }


@router.post("/upload-file")
def upload_lecture_file(file: UploadFile = File(...)):
    """Uploads and indexes an offline lecture file with strict extension and size enforcement."""
    filename = Path(file.filename or "lecture_file").name
    ext = os.path.splitext(filename)[1].lower()
    allowed = PDF_EXTENSIONS | AUDIO_EXTENSIONS | VIDEO_EXTENSIONS
    if ext not in allowed:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported format '{ext}'. Please upload PDF slides (.pdf) "
                "or audio/video (.mp3, .wav, .m4a, .mp4, .mkv, .webm)."
            ),
        )

    file_id = f"local_{uuid.uuid4().hex[:10]}"
    saved_name = f"{file_id}{ext}"
    saved_path = os.path.join(UPLOAD_DIR, saved_name)

    bytes_written = 0
    try:
        with open(saved_path, "wb") as f_out:
            while True:
                chunk = file.file.read(UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                bytes_written += len(chunk)
                if bytes_written > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds maximum allowed size of {MAX_UPLOAD_MB} MB.",
                    )
                f_out.write(chunk)

        if bytes_written == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        if ext in PDF_EXTENSIONS:
            result = process_uploaded_pdf(saved_path, filename)
        else:
            result = process_uploaded_media(saved_path, filename, ext)

        metadata = result["metadata"]
        metadata["id"] = file_id
        metadata["file_url"] = f"/api/files/{saved_name}"

        segments = result["segments"]
        chapters = result["chapters"]
        suggestions = result["suggestions"]
        indexed_count = vector_store.index_video_chunks(file_id, segments)

        video_cache.set(
            file_id,
            {
                "metadata": metadata,
                "segments": segments,
                "raw_segments": result.get("raw_segments", []),
                "chapters": chapters,
                "suggestions": suggestions,
                "saved_path": saved_path,
                "source": "uploaded_file",
                "is_synthetic_fallback": False,
            },
        )
        return {
            "success": True,
            "video_id": file_id,
            "metadata": metadata,
            "indexed_chunks": indexed_count,
            "chapters": chapters,
            "segments": segments,
            "suggestions": suggestions,
            "file_url": metadata["file_url"],
            "source": "uploaded_file",
            "is_synthetic_fallback": False,
            "retrieval_method": vector_store.get_active_backend(file_id),
        }
    except HTTPException:
        _safe_unlink(saved_path)
        raise
    except MediaConfigError as exc:
        _safe_unlink(saved_path)
        logger.warning("Upload skipped due to server config: %s", exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        _safe_unlink(saved_path)
        logger.exception("Failed to process uploaded file %s", filename)
        raise HTTPException(status_code=500, detail=f"Failed to process file: {exc}") from exc


@router.get("/files/{file_name}")
def serve_uploaded_file(file_name: str):
    """Safely serves an uploaded file from UPLOAD_DIR (blocks path traversal)."""
    # Reject any directory separator, null byte, or parent-directory reference
    if (
        not file_name
        or "\x00" in file_name
        or "/" in file_name
        or "\\" in file_name
        or Path(file_name).name != file_name
    ):
        raise HTTPException(status_code=400, detail="Invalid file name.")

    upload_root = Path(UPLOAD_DIR).resolve()
    target = (upload_root / file_name).resolve()
    if not target.is_relative_to(upload_root):
        raise HTTPException(status_code=403, detail="Access denied.")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(target)


@router.get("/suggestions")
def get_suggestions(video_id: str = Query(..., min_length=1), q: str = Query(default="")):
    """Returns autocomplete suggestions for the given video and partial search query."""
    cache = video_cache.get(video_id)
    if cache is None:
        meta = get_youtube_metadata(video_id)
        suggestions = generate_video_suggestions(meta, [], [])
    else:
        suggestions = cache.get("suggestions")
        if not suggestions:
            suggestions = generate_video_suggestions(
                cache.get("metadata", {}),
                cache.get("chapters", []),
                cache.get("segments", []),
            )
            video_cache.set(video_id, {**cache, "suggestions": suggestions})

    q_clean = q.strip().lower()
    if not q_clean:
        return {"suggestions": suggestions[:8]}

    prefix_matches = [s for s in suggestions if s.lower().startswith(q_clean)]
    sub_matches = [s for s in suggestions if q_clean in s.lower() and s not in prefix_matches]
    words = [w for w in q_clean.split() if len(w) > 2]
    word_matches = [
        s
        for s in suggestions
        if words
        and s not in prefix_matches
        and s not in sub_matches
        and any(w in s.lower() for w in words)
    ]
    return {"suggestions": (prefix_matches + sub_matches + word_matches)[:10]}


@router.post("/search")
def search_lecture(req: SearchRequest):
    """Hybrid semantic + BM25 temporal search & RAG synthesis."""
    _get_or_index_session(req.video_id)
    return synthesize_temporal_answer(req.video_id, req.query)


@router.post("/generate-notes")
def generate_notes(req: NotesRequest):
    """Generates structured study notes (detailed, asis, or short) with optional translation."""
    info = _get_or_index_session(req.video_id)
    title = info["metadata"].get("title", f"Lecture {req.video_id}")

    if info.get("metadata", {}).get("type") == "pdf":
        notes_data = generate_pdf_study_notes(
            title=title,
            raw_segments=info.get("raw_segments", info.get("segments", [])),
            style=req.style,
        )
    else:
        notes_data = generate_lecture_study_notes(
            video_id=req.video_id,
            title=title,
            segments=info["segments"],
            chapters=info["chapters"],
            style=req.style,
        )

    target_lang = (req.language or "en").lower().strip()
    if target_lang and target_lang != "en":
        notes_data = adapt_notes_language(
            video_id=req.video_id,
            style=req.style,
            notes_data=notes_data,
            target_lang=target_lang,
        )

    return {
        "success": True,
        "video_id": req.video_id,
        "title": title,
        "style": req.style,
        "language": notes_data.get("language", target_lang),
        **notes_data,
    }


def generate_ruled_pdf_file(
    video_id: str,
    style: str = "detailed",
    language: str = "en",
    override_title: str | None = None,
    override_instructor: str | None = None,
) -> tuple[str, str, str, bool]:
    """Compiles lecture study notes into a ruled notebook PDF file on disk.

    Returns (tmp_pdf_path, pdf_filename, backend_used, unicode_warning).
    """
    info = _get_or_index_session(video_id)
    title = override_title or info.get("metadata", {}).get("title", f"Lecture {video_id}")
    instructor = override_instructor or info.get("metadata", {}).get("author", "Technical Course")

    if info.get("metadata", {}).get("type") == "pdf":
        notes_data = generate_pdf_study_notes(
            title=title,
            raw_segments=info.get("raw_segments", info.get("segments", [])),
            style=style,
        )
    else:
        notes_data = generate_lecture_study_notes(
            video_id=video_id,
            title=title,
            segments=info["segments"],
            chapters=info["chapters"],
            style=style,
        )

    target_lang = (language or "en").lower().strip()
    if target_lang and target_lang != "en":
        notes_data = adapt_notes_language(
            video_id=video_id,
            style=style,
            notes_data=notes_data,
            target_lang=target_lang,
        )

    style_label = (
        "Teacher-Verbatim"
        if style == "asis"
        else ("Quick Cheat Sheet" if style == "short" else "Detailed Notebook")
    )
    if target_lang and target_lang != "en":
        style_label += f" ({target_lang.capitalize()})"

    clean_name = re.sub(r"[^a-zA-Z0-9_\-]", "_", title)[:35].strip("_") or "Lecture"
    lang_suffix = f"_{re.sub(r'[^a-zA-Z0-9]', '', target_lang)}" if target_lang != "en" else ""
    pdf_filename = f"ChronoVideo_{clean_name}_{style}{lang_suffix}_Notes.pdf"

    tmp_pdf = tempfile.NamedTemporaryFile("wb", suffix=".pdf", delete=False)
    tmp_pdf_path = tmp_pdf.name
    tmp_pdf.close()

    try:
        backend_used, unicode_warning = export_ruled_notebook_pdf_with_meta(
            output_pdf_path=tmp_pdf_path,
            title=title,
            instructor=instructor,
            style_label=style_label,
            summary=notes_data.get("summary", ""),
            sections=notes_data.get("sections", []),
            code_snippet=notes_data.get("code_snippet", ""),
            complexity=notes_data.get("complexity", ""),
        )
    except Exception as exc:
        _safe_unlink(tmp_pdf_path)
        logger.exception("PDF export failed for %s", video_id)
        raise HTTPException(status_code=500, detail=f"Failed to compile ruled PDF: {exc}") from exc

    if not os.path.exists(tmp_pdf_path) or os.path.getsize(tmp_pdf_path) == 0:
        _safe_unlink(tmp_pdf_path)
        raise HTTPException(status_code=500, detail="Generated PDF was empty.")

    return tmp_pdf_path, pdf_filename, backend_used, unicode_warning


@router.get("/export-notes-pdf")
def export_notes_pdf_get(
    background_tasks: BackgroundTasks,
    video_id: str = Query(..., min_length=1),
    style: str = Query("detailed", pattern="^(detailed|asis|short)$"),
    language: str = Query("en", max_length=16),
):
    """Generates and downloads a ruled notebook PDF, cleaning up temp file afterwards."""
    pdf_path, filename, backend_used, unicode_warning = generate_ruled_pdf_file(
        video_id=video_id, style=style, language=language
    )
    background_tasks.add_task(_safe_unlink, pdf_path)
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        filename=filename,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-PDF-Backend": backend_used,
            "X-PDF-Unicode-Warning": "1" if unicode_warning else "0",
        },
    )


@router.post("/export-notes-pdf")
def export_notes_pdf_post(req: ExportPdfBody, background_tasks: BackgroundTasks):
    """POST endpoint to generate and download a ruled notebook PDF with automatic cleanup."""
    pdf_path, filename, backend_used, unicode_warning = generate_ruled_pdf_file(
        video_id=req.video_id,
        style=req.style,
        language=req.language or "en",
        override_title=req.title,
        override_instructor=req.instructor,
    )
    background_tasks.add_task(_safe_unlink, pdf_path)
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        filename=filename,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-PDF-Backend": backend_used,
            "X-PDF-Unicode-Warning": "1" if unicode_warning else "0",
        },
    )


@router.get("/languages")
def get_supported_languages():
    """Returns list of supported note languages with English as default."""
    return [
        {"code": "en", "name": "English", "native": "English", "flag": "🇬🇧", "default": True},
        {"code": "hinglish", "name": "Hinglish", "native": "Hinglish", "flag": "🇮🇳"},
        {"code": "hi", "name": "Hindi", "native": "हिन्दी", "flag": "🇮🇳"},
        {"code": "es", "name": "Spanish", "native": "Español", "flag": "🇪🇸"},
        {"code": "fr", "name": "French", "native": "Français", "flag": "🇫🇷"},
        {"code": "de", "name": "German", "native": "Deutsch", "flag": "🇩🇪"},
        {"code": "ja", "name": "Japanese", "native": "日本語", "flag": "🇯🇵"},
        {"code": "bn", "name": "Bengali", "native": "বাংলা", "flag": "🇮🇳"},
        {"code": "ta", "name": "Tamil", "native": "தமிழ்", "flag": "🇮🇳"},
        {"code": "te", "name": "Telugu", "native": "తెలుగు", "flag": "🇮🇳"},
    ]


@router.post("/generate-quiz")
def get_lecture_quiz(req: NotesRequest):
    """Generates an interactive multiple-choice quiz grounded in the lecture content."""
    info = _get_or_index_session(req.video_id)
    title = info["metadata"].get("title", f"Lecture {req.video_id}")
    quiz_items, source, is_fallback = generate_lecture_quiz_with_meta(
        video_id=req.video_id,
        title=title,
        segments=info["segments"],
        chapters=info["chapters"],
    )
    return {
        "success": True,
        "video_id": req.video_id,
        "title": title,
        "quiz": quiz_items,
        "source": source,
        "is_fallback": is_fallback,
    }


@router.post("/generate-flashcards")
def get_lecture_flashcards(req: NotesRequest):
    """Generates concept flashcards for active recall study."""
    info = _get_or_index_session(req.video_id)
    title = info["metadata"].get("title", f"Lecture {req.video_id}")
    cards, source, is_fallback = generate_lecture_flashcards_with_meta(
        video_id=req.video_id,
        title=title,
        segments=info["segments"],
        chapters=info["chapters"],
    )
    return {
        "success": True,
        "video_id": req.video_id,
        "title": title,
        "flashcards": cards,
        "source": source,
        "is_fallback": is_fallback,
    }


@router.get("/sample-lectures")
def get_sample_lectures():
    """Returns curated featured lectures for 1-click evaluation."""
    return [
        {
            "id": "Bfqd8BsPVuw",
            "title": "Iterative Preorder Traversal in Binary Tree | C++ | Java",
            "instructor": "take U forward (Striver)",
            "duration": "8 min",
            "topics": ["Binary Trees", "Stacks", "Preorder Traversal", "LIFO Order"],
        },
        {
            "id": "IHZwWFHWa-w",
            "title": "3Blue1Brown: Gradient Descent, How Neural Networks Learn",
            "instructor": "3Blue1Brown",
            "duration": "21 min",
            "topics": ["Cost Functions", "Gradient Vectors", "Negative Gradient", "Learning Rate"],
        },
        {
            "id": "zjkBMFhNj_g",
            "title": "Andrej Karpathy: Intro to Large Language Models",
            "instructor": "Andrej Karpathy",
            "duration": "60 min",
            "topics": ["Pre-training", "Fine-tuning", "Tokenization", "Hallucinations"],
        },
        {
            "id": "ZK3O402wf1c",
            "title": "MIT 18.06: The Geometry of Linear Equations",
            "instructor": "Gilbert Strang (MIT)",
            "duration": "39 min",
            "topics": ["Row Picture", "Column Picture", "Matrix Equations", "Linear Combinations"],
        },
    ]
