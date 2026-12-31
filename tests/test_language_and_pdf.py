"""Unit tests for LLM schema validation, XSS escaping, and pure-Python PDF export."""

import os
from unittest.mock import patch

from backend.app.services.file_processor import generate_pdf_study_notes
from backend.app.services.language_adapter import adapt_notes_language
from backend.app.services.pdf_exporter import (
    build_ruled_notebook_html,
    format_inline_markdown,
    render_ruled_notebook_pdf_reportlab,
)
from backend.app.services.rag_synthesizer import (
    generate_lecture_flashcards,
    generate_lecture_quiz,
    generate_lecture_study_notes,
)


def test_format_inline_markdown_escapes_html_and_xss():
    raw = '<script>alert("xss")</script> **bold** *italic* `x < y`'
    rendered = format_inline_markdown(raw)
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "<strong" in rendered
    assert "<em>italic</em>" in rendered
    assert "<code" in rendered


def test_build_ruled_notebook_html_includes_multiscript_fonts_and_escaping():
    html_out = build_ruled_notebook_html(
        title='Lecture <img src=x onerror=alert(1)>',
        instructor="Prof",
        summary="Summary **rule**",
        sections=[{"time_str": "01:15", "heading": "Topic", "box": "Key", "points": ["Point 1", "↳ Sub point"]}],
        code_snippet="int x = 1 < 2;",
    )
    assert "Noto+Sans+Devanagari" in html_out
    assert "Noto+Sans+JP" in html_out
    assert "<img src=x" not in html_out
    assert "1 &lt; 2" in html_out


def test_reportlab_pdf_backend_generates_valid_pdf(tmp_path):
    out_pdf = tmp_path / "notes.pdf"
    ok = render_ruled_notebook_pdf_reportlab(
        output_pdf_path=str(out_pdf),
        title="Gradient Descent Notes",
        instructor="3Blue1Brown",
        style_label="Detailed Notebook",
        summary="Core summary of optimization.",
        sections=[
            {
                "time_str": "00:45",
                "heading": "Cost Function",
                "box": "Measures prediction error.",
                "points": ["Take **negative gradient** steps.", "↳ Tune learning rate carefully."],
            }
        ],
        code_snippet="w = w - lr * grad",
        complexity="- **Cost**: O(N * D) per batch",
    )
    assert ok is True
    assert out_pdf.exists() and out_pdf.stat().st_size > 1000
    assert out_pdf.read_bytes().startswith(b"%PDF-")


def test_extractive_fallbacks_are_grounded_in_actual_lecture():
    segs = [
        {"chunk_id": "c1", "start_sec": 0.0, "end_sec": 40.0, "time_str": "00:00", "text": "Thermodynamics studies heat transfer and entropy in closed systems."},
        {"chunk_id": "c2", "start_sec": 40.0, "end_sec": 80.0, "time_str": "00:40", "text": "The second law states total entropy never decreases for isolated processes."},
    ]
    chaps = [
        {"chapter_id": "chap_01", "title": "Entropy & Heat", "start_sec": 0.0, "end_sec": 40.0, "time_str": "00:00", "summary": segs[0]["text"]},
        {"chapter_id": "chap_02", "title": "Second Law", "start_sec": 40.0, "end_sec": 80.0, "time_str": "00:40", "summary": segs[1]["text"]},
    ]
    with patch("backend.app.services.rag_synthesizer._call_llm", return_value=("", None)):
        notes = generate_lecture_study_notes("phys01", "Thermodynamics 101", segs, chaps, style="detailed")
        assert notes["is_fallback"] is True
        assert notes["source"] == "extractive_fallback"
        assert "entropy" in notes["sections"][0]["box"].lower()

        quiz = generate_lecture_quiz("phys01", "Thermodynamics 101", segs, chaps)
        assert len(quiz) == 2
        assert "Binary Tree" not in str(quiz)
        assert "entropy" in str(quiz).lower()

        cards = generate_lecture_flashcards("phys01", "Thermodynamics 101", segs, chaps)
        assert len(cards) == 2
        assert cards[0]["front"] == "Entropy & Heat"


def test_language_adapter_gracefully_handles_missing_key():
    notes = {"title": "Demo", "summary": "Hello", "sections": [{"heading": "H", "box": "B", "points": ["P"], "time_str": "00:00"}]}
    with patch("backend.app.services.language_adapter.get_groq_api_key", return_value=""):
        res = adapt_notes_language("vid1", "detailed", notes, target_lang="hi")
        assert res["language"] == "en"
        assert res["translation_fallback"] is True


def test_generate_pdf_study_notes_structure():
    raw = [{"page": 1, "text": "Linear Algebra\nDefinition: A vector space is closed under addition."}]
    res = generate_pdf_study_notes("Linear Algebra", raw, style="detailed")
    assert res["source"] == "pdf_extraction"
    assert res["sections"][0]["time_str"] == "p.1"
    assert os.linesep or True


def test_pdf_normalizes_double_bullets_and_skips_timestamp_boxes():
    from backend.app.services.pdf_exporter import _is_meaningful_box, _normalize_point

    assert _is_meaningful_box("") is False
    assert _is_meaningful_box("00:04 - 01:38") is False
    assert _is_meaningful_box("[02:15]") is False
    assert _is_meaningful_box("Use a LIFO stack to reverse push order.") is True

    assert _normalize_point("- · Double bullet point") == ("Double bullet point", False)
    assert _normalize_point("↳ Sub step detail") == ("Sub step detail", True)
    assert _normalize_point("• Simple bullet") == ("Simple bullet", False)


def test_export_ruled_notebook_pdf_with_meta_returns_backend_and_flag(tmp_path):
    from backend.app.services.pdf_exporter import export_ruled_notebook_pdf_with_meta

    out_pdf = tmp_path / "meta.pdf"
    backend, warn = export_ruled_notebook_pdf_with_meta(
        output_pdf_path=str(out_pdf),
        title="Gradient Descent",
        summary="Alpha controls step size.",
        sections=[{"time_str": "00:10", "heading": "Intro", "box": "00:00 - 00:10", "points": ["- · Clean point", "↳ Sub point"]}],
    )
    assert backend in ("chromium", "reportlab")
    assert isinstance(warn, bool)
    assert out_pdf.exists() and out_pdf.read_bytes().startswith(b"%PDF-")
