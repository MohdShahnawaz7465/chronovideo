"""ChronoVideo — Ruled Notebook PDF Exporter.

Primary backend: Headless Chrome/Edge (when available locally or inside Docker) for full CSS
and multi-script webfont rendering.
Fallback backend: Pure-Python ReportLab A4 ruled-notebook renderer so PDF export works
reliably on Render / Linux free tier without any browser binary.
"""

import html
import logging
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from typing import Any

logger = logging.getLogger("chronovideo.pdf")

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import Paragraph
except ImportError:  # pragma: no cover
    rl_canvas = None
    pdfmetrics = None
    TTFont = None

_UNICODE_FONT_PATHS = [
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    r"C:\Windows\Fonts\Nirmala.ttf",
    r"C:\Windows\Fonts\arial.ttf",
]
_RL_FONT_CACHE: str | None = None
_RL_FONT_CHECKED = False

_TIMESTAMP_ONLY_RE = re.compile(r"^\s*\[?\d{1,2}:\d{2}(?::\d{2})?(?:\s*[-–—]\s*\d{1,2}:\d{2}(?::\d{2})?)?\]?\s*$")
_BULLET_PREFIX_RE = re.compile(r"^(?:[•·●▪▸\-*]+|\u21b3|->|→)\s*")


def _normalize_point(text: Any) -> tuple[str, bool]:
    """Strips redundant leading bullet markers and detects sub-step lines."""
    raw = str(text or "").strip()
    is_sub = raw.startswith(("↳", "->", "→"))
    cleaned = _BULLET_PREFIX_RE.sub("", raw).strip()
    # Strip a second marker if input had double bullets like "- · text"
    cleaned = _BULLET_PREFIX_RE.sub("", cleaned).strip()
    return cleaned, is_sub


def _is_meaningful_box(box: Any) -> bool:
    """Returns False for empty or timestamp-range-only callout boxes."""
    s = str(box or "").strip()
    if not s or len(s) < 4:
        return False
    return _TIMESTAMP_ONLY_RE.match(s) is None


def _register_unicode_font() -> tuple[str, str, bool]:
    """Registers an available TrueType font for ReportLab if present.

    Returns (regular_font_name, bold_font_name, supports_unicode).
    """
    global _RL_FONT_CACHE, _RL_FONT_CHECKED
    if _RL_FONT_CHECKED:
        if _RL_FONT_CACHE:
            return _RL_FONT_CACHE, _RL_FONT_CACHE, True
        return "Helvetica", "Helvetica-Bold", False

    _RL_FONT_CHECKED = True
    if pdfmetrics is not None and TTFont is not None:
        for path in _UNICODE_FONT_PATHS:
            if os.path.exists(path):
                try:
                    pdfmetrics.registerFont(TTFont("ChronoUnicode", path))
                    _RL_FONT_CACHE = "ChronoUnicode"
                    return "ChronoUnicode", "ChronoUnicode", True
                except Exception as exc:
                    logger.debug("Could not register TTF font %s: %s", path, exc)
    return "Helvetica", "Helvetica-Bold", False


def _has_non_latin_chars(text: str) -> bool:
    return any(ord(ch) > 0x024F for ch in (text or ""))


def _sanitize_for_winansi(text: str) -> str:
    """Replaces characters missing from Helvetica WinAnsi encoding to avoid black boxes."""
    replacements = {
        "→": "»",
        "↳": "›",
        "←": "«",
        "≤": "<=",
        "≥": ">=",
        "≠": "!=",
        "α": "alpha",
        "β": "beta",
        "γ": "gamma",
        "δ": "delta",
        "θ": "theta",
        "λ": "lambda",
        "μ": "mu",
        "σ": "sigma",
        "∇": "grad ",
        "∑": "sum",
        "∈": "in",
        "∞": "inf",
        "×": "x",
        "−": "-",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text

BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "google-chrome",
    "chromium",
    "chromium-browser",
    "chrome",
    "msedge",
]

