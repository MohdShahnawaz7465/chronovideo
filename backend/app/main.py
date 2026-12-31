"""ChronoVideo — Main Application Entrypoint.

FastAPI server serving the hardened REST API and static frontend workspace.
"""

import io
import logging
import sys

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.router import build_health_payload, router
from .config import (
    ALLOWED_ORIGINS,
    APP_DESCRIPTION,
    APP_TITLE,
    APP_VERSION,
    FRONTEND_DIR,
    HOST,
    PORT,
    RATE_LIMIT_PER_MINUTE,
    TRUST_PROXY_HEADERS,
    configure_logging,
)
from .services.cache import SlidingWindowRateLimiter

configure_logging()
logger = logging.getLogger("chronovideo.main")

app = FastAPI(
    title=APP_TITLE,
    version=APP_VERSION,
    description=APP_DESCRIPTION,
)

# Restrict CORS explicitly (never pair allow_origins=['*'] with allow_credentials=True)
allow_credentials = "*" not in ALLOWED_ORIGINS
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=allow_credentials,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    expose_headers=["Content-Disposition", "X-PDF-Backend", "X-PDF-Unicode-Warning"],
)

rate_limiter = SlidingWindowRateLimiter(limit_per_minute=RATE_LIMIT_PER_MINUTE)


def _get_client_ip(request: Request) -> str:
    """Returns client IP, optionally trusting proxy headers when configured (e.g. Render)."""
    if TRUST_PROXY_HEADERS:
        forwarded_for = request.headers.get("x-forwarded-for", "").strip()
        if forwarded_for:
            parts = [p.strip() for p in forwarded_for.split(",") if p.strip()]
            if parts:
                return parts[0]
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip
    return request.client.host if request.client else "unknown"


@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    path = request.url.path
    # Rate-limit expensive API endpoints while keeping health checks always reachable
    if path.startswith("/api/") and path not in ("/api/health", "/api/status", "/api/languages", "/api/sample-lectures"):
        client_ip = _get_client_ip(request)
        allowed, retry_after = rate_limiter.allow(client_ip)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please slow down."},
                headers={"Retry-After": str(retry_after)},
            )

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


app.include_router(router)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/health")
@app.get("/status")
def root_health():
    """Returns JSON health check status (never HTML)."""
    return build_health_payload()


@app.get("/")
@app.get("/index.html")
@app.get("/workspace")
@app.get("/detail")
@app.get("/details")
def serve_index():
    """Serves the ChronoVideo frontend workspace."""
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"status": "online", "service": APP_TITLE, "docs": "/docs"}


@app.exception_handler(404)
async def not_found_handler(request: Request, _exc):
    """SPA fallback for frontend routes; strict JSON 404 for /api/* and /static/*."""
    path = request.url.path
    if not path.startswith(("/api/", "/static/")):
        index_file = FRONTEND_DIR / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
    return JSONResponse(status_code=404, content={"detail": "Not Found"})


def run() -> None:
    import uvicorn

    if sys.platform == "win32":
        if hasattr(sys.stdout, "buffer"):
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "buffer"):
            sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

    logger.info("ChronoVideo starting on http://%s:%s (docs at /docs)", HOST, PORT)
    uvicorn.run("backend.app.main:app", host=HOST, port=PORT, reload=False)


if __name__ == "__main__":
    run()
