"""API integration and security tests using FastAPI TestClient."""

import io
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.config import MAX_UPLOAD_BYTES
from backend.app.main import app, rate_limiter

client = TestClient(app)


def setup_function():
    rate_limiter.reset()


def test_health_endpoints_return_json():
    for path in ("/health", "/status", "/api/health", "/api/status"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "application/json" in resp.headers["content-type"]
        body = resp.json()
        assert body["status"] == "ok"
        assert "pdf_backend" in body
        assert body["retrieval_method"] == "hybrid_hash384_bm25"


def test_security_headers_and_cors():
    resp = client.get("/api/health", headers={"Origin": "https://chronovideo-3u7t.vercel.app"})
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "SAMEORIGIN"
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert resp.headers.get("access-control-allow-origin") == "https://chronovideo-3u7t.vercel.app"

    disallowed = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in disallowed.headers


def test_static_frontend_assets_served():
    html_resp = client.get("/")
    assert html_resp.status_code == 200
    assert "/static/styles.css" in html_resp.text
    assert "/static/app.js" in html_resp.text

    css_resp = client.get("/static/styles.css")
    assert css_resp.status_code == 200
    js_resp = client.get("/static/app.js")
    assert js_resp.status_code == 200

    assert client.get("/api/does-not-exist").status_code == 404


def test_path_traversal_blocked():
    for bad in ("..%2F..%2Fbackend%2F.env", "..%5C..%5Cconfig.py", "nested/file.pdf"):
        resp = client.get(f"/api/files/{bad}")
        assert resp.status_code in (400, 403, 404)


def test_upload_validation_rejects_bad_extension_and_oversize():
    bad_ext = client.post(
        "/api/upload-file",
        files={"file": ("exploit.exe", io.BytesIO(b"MZ"), "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    empty = client.post(
        "/api/upload-file",
        files={"file": ("empty.pdf", io.BytesIO(b""), "application/pdf")},
    )
    assert empty.status_code == 400

    oversize_buf = io.BytesIO(b"0" * (MAX_UPLOAD_BYTES + 1024))
    with patch("backend.app.api.router.MAX_UPLOAD_BYTES", 1024):
        oversize = client.post(
            "/api/upload-file",
            files={"file": ("big.pdf", oversize_buf, "application/pdf")},
        )
        assert oversize.status_code == 413


def test_index_search_notes_and_pdf_export_end_to_end():
    fake_data = {
        "video_id": "test1234567",
        "metadata": {"title": "Test Lecture", "author": "Dr. Test", "thumbnail_url": ""},
        "segments": [
            {"chunk_id": "chunk_001", "start_sec": 0.0, "end_sec": 40.0, "time_str": "00:00", "end_time_str": "00:40", "text": "Backpropagation computes gradients efficiently via the chain rule."},
            {"chunk_id": "chunk_002", "start_sec": 40.0, "end_sec": 80.0, "time_str": "00:40", "end_time_str": "01:20", "text": "Learning rate controls step size during gradient descent."},
        ],
        "source": "youtube_live_transcript",
        "is_synthetic_fallback": False,
    }
    with (
        patch("backend.app.api.router.fetch_video_transcript", return_value=fake_data),
        patch("backend.app.services.rag_synthesizer._call_llm", return_value=("", None)),
    ):
        idx = client.post("/api/index", json={"url": "https://youtu.be/test1234567"})
        assert idx.status_code == 200
        assert idx.json()["indexed_chunks"] == 2

        srch = client.post("/api/search", json={"video_id": "test1234567", "query": "chain rule"})
        assert srch.status_code == 200
        assert srch.json()["primary_timestamp"] == "00:00"
        assert srch.json()["is_fallback"] is True

        notes = client.post("/api/generate-notes", json={"video_id": "test1234567", "style": "detailed"})
        assert notes.status_code == 200
        assert notes.json()["success"] is True

        pdf = client.post("/api/export-notes-pdf", json={"video_id": "test1234567", "style": "short"})
        assert pdf.status_code == 200
        assert pdf.headers["content-type"] == "application/pdf"
        assert pdf.headers.get("x-pdf-backend") in ("chromium", "reportlab")
        assert pdf.headers.get("x-pdf-unicode-warning") in ("0", "1")
        assert pdf.content.startswith(b"%PDF-")

        quiz = client.post("/api/generate-quiz", json={"video_id": "test1234567", "style": "detailed"})
        assert quiz.status_code == 200
        assert quiz.json()["success"] is True
        assert "source" in quiz.json() and "is_fallback" in quiz.json()
        assert len(quiz.json()["quiz"]) >= 1

        cards = client.post("/api/generate-flashcards", json={"video_id": "test1234567", "style": "detailed"})
        assert cards.status_code == 200
        assert cards.json()["success"] is True
        assert "source" in cards.json() and "is_fallback" in cards.json()
        assert len(cards.json()["flashcards"]) >= 1


def test_sample_lectures_and_languages():
    assert len(client.get("/api/sample-lectures").json()) == 4
    langs = client.get("/api/languages").json()
    assert any(lang["code"] == "en" and lang.get("default") for lang in langs)


def test_proxy_client_ip_helper():
    from starlette.requests import Request

    from backend.app import main as app_main

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/health",
        "headers": [(b"x-forwarded-for", b"203.0.113.7, 10.0.0.1")],
        "client": ("10.0.0.1", 12345),
    }
    req = Request(scope)
    orig = app_main.TRUST_PROXY_HEADERS
    try:
        app_main.TRUST_PROXY_HEADERS = True
        assert app_main._get_client_ip(req) == "203.0.113.7"
        app_main.TRUST_PROXY_HEADERS = False
        assert app_main._get_client_ip(req) == "10.0.0.1"
    finally:
        app_main.TRUST_PROXY_HEADERS = orig
