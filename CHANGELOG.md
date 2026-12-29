# Changelog

All notable changes to ChronoVideo are documented in this file.

## [1.1.0] - 2026-12-29

### Security & Reliability
- Patched path traversal in `GET /api/files/{file_name}` with basename and `Path.is_relative_to()` checks.
- Fixed CORS configuration so `allow_origins=["*"]` is never combined with `allow_credentials=True`.
- Added streaming upload size enforcement (`MAX_UPLOAD_MB`, HTTP `413`), security response headers, and per-IP rate limiting (`429` + `Retry-After`).
- Replaced unbounded in-memory `video_cache` and `_translation_cache` dicts with thread-safe `TTLCache`.
- Fixed temporary PDF disk leak on `/api/export-notes-pdf` using FastAPI `BackgroundTasks`.
- Converted blocking sync handlers to FastAPI threadpool `def` routes and returned JSON from root `/health` and `/status`.
- Replaced manual `.env` override parser in `config.py` with `python-dotenv` (`override=False`) and synced `.env.example` + `render.yaml`.
- Added structured `logging` across all backend services.

### Fixed
- Replaced Windows-only `curl.exe` subprocess in `rag_synthesizer.py` with HTTPS `requests.post` (`x-goog-api-key` header).
- Added pure-Python ReportLab ruled-notebook PDF backend so PDF export works on Render/Linux without Chromium; added Noto Sans multi-script webfonts to HTML PDF templates.
- Removed hardcoded local Windows `LectureLens_skeleton` paths from `run.py` and `file_processor.py`.
- Fixed `file_processor.py` audio/video chapter timestamps (passes normalized chunks instead of raw Whisper segments) and PDF `chapter_id` schema consistency.
- Replaced salted Python `hash()` with deterministic 384-dim BLAKE2b signed feature hashing so persisted ChromaDB vectors remain valid across restarts.

### Added
- Real Okapi BM25 hybrid reranking alongside hashed-vector cosine similarity (`vector_db.py`).
- Adaptive change-point chapter detection ($\mu_D + \alpha\sigma_D$) with keyword-based fallback titles (`ml_clustering.py`).
- LLM-backed study notes, quiz, and flashcard synthesis (Gemini with Groq fallback) with Pydantic JSON validation and honest `is_fallback` / `source` tags.
- Split 4,052-line `frontend/index.html` into `index.html`, `styles.css`, and `app.js` with SEO/OG meta tags, inline SVG favicon, ARIA labels, KaTeX rendering hook, and tightened XSS escaping.
- Added `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.gitattributes`, `pyproject.toml`, `requirements-dev.txt`, GitHub Actions CI, `CONTRIBUTING.md`, `SECURITY.md`, PR/issue templates, and `tests/` suite.
- Rewrote `README.md` to accurately reflect implementation, fallbacks, API reference, deployment, and limitations.

## [1.0.0] - 2026-10-29
- Initial public release of ChronoVideo with Vercel frontend and Render backend.
