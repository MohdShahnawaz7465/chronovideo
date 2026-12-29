# ChronoVideo

**Time-indexed lecture search, adaptive chapter clustering, synchronized transcripts, and ruled notebook PDF study notes.**

[![CI](https://github.com/MohdShahnawaz7465/chronovideo/actions/workflows/ci.yml/badge.svg)](https://github.com/MohdShahnawaz7465/chronovideo/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![ChromaDB](https://img.shields.io/badge/VectorDB-ChromaDB-fc521f)](https://www.trychroma.com)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Vercel Live](https://img.shields.io/badge/Frontend-Vercel_Live-000000?logo=vercel)](https://chronovideo-3u7t.vercel.app)
[![Render Backend](https://img.shields.io/badge/Backend-Render_Live-46E3B7?logo=render)](https://chronovideo.onrender.com/api/health)

- **Live Web App:** https://chronovideo-3u7t.vercel.app
- **Backend Health Check:** https://chronovideo.onrender.com/api/health
- **Interactive API Docs:** https://chronovideo.onrender.com/docs

---

## What It Does

ChronoVideo turns long technical lectures (YouTube URLs, uploaded PDF slide decks, or recorded audio/video files) into a searchable study workspace:

- **Hybrid timestamp search:** Retrieves the most relevant 35–45 s segments using deterministic 384-dim BLAKE2b feature-hashing vectors (ChromaDB) reranked with Okapi BM25, returning clickable `[MM:SS]` citations that seek the embedded player.
- **Adaptive chapter clustering:** Detects topic transitions via consecutive cosine distance change-points ($\mathcal{D}(t, t+1) > \mu_{\mathcal{D}} + \alpha \sigma_{\mathcal{D}}$) with keyword-based fallback titles.
- **Multi-mode study notes, quizzes & flashcards:** Generates `detailed`, `asis`, and `short` notes via **Gemini** (or **Groq** fallback) with Pydantic JSON validation, plus honest transcript-grounded extractive fallbacks when API keys are omitted.
- **Multi-language notes:** Adapts notes into 10 languages (English default, Hinglish, Hindi, Spanish, French, German, Japanese, Bengali, Tamil, Telugu) via Groq while preserving code, formulas, and timestamps.
- **Ruled notebook PDF export:** Uses headless Chromium when available (local/Docker) and automatically falls back to a pure-Python **ReportLab** A4 ruled-notebook renderer on Linux hosts like Render.
- **Offline media & slide ingestion:** Extracts text from `.pdf` slides via PyMuPDF and transcribes `.mp3`/`.wav`/`.m4a`/`.mp4`/`.mkv`/`.webm` via `ffmpeg` + Groq Whisper (`whisper-large-v3-turbo`).

---

## Architecture

```mermaid
flowchart LR
  UI["Frontend SPA<br/>(index.html, styles.css, app.js)"] -->|"HTTPS /api/*"| API["FastAPI Backend<br/>(CORS, Rate Limit, Security Headers)"]
  API --> ING["Ingestion<br/>YouTube Transcript / PyMuPDF / Whisper"]
  ING --> CH["Temporal Chunking<br/>(~35-45s windows)"]
  CH --> CL["Adaptive Change-Point Clustering<br/>(BLAKE2b 384-dim + cosine drift)"]
  CH --> VDB["ChromaDB + In-Memory TTLCache<br/>(384-dim hash + BM25 rerank)"]
  VDB --> RAG["RAG Synthesizer<br/>(Gemini → Groq → Extractive fallback)"]
  RAG --> PDF["PDF Exporter<br/>(Chromium → ReportLab fallback)"]
```

### Honest Mode Matrix (Live AI vs. Offline Fallback)

| Capability | With API Key Configured | Without API Key / Offline |
| --- | --- | --- |
| **Vector + lexical search** | 384-dim deterministic BLAKE2b hashing + BM25 | Same (100% local & deterministic) |
| **Answer synthesis** | Gemini (`GEMINI_API_KEY`) → Groq fallback (`source: gemini_rag` / `groq_rag`) | Top-ranked transcript excerpt (`source: extractive_fallback`, `is_fallback: true`) |
| **Study notes, quiz & flashcards** | LLM JSON validated with Pydantic | Grounded directly in indexed chapters/segments (`is_fallback: true`) |
| **Language translation** | Groq (`GROQ_API_KEY`) with Pydantic validation | Returns English notes (`translation_fallback: true`) |
| **Audio / video transcription** | `ffmpeg` + Groq Whisper (`GROQ_API_KEY`) | Returns HTTP 500 with configuration error |
| **Ruled PDF export** | Chromium (if installed) → ReportLab | Pure-Python ReportLab A4 ruled notebook PDF |

---

## Project Structure

```text
chronovideo/
├── backend/
│   ├── app/
│   │   ├── api/router.py               # REST endpoints, upload limits, path checks, PDF cleanup
│   │   ├── services/
│   │   │   ├── cache.py                # Thread-safe TTLCache & SlidingWindowRateLimiter
│   │   │   ├── file_processor.py       # PDF (PyMuPDF) & audio/video (ffmpeg + Whisper)
│   │   │   ├── ingestion.py            # YouTube ID parser, oEmbed, transcript chunking
│   │   │   ├── language_adapter.py     # Multi-language Groq adapter + Pydantic schema
│   │   │   ├── ml_clustering.py        # BLAKE2b 384-dim vectors, BM25, change-point clustering
│   │   │   ├── pdf_exporter.py         # Chromium HTML-to-PDF + ReportLab ruled fallback
│   │   │   ├── rag_synthesizer.py      # Gemini/Groq HTTPS RAG + notes/quiz/flashcards
│   │   │   └── vector_db.py            # ChromaDB HNSW + hybrid BM25 reranker
│   │   ├── config.py                   # python-dotenv config & structured logging
│   │   └── main.py                     # FastAPI app, CORS, security headers, rate limiter
│   └── .env.example
├── frontend/
│   ├── index.html                      # Semantic HTML, SEO/OG tags, SVG favicon, ARIA, KaTeX
│   ├── styles.css                      # Warm dark-mode design system
│   └── app.js                          # Player sync, transcript, search, notes, PDF export
├── tests/                              # pytest unit, security & API integration tests
├── .github/workflows/ci.yml            # Ruff + pytest + node --check + pip-audit
├── Dockerfile                          # python:3.12-slim + ffmpeg, non-root user, HEALTHCHECK
├── docker-compose.yml                  # Persistent volume for chroma_storage & uploads
├── pyproject.toml                      # Ruff, pytest, and mypy configuration
├── render.yaml                         # Render deployment blueprint (healthCheckPath set)
├── vercel.json                         # Vercel static + /api/* proxy rewrites
└── run.py                              # Portable server entrypoint
```

---

## API Reference

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health`, `/status`, `/api/health`, `/api/status` | JSON health check (`pdf_backend`, key status, retrieval method) |
| `POST` | `/api/index` | Ingest, cluster, and index a YouTube URL or 11-char ID |
| `POST` | `/api/upload-file` | Upload `.pdf` or audio/video (size-capped, extension-checked) |
| `GET` | `/api/files/{file_name}` | Safely serve uploaded files (path-traversal protected) |
| `GET` | `/api/suggestions` | Autocomplete queries for an indexed lecture |
| `POST` | `/api/search` | Hybrid BLAKE2b + BM25 search with RAG synthesis |
| `POST` | `/api/generate-notes` | Generate `detailed`, `asis`, or `short` study notes |
| `GET` / `POST` | `/api/export-notes-pdf` | Download A4 ruled notebook PDF (auto-deletes temp file) |
| `POST` | `/api/generate-quiz` | Generate 4-question lecture-grounded quiz |
| `POST` | `/api/generate-flashcards` | Generate active-recall concept flashcards |
| `GET` | `/api/languages` | List supported note translation languages |
| `GET` | `/api/sample-lectures` | List curated sample lectures |

---

## Quickstart (Local)

```bash
git clone https://github.com/MohdShahnawaz7465/chronovideo.git
cd chronovideo

python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate

pip install -r requirements.txt
cp backend/.env.example backend/.env   # Optional: add GEMINI_API_KEY / GROQ_API_KEY
python run.py
```

Open http://localhost:8000 (API docs at http://localhost:8000/docs).

## Running with Docker

```bash
docker compose up --build
```

The container installs `ffmpeg`, runs as a non-root user, persists `backend/data` in a Docker volume, and configures a health check against `/api/health`.

## Testing & Linting

```bash
pip install -r requirements-dev.txt
ruff check backend tests run.py
pytest -v
node --check frontend/app.js
```

All tests run offline without live API keys or internet access.

---

## Known Limitations & Roadmap

- **Retrieval model:** Current vector retrieval uses deterministic 384-dim BLAKE2b signed feature hashing + BM25 to stay lightweight on 512 MB free-tier hosts. Next milestone: pluggable dense neural embeddings (Gemini Embeddings or `sentence-transformers`).
- **Render free-tier persistence:** Ephemeral local disk resets `chroma_storage/` and `uploads/` on redeploy/sleep. Move to persistent disk / S3 + managed vector storage for durable multi-user state.
- **UI wiring:** `/api/generate-quiz`, `/api/generate-flashcards`, and `/api/languages` are implemented on the backend; integrating interactive Quiz and Flashcard tabs + demo GIF preview into `frontend/` is next on the roadmap.
- **ReportLab multi-script fonts:** Non-Latin scripts (Devanagari, Bengali, Tamil, Telugu, Japanese) render cleanly via Chromium/Noto Sans webfonts; adding bundled TTF fonts for ReportLab fallback is planned.

---

## Contributing & Security

- See [CONTRIBUTING.md](CONTRIBUTING.md) for local dev and PR standards.
- See [SECURITY.md](SECURITY.md) for reporting vulnerabilities and the built-in safeguards.
- See [CHANGELOG.md](CHANGELOG.md) for release notes.

## License

Released under the [MIT License](LICENSE).
