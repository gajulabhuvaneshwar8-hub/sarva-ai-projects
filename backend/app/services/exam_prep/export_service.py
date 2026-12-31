"""ReportLab PDF export with Unicode Telugu font detection (Nirmala.ttc / NotoSansTelugu)."""

from io import BytesIO
import logging
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

logger = logging.getLogger(__name__)

_FONT_REGISTERED_NAME = "SarvaUnicode"
_FONT_CHECKED = False
_FONT_AVAILABLE = False

_CANDIDATE_FONTS: list[tuple[str, int | None]] = [
    (r"C:\Windows\Fonts\Nirmala.ttc", 0),
    (r"C:\Windows\Fonts\gautami.ttf", None),
    ("/usr/share/fonts/truetype/noto/NotoSansTelugu-Regular.ttf", None),
    ("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", None),
]


def ensure_unicode_font() -> tuple[str, bool]:
    """Register a Telugu-capable Unicode font if available on host.

    Returns (font_name, telugu_font_available).
    """
    global _FONT_CHECKED, _FONT_AVAILABLE
    if _FONT_CHECKED:
        return (_FONT_REGISTERED_NAME if _FONT_AVAILABLE else "Helvetica"), _FONT_AVAILABLE

    _FONT_CHECKED = True
    for font_path, subfont_idx in _CANDIDATE_FONTS:
        p = Path(font_path)
        if not p.exists():
            continue
        try:
            if subfont_idx is not None:
                pdfmetrics.registerFont(TTFont(_FONT_REGISTERED_NAME, str(p), subfontIndex=subfont_idx))
            else:
                pdfmetrics.registerFont(TTFont(_FONT_REGISTERED_NAME, str(p)))
            _FONT_AVAILABLE = True
            logger.info("Registered Unicode PDF font: %s", p.name)
            return _FONT_REGISTERED_NAME, True
        except Exception as exc:
            logger.warning("Could not register font %s: %s", p.name, type(exc).__name__)

    return "Helvetica", False


def _safe_para(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text or "").replace("\n", "<br/>"), style)


def build_question_bank_pdf(
    *,
    title: str,
    subtitle: str,
    items: list[dict[str, Any]],
    include_answers: bool = True,
) -> tuple[bytes, bool]:
    """Render a question bank, revision notes, or MCQ answer key to PDF bytes.

    Returns (pdf_bytes, telugu_font_available).
    """
    font_name, has_telugu = ensure_unicode_font()
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
        title=title,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("SarvaTitle", parent=styles["Title"], fontName=font_name, fontSize=16, leading=20)
    sub_style = ParagraphStyle("SarvaSub", parent=styles["Normal"], fontName=font_name, fontSize=9.5, leading=13)
    q_style = ParagraphStyle("SarvaQ", parent=styles["Heading3"], fontName=font_name, fontSize=11, leading=15, spaceBefore=8)
    body_style = ParagraphStyle("SarvaBody", parent=styles["Normal"], fontName=font_name, fontSize=9.5, leading=14)
    meta_style = ParagraphStyle("SarvaMeta", parent=styles["Normal"], fontName=font_name, fontSize=8.5, leading=12)

    story = [
        _safe_para(title, title_style),
        _safe_para(subtitle, sub_style),
    ]
    if not has_telugu:
        story.append(
            _safe_para(
                "Note: No Telugu Unicode font was found on this server; Telugu script characters may not display cleanly in PDF export.",
                meta_style,
            )
        )
    story.append(Spacer(1, 0.4 * cm))

    for idx, q in enumerate(items, start=1):
        marks_str = f" [{q.get('marks')} marks]" if q.get("marks") else ""
        prio_str = f" | {q.get('priority')}" if q.get("priority") else ""
        story.append(_safe_para(f"Q{idx}. {q.get('question_text', '')}{marks_str}{prio_str}", q_style))

        opts = q.get("options") or q.get("options_json") or []
        if opts:
            for opt in opts:
                story.append(_safe_para(str(opt), body_style))

        if include_answers:
            if q.get("correct_option"):
                story.append(_safe_para(f"Correct Answer: {q['correct_option']}", meta_style))
            ans_en = q.get("answer_english") or q.get("model_answer_english")
            ans_te = q.get("answer_telugu") or q.get("model_answer_telugu")
            if ans_en:
                story.append(_safe_para(f"English: {ans_en}", body_style))
            if ans_te:
                story.append(_safe_para(f"Telugu: {ans_te}", body_style))

        src_parts = [p for p in [q.get("source_document_name"), f"Page {q['source_page_number']}" if q.get("source_page_number") else None, q.get("source_section")] if p]
        if src_parts:
            story.append(_safe_para("Source: " + " · ".join(src_parts), meta_style))
        story.append(Spacer(1, 0.25 * cm))

    doc.build(story)
    return buf.getvalue(), has_telugu


def build_attempt_result_pdf(
    *,
    test_title: str,
    objective_score: float,
    descriptive_score: float,
    total_score: float,
    max_score: float,
    weak_topics: list[str],
    evaluations: list[dict[str, Any]],
) -> tuple[bytes, bool]:
    """Export mock-test results and explanations to PDF bytes."""
    font_name, has_telugu = ensure_unicode_font()
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
        title=f"{test_title} — Results",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ResTitle", parent=styles["Title"], fontName=font_name, fontSize=16, leading=20)
    body_style = ParagraphStyle("ResBody", parent=styles["Normal"], fontName=font_name, fontSize=9.5, leading=14)
    q_style = ParagraphStyle("ResQ", parent=styles["Heading3"], fontName=font_name, fontSize=10.5, leading=14, spaceBefore=6)

    story = [
        _safe_para(f"Mock Test Results: {test_title}", title_style),
        _safe_para(
            f"Total Score: {total_score} / {max_score} (Objective: {objective_score}, Descriptive: {descriptive_score})",
            body_style,
        ),
        _safe_para(
            "Weak Topics to Revise: " + (", ".join(weak_topics) if weak_topics else "None identified"),
            body_style,
        ),
        _safe_para(
            "Note: AI-assisted descriptive grading is for study practice only, not official university grading.",
            body_style,
        ),
        Spacer(1, 0.35 * cm),
    ]
    for idx, ev in enumerate(evaluations, start=1):
        story.append(
            _safe_para(
                f"Q{idx}. {ev.get('question_text', '')} ({ev.get('score', 0)}/{ev.get('max_score', 0)})",
                q_style,
            )
        )
        story.append(_safe_para(f"Your answer: {ev.get('student_answer') or '(blank)'}", body_style))
        story.append(_safe_para(f"Feedback: {ev.get('feedback') or ''}", body_style))
        if ev.get("model_answer_english"):
            story.append(_safe_para(f"Model (EN): {ev['model_answer_english']}", body_style))
        if ev.get("model_answer_telugu"):
            story.append(_safe_para(f"Model (TE): {ev['model_answer_telugu']}", body_style))
        story.append(Spacer(1, 0.2 * cm))

    doc.build(story)
    return buf.getvalue(), has_telugu