GOOGLE_FONTS_URL = (
    "https://fonts.googleapis.com/css2?"
    "family=Inter:wght@400;500;600;700"
    "&family=Kalam:wght@400;700"
    "&family=JetBrains+Mono:wght@400;500"
    "&family=Noto+Sans+Devanagari:wght@400;600"
    "&family=Noto+Sans+Bengali:wght@400;600"
    "&family=Noto+Sans+Tamil:wght@400;600"
    "&family=Noto+Sans+Telugu:wght@400;600"
    "&family=Noto+Sans+JP:wght@400;600"
    "&display=swap"
)


def find_headless_browser() -> str | None:
    """Finds available Chrome/Chromium/Edge executable for headless PDF rendering."""
    for path in BROWSER_CANDIDATES:
        if os.path.isabs(path) and os.path.exists(path):
            return path
        found = shutil.which(path)
        if found:
            return found
    return None


def get_available_pdf_backend() -> str:
    """Reports active PDF rendering backend."""
    if find_headless_browser():
        return "chromium"
    if rl_canvas is not None:
        return "reportlab"
    return "none"


def format_inline_markdown(text: str) -> str:
    """Safely escapes HTML first, then formats **bold**, *italic*, and `code`."""
    if not text:
        return ""
    escaped = html.escape(str(text))
    escaped = re.sub(
        r"\*\*(.+?)\*\*",
        r'<strong style="color:#0f172a; font-weight:700;">\1</strong>',
        escaped,
    )
    escaped = re.sub(r"(?<!\*)\*([^\*\n]+?)\*(?!\*)", r"<em>\1</em>", escaped)
    escaped = re.sub(
        r"`([^`]+)`",
        r'<code style="background:#f1f5f9; color:#ea580c; padding:1px 5px; '
        r"border-radius:3px; font-family:'JetBrains Mono', monospace; font-size:12px;\">\1</code>",
        escaped,
    )
    return escaped


def _plain_to_rl_markup(text: str, supports_unicode: bool = True) -> str:
    """Escapes text for ReportLab Paragraph and applies minimal bold/italic markup."""
    raw = str(text or "")
    if not supports_unicode:
        raw = _sanitize_for_winansi(raw)
    escaped = html.escape(raw)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^\*\n]+?)\*(?!\*)", r"<i>\1</i>", escaped)
    escaped = re.sub(r"`([^`]+)`", r'<font name="Courier" color="#c2410c">\1</font>', escaped)
    return escaped


