"""ChronoVideo — Centralized configuration and logging setup."""

import logging
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional in stripped environments
    load_dotenv = None

# Paths
BASE_DIR = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = BASE_DIR / "backend"
APP_DIR = BACKEND_DIR / "app"
DATA_DIR = BACKEND_DIR / "data"
CHROMA_DIR = DATA_DIR / "chroma_storage"
UPLOAD_DIR = DATA_DIR / "uploads"
FRONTEND_DIR = BASE_DIR / "frontend"

# Ensure runtime directories exist
for _dir in (DATA_DIR, CHROMA_DIR, UPLOAD_DIR, FRONTEND_DIR):
    _dir.mkdir(parents=True, exist_ok=True)

# Load local .env WITHOUT overriding real platform/container environment variables
ENV_FILE = BACKEND_DIR / ".env"
if load_dotenv is not None and ENV_FILE.exists():
    load_dotenv(dotenv_path=ENV_FILE, override=False)

# External API keys & models
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
GEMINI_EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001").strip()
GEMINI_EMBEDDING_DIM = max(128, min(3072, int(os.getenv("GEMINI_EMBEDDING_DIM", "768"))))

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo").strip()
GROQ_TRANSLATION_MODEL = os.getenv("GROQ_TRANSLATION_MODEL", "qwen/qwen3.8-27b").strip()

# Server settings
PORT = int(os.getenv("PORT", "8000"))
HOST = os.getenv("HOST", "0.0.0.0")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

# Security & resource limits
DEFAULT_ORIGINS = (
    "https://chronovideo-3u7t.vercel.app,"
    "http://localhost:8000,"
    "http://127.0.0.1:8000,"
    "http://localhost:3000"
)
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("ALLOWED_ORIGINS", DEFAULT_ORIGINS).split(",")
    if origin.strip()
]
MAX_UPLOAD_MB = max(1, int(os.getenv("MAX_UPLOAD_MB", "50")))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
RATE_LIMIT_PER_MINUTE = max(0, int(os.getenv("RATE_LIMIT_PER_MINUTE", "60")))
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "false").strip().lower() in ("1", "true", "yes")

# Bounded in-memory caches
CACHE_MAX_SIZE = max(1, int(os.getenv("CACHE_MAX_SIZE", "100")))
CACHE_TTL_SECONDS = max(1, int(os.getenv("CACHE_TTL_SECONDS", "3600")))

# Application metadata
APP_TITLE = "ChronoVideo API"
APP_VERSION = "1.2.0"
APP_DESCRIPTION = "Time-Indexed Multimodal Video Intelligence & Hybrid RAG Engine"


def is_configured_key(value: str) -> bool:
    """Returns True when an API key is non-empty and not an example placeholder."""
    if not value:
        return False
    lower = value.lower()
    return not lower.startswith("your_") and "placeholder" not in lower


def configure_logging() -> None:
    """Configures structured root logging once."""
    root = logging.getLogger()
    if root.handlers:
        root.setLevel(LOG_LEVEL)
        return
    logging.basicConfig(
        level=LOG_LEVEL,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