def build_ruled_notebook_html(
    title: str,
    instructor: str = "Technical Course",
    style_label: str = "Detailed Notebook",
    summary: str = "",
    sections: list[dict[str, Any]] | None = None,
    code_snippet: str = "",
    complexity: str = "",
) -> str:
    """Builds printable A4 HTML styled like a physical ruled spiral notebook."""
    sections = sections or []
    date_str = datetime.now().strftime("%d %b %Y")

    sections_html: list[str] = []
    for idx, sec in enumerate(sections):
        t_badge = str(sec.get("time_str", "00:00"))
        heading = str(sec.get("heading", f"Topic {idx + 1}"))
        box = str(sec.get("box", ""))
        points = sec.get("points", [])

        box_html = ""
        if _is_meaningful_box(box):
            box_html = f'<div class="callout-box"><strong>KEY CONCEPT:</strong> {format_inline_markdown(box)}</div>'

        li_items: list[str] = []
        for pt in points:
            clean, is_sub = _normalize_point(pt)
            if not clean:
                continue
            formatted = format_inline_markdown(clean)
            if is_sub:
                li_items.append(f'<li class="sub-point"><span class="sym">↳</span><span>{formatted}</span></li>')
            else:
                li_items.append(f'<li><span class="sym">•</span><span>{formatted}</span></li>')

        sections_html.append(
            f"""
        <div class="note-section">
            <div class="section-title-row">
                <span class="timestamp-badge">[{html.escape(t_badge)}]</span>
                <span class="section-heading">{html.escape(heading)}</span>
            </div>
            {box_html}
            <ul class="points-list">
                {"".join(li_items)}
            </ul>
        </div>"""
        )

    code_html = ""
    if code_snippet:
        code_html = f"""
        <div class="note-section code-section">
            <div class="section-title-row">
                <span class="section-heading" style="color:#b91c1c; text-decoration-color:#ea580c;">Implementation Code</span>
            </div>
            <pre class="code-box"><code>{html.escape(code_snippet.strip())}</code></pre>
        </div>"""

    comp_html = ""
    if complexity:
        comp_body = format_inline_markdown(complexity).replace("\n", "<br>")
        comp_html = f"""
        <div class="note-section">
            <div class="callout-box" style="background:#fef3c7; border-left:3.5px solid #d97706; color:#92400e;">
                <strong>COMPLEXITY ANALYSIS:</strong><br>{comp_body}
            </div>
        </div>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>{html.escape(title)} — ChronoVideo Ruled Notes</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="{GOOGLE_FONTS_URL}" rel="stylesheet">
<style>
  @page {{ size: A4 portrait; margin: 10mm 12mm; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: #fffef9;
    color: #1e3a8a;
    font-family: 'Kalam', 'Noto Sans Devanagari', 'Noto Sans Bengali', 'Noto Sans Tamil',
                 'Noto Sans Telugu', 'Noto Sans JP', 'Inter', sans-serif;
    font-size: 15px;
    line-height: 29px;
    -webkit-print-color-adjust: exact !important;
    print-color-adjust: exact !important;
  }}
  .notebook-page {{
    position: relative;
    background-color: #fffef9;
    background-image:
      linear-gradient(to right, transparent 58px, #f87171 58px, #f87171 60px, transparent 60px),
      repeating-linear-gradient(to bottom, transparent 0, transparent 28px, #dbeafe 28px, #dbeafe 29px);
    padding: 12px 18px 24px 76px;
    min-height: 100vh;
  }}
  .binder-hole {{
    position: absolute; left: 20px; width: 17px; height: 17px; border-radius: 50%;
    background: #e2e8f0; border: 1.5px solid #cbd5e1;
  }}
  .hole-1 {{ top: 40px; }} .hole-2 {{ top: 25%; }} .hole-3 {{ top: 50%; }} .hole-4 {{ top: 75%; }} .hole-5 {{ bottom: 40px; }}
  .notebook-header {{
    border-bottom: 2.5px solid #2563eb; padding-bottom: 8px; margin-bottom: 16px;
    display: flex; justify-content: space-between; align-items: flex-end; font-family: 'Inter', sans-serif;
  }}
  .brand-tag {{ font-size: 11px; font-weight: 700; color: #ea580c; letter-spacing: 0.05em; text-transform: uppercase; }}
  .doc-title {{ font-size: 19px; font-weight: 700; color: #0f172a; line-height: 1.25; max-width: 500px; }}
  .meta-badges {{ text-align: right; font-size: 11.5px; color: #64748b; }}
  .mode-pill {{
    display: inline-block; background: #e0f2fe; color: #0369a1; border: 1px solid #bae6fd;
    font-weight: 600; padding: 2px 10px; border-radius: 999px; font-size: 11px; margin-bottom: 4px;
  }}
  .summary-text {{ font-size: 14.5px; color: #1e40af; font-style: italic; margin-bottom: 16px; line-height: 27px; }}
  .note-section {{ margin-bottom: 18px; break-inside: avoid; page-break-inside: avoid; }}
  .section-title-row {{ display: flex; align-items: center; gap: 8px; margin-bottom: 4px; break-after: avoid; }}
  .timestamp-badge {{
    font-family: 'JetBrains Mono', monospace; font-size: 11.5px; font-weight: 600;
    background: #fef08a; border: 1px solid #facc15; color: #854d0e;
    padding: 1px 7px; border-radius: 4px; line-height: 18px; flex-shrink: 0;
  }}
  .section-heading {{
    font-weight: 700; font-size: 18px; color: #1e3a8a; line-height: 28px;
    text-decoration: underline; text-decoration-color: #f87171; text-underline-offset: 4px;
  }}
  .callout-box {{
    background: #eff6ff; border-left: 3.5px solid #3b82f6; padding: 6px 12px; margin: 6px 0;
    border-radius: 4px; font-family: 'Inter', 'Noto Sans Devanagari', 'Noto Sans JP', sans-serif;
    font-size: 12.5px; line-height: 20px; color: #1e3a8a;
  }}
  .points-list {{ list-style: none; padding: 0; margin: 4px 0 8px 0; }}
  .points-list li {{ display: flex; gap: 8px; align-items: flex-start; line-height: 28px; font-size: 15px; color: #172554; }}
  .points-list li.sub-point {{ padding-left: 18px; color: #2563eb; font-size: 14px; }}
  .sym {{ color: #ef4444; font-weight: 700; flex-shrink: 0; }}
  .code-box {{
    background: #f8fafc; border: 1px solid #cbd5e1; border-left: 3.5px solid #ea580c;
    border-radius: 6px; padding: 10px 14px; font-family: 'JetBrains Mono', monospace;
    font-size: 11.5px; line-height: 18px; color: #0f172a; white-space: pre-wrap; margin: 6px 0;
  }}
  .footer-stamp {{
    margin-top: 26px; padding-top: 8px; border-top: 1px dashed #cbd5e1;
    display: flex; justify-content: space-between; font-family: 'Inter', sans-serif; font-size: 10.5px; color: #94a3b8;
  }}
</style>
</head>
<body>
  <div class="notebook-page">
    <div class="binder-hole hole-1"></div>
    <div class="binder-hole hole-2"></div>
    <div class="binder-hole hole-3"></div>
    <div class="binder-hole hole-4"></div>
    <div class="binder-hole hole-5"></div>
    <header class="notebook-header">
      <div>
        <div class="brand-tag">ChronoVideo Lecture Study Notes</div>
        <h1 class="doc-title">{html.escape(title)}</h1>
      </div>
      <div class="meta-badges">
        <div><span class="mode-pill">{html.escape(style_label)}</span></div>
        <div><strong>Source:</strong> {html.escape(instructor)}</div>
        <div><strong>Exported:</strong> {date_str}</div>
      </div>
    </header>
    {f'<p class="summary-text">{format_inline_markdown(summary)}</p>' if summary else ''}
    {"".join(sections_html)}
    {code_html}
    {comp_html}
    <footer class="footer-stamp">
      <span>Generated by ChronoVideo — Video Intelligence &amp; Ruled Study Notes</span>
      <span>A4 Ruled Notebook Edition</span>
    </footer>
  </div>
</body>
</html>"""


def render_html_to_pdf(html_content: str, output_pdf_path: str) -> bool:
    """Invokes headless Chrome/Chromium/Edge when installed."""
    browser_bin = find_headless_browser()
    if not browser_bin:
        return False

    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tmp_html:
        tmp_html.write(html_content)
        tmp_html_path = tmp_html.name

    try:
        cmd = [
            browser_bin,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            f"--print-to-pdf={output_pdf_path}",
            "--no-pdf-header-footer",
            tmp_html_path,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=25)
        return (
            result.returncode == 0
            and os.path.exists(output_pdf_path)
            and os.path.getsize(output_pdf_path) > 0
        )
    except Exception as exc:
        logger.warning("Headless browser PDF render failed: %s", exc)
        return False
    finally:
        if os.path.exists(tmp_html_path):
            try:
                os.remove(tmp_html_path)
            except OSError:
                pass


def render_ruled_notebook_pdf_reportlab(
    output_pdf_path: str,
    title: str,
    instructor: str = "Technical Course",
    style_label: str = "Detailed Notebook",
    summary: str = "",
    sections: list[dict[str, Any]] | None = None,
    code_snippet: str = "",
    complexity: str = "",
) -> bool:
    """Pure-Python ruled notebook PDF renderer using ReportLab (works on Render/Linux)."""
    if rl_canvas is None:
        return False

    page_w, page_h = A4
    margin_x = 58
    content_x = margin_x + 14
    content_w = page_w - content_x - 30
    line_step = 20

    def draw_page_chrome(c: Any) -> None:
        # Warm cream paper background
        c.setFillColor(colors.HexColor("#fffef9"))
        c.rect(0, 0, page_w, page_h, stroke=0, fill=1)
        # Horizontal blue ruling
        c.setStrokeColor(colors.HexColor("#dbeafe"))
        c.setLineWidth(0.6)
        yy = page_h - 60
        while yy > 40:
            c.line(24, yy, page_w - 24, yy)
            yy -= line_step
        # Red margin line
        c.setStrokeColor(colors.HexColor("#f87171"))
        c.setLineWidth(1.2)
        c.line(margin_x, 24, margin_x, page_h - 24)
        # Binder holes
        c.setFillColor(colors.HexColor("#e2e8f0"))
        c.setStrokeColor(colors.HexColor("#cbd5e1"))
        for frac in (0.12, 0.31, 0.50, 0.69, 0.88):
            c.circle(26, page_h * frac, 7, stroke=1, fill=1)

    c = rl_canvas.Canvas(output_pdf_path, pagesize=A4)
    c.setTitle(f"{title} — ChronoVideo Ruled Notes")
    draw_page_chrome(c)

    font_reg, font_bold, supports_unicode = _register_unicode_font()
    font_italic = font_reg if supports_unicode else "Helvetica-Oblique"

    y = page_h - 46
    c.setFont(font_bold, 8)
    c.setFillColor(colors.HexColor("#ea580c"))
    c.drawString(content_x, y, f"CHRONOVIDEO LECTURE NOTES  •  {style_label.upper()}")
    y -= 18

    title_style = ParagraphStyle("title", fontName=font_bold, fontSize=15, leading=19, textColor=colors.HexColor("#0f172a"))
    meta_style = ParagraphStyle("meta", fontName=font_reg, fontSize=8.5, leading=12, textColor=colors.HexColor("#64748b"))
    summary_style = ParagraphStyle("summary", fontName=font_italic, fontSize=9.5, leading=14, textColor=colors.HexColor("#1e40af"))
    heading_style = ParagraphStyle("heading", fontName=font_bold, fontSize=11.5, leading=15, textColor=colors.HexColor("#1e3a8a"))
    box_style = ParagraphStyle("box", fontName=font_reg, fontSize=9, leading=13, textColor=colors.HexColor("#1e3a8a"))
    bullet_style = ParagraphStyle("bullet", fontName=font_reg, fontSize=9.5, leading=14, textColor=colors.HexColor("#172554"), leftIndent=10)
    code_style = ParagraphStyle("code", fontName="Courier", fontSize=7.5, leading=10.5, textColor=colors.HexColor("#0f172a"))

    def draw_para(para: Paragraph, gap: float = 6) -> None:
        nonlocal y
        _, h = para.wrap(content_w, page_h)
        if y - h < 48:
            c.showPage()
            draw_page_chrome(c)
            y = page_h - 48
        para.drawOn(c, content_x, y - h)
        y -= h + gap

    safe_title = title if supports_unicode else _sanitize_for_winansi(title)
    safe_instructor = instructor if supports_unicode else _sanitize_for_winansi(instructor)
    draw_para(Paragraph(html.escape(safe_title), title_style), gap=3)
    draw_para(
        Paragraph(f"Source: {html.escape(safe_instructor)} &nbsp;|&nbsp; Exported: {datetime.now().strftime('%d %b %Y')}", meta_style),
        gap=8,
    )
    c.setStrokeColor(colors.HexColor("#2563eb"))
    c.setLineWidth(1.5)
    c.line(content_x, y + 3, page_w - 30, y + 3)
    y -= 6

    if summary:
        draw_para(Paragraph(_plain_to_rl_markup(summary, supports_unicode), summary_style), gap=10)

    for idx, sec in enumerate(sections or []):
        ts = html.escape(str(sec.get("time_str", "00:00")))
        raw_heading = str(sec.get("heading", f"Topic {idx + 1}"))
        heading = html.escape(raw_heading if supports_unicode else _sanitize_for_winansi(raw_heading))
        draw_para(
            Paragraph(f'<font name="Courier" color="#854d0e" backColor="#fef08a"> [{ts}] </font> &nbsp;{heading}', heading_style),
            gap=4,
        )
        box = sec.get("box")
        if _is_meaningful_box(box):
            p = Paragraph(f"<b>KEY CONCEPT:</b> {_plain_to_rl_markup(box, supports_unicode)}", box_style)
            _, h = p.wrap(content_w - 14, page_h)
            if y - h < 52:
                c.showPage()
                draw_page_chrome(c)
                y = page_h - 48
            c.setFillColor(colors.HexColor("#eff6ff"))
            c.rect(content_x, y - h - 6, content_w, h + 8, stroke=0, fill=1)
            c.setFillColor(colors.HexColor("#3b82f6"))
            c.rect(content_x, y - h - 6, 3, h + 8, stroke=0, fill=1)
            p.drawOn(c, content_x + 8, y - h - 2)
            y -= h + 12

        for pt in sec.get("points", []):
            clean, is_sub = _normalize_point(pt)
            if not clean:
                continue
            prefix = ("→ " if supports_unicode else "» ") if is_sub else "• "
            draw_para(
                Paragraph(
                    f'<font color="#ef4444"><b>{html.escape(prefix)}</b></font>'
                    f'{_plain_to_rl_markup(clean, supports_unicode)}',
                    bullet_style,
                ),
                gap=3,
            )
        y -= 6

    if code_snippet:
        draw_para(Paragraph('<font color="#b91c1c">Implementation Code</font>', heading_style), gap=4)
        code_raw = code_snippet.strip() if supports_unicode else _sanitize_for_winansi(code_snippet.strip())
        code_html = html.escape(code_raw).replace("\n", "<br/>").replace(" ", "&nbsp;")
        draw_para(Paragraph(code_html, code_style), gap=8)

    if complexity:
        draw_para(
            Paragraph(
                f"<b>COMPLEXITY ANALYSIS:</b><br/>"
                f"{_plain_to_rl_markup(complexity, supports_unicode).replace(chr(10), '<br/>')}",
                box_style,
            ),
            gap=8,
        )

    c.save()
    return os.path.exists(output_pdf_path) and os.path.getsize(output_pdf_path) > 0


def export_ruled_notebook_pdf_with_meta(
    output_pdf_path: str,
    title: str,
    instructor: str = "Technical Course",
    style_label: str = "Detailed Notebook",
    summary: str = "",
    sections: list[dict[str, Any]] | None = None,
    code_snippet: str = "",
    complexity: str = "",
) -> tuple[str, bool]:
    """Exports a ruled notebook PDF and returns (backend_used, unicode_warning)."""
    html_content = build_ruled_notebook_html(
        title=title,
        instructor=instructor,
        style_label=style_label,
        summary=summary,
        sections=sections,
        code_snippet=code_snippet,
        complexity=complexity,
    )
    if render_html_to_pdf(html_content, output_pdf_path):
        return "chromium", False

    logger.info("Using pure-Python ReportLab fallback for ruled PDF export.")
    _, _, supports_unicode = _register_unicode_font()
    combined_text = " ".join(
        [title, summary, code_snippet, complexity]
        + [
            f"{s.get('heading', '')} {s.get('box', '')} {' '.join(str(p) for p in s.get('points', []))}"
            for s in (sections or [])
        ]
    )
    unicode_warning = (not supports_unicode) and _has_non_latin_chars(combined_text)
    if unicode_warning:
        logger.warning("Non-Latin script detected with Helvetica ReportLab fallback; glyphs may be limited.")

    if render_ruled_notebook_pdf_reportlab(
        output_pdf_path=output_pdf_path,
        title=title,
        instructor=instructor,
        style_label=style_label,
        summary=summary,
        sections=sections,
        code_snippet=code_snippet,
        complexity=complexity,
    ):
        return "reportlab", unicode_warning

    raise RuntimeError("No PDF rendering backend available (install Chromium or reportlab).")


def export_ruled_notebook_pdf(
    output_pdf_path: str,
    title: str,
    instructor: str = "Technical Course",
    style_label: str = "Detailed Notebook",
    summary: str = "",
    sections: list[dict[str, Any]] | None = None,
    code_snippet: str = "",
    complexity: str = "",
) -> str:
    """Exports a ruled notebook PDF using Chromium if available, otherwise ReportLab.

    Returns the backend name used ('chromium' or 'reportlab').
    """
    backend, _ = export_ruled_notebook_pdf_with_meta(
        output_pdf_path=output_pdf_path,
        title=title,
        instructor=instructor,
        style_label=style_label,
        summary=summary,
        sections=sections,
        code_snippet=code_snippet,
        complexity=complexity,
    )
    return backend
