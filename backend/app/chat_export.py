"""Export a chat consultation to PDF (IDEAS.md #18).

Builds on the same ReportLab engine as the contract PDFs
(contracts.build_pdf / build_report_pdf): A4, DejaVu Serif when
available (Cyrillic), otherwise the built-in Times.

Escaping is the point of this module. ReportLab Paragraph treats
`<...>` as markup, so message text must be escaped first: the code
review (2026-11-29) noted that build_pdf escapes only `&` and
build_report_pdf escapes nothing, so a `<` in a message could break
generation or inject formatting. Here every piece of chat text goes
through _esc() (xml.sax.saxutils.escape, newlines kept as <br/>),
and the tests cover a message full of angle brackets.
"""
import json
import os
from datetime import datetime

from .contracts import GENERATED_DIR  # noqa: F401  (re-exported for callers)


def _esc(text: str) -> str:
    """Escape ReportLab Paragraph markup; keep line breaks."""
    from xml.sax.saxutils import escape

    return escape(text or "").replace("\n", "<br/>")


def _fonts():
    """(regular, bold) font names, DejaVu Serif when present."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
    font_bold = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
    if os.path.exists(font_path):
        pdfmetrics.registerFont(TTFont("Serif", font_path))
        if os.path.exists(font_bold):
            pdfmetrics.registerFont(TTFont("Serif-Bold", font_bold))
        return "Serif", "Serif-Bold"
    return "Times-Roman", "Times-Bold"


def _fmt_dt(value) -> str:
    if not value:
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    return str(value)


def _source_line(source) -> str:
    """One source as a plain line: act — ст. N (url)."""
    if isinstance(source, str):
        return source
    if not isinstance(source, dict):
        return ""
    title = source.get("title") or ""
    if title:
        line = title
    else:
        act = source.get("act") or ""
        article = source.get("article") or ""
        line = f"{act} — ст. {article}" if act or article else ""
    part = source.get("part") or ""
    if part:
        line += f", {part}"
    url = source.get("url") or ""
    if url:
        line += f" ({url})"
    return line.strip()


def _make_footer(font_name: str):
    """Page footer. The font MUST be the Cyrillic-capable one: the
    built-in Helvetica has no Cyrillic glyphs, so 'стр.' rendered as
    black squares (caught by the live E2E check)."""

    def _footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(font_name, 8)
        canvas.setFillGray(0.45)
        canvas.drawCentredString(doc.pagesize[0] / 2, 30,
                                 f"LawyerAI · стр. {doc.page}")
        canvas.restoreState()

    return _footer


def _styles():
    """Shared Paragraph styles for the chat/case PDF exports."""
    from reportlab.lib.styles import ParagraphStyle

    fname, fname_b = _fonts()
    return {
        "title": ParagraphStyle("title", fontName=fname_b, fontSize=16,
                                leading=20, alignment=1, spaceAfter=6),
        "meta": ParagraphStyle("meta", fontName=fname, fontSize=10,
                               leading=14, alignment=1, spaceAfter=12,
                               textColor="#555555"),
        "section": ParagraphStyle("section", fontName=fname_b, fontSize=14,
                                  leading=18, spaceBefore=14, spaceAfter=6),
        "role": ParagraphStyle("role", fontName=fname_b, fontSize=12,
                               leading=15, spaceBefore=10, spaceAfter=4),
        "body": ParagraphStyle("body", fontName=fname, fontSize=11,
                               leading=15, spaceAfter=6),
        "source": ParagraphStyle("source", fontName=fname, fontSize=10,
                                 leading=13, spaceAfter=2,
                                 textColor="#444444"),
    }, fname


def _append_messages(story, messages, styles, assistant_label,
                     attachments=None):
    """Append chronological messages (with sources) to a story list.

    Shared by build_chat_pdf (#18) and build_case_pdf (#34) so one
    consultation renders identically in both exports.
    """
    from reportlab.platypus import Paragraph

    by_msg = {}
    for att in attachments or []:
        by_msg.setdefault(getattr(att, "message_id", None), []).append(att)
    for msg in messages:
        role = "Вы" if msg.role == "user" else assistant_label
        story.append(Paragraph(
            _esc(f"{role} · {_fmt_dt(msg.created_at)}"), styles["role"]))
        for para in (msg.content or "").split("\n"):
            if para.strip():
                story.append(Paragraph(_esc(para), styles["body"]))
        names = [a.filename for a in by_msg.get(msg.id, []) if a.filename]
        if names:
            story.append(Paragraph(
                _esc("Прикреплённые файлы: " + ", ".join(names)),
                styles["source"]))
        if msg.role == "assistant":
            try:
                sources = json.loads(msg.sources_json or "[]")
            except ValueError:
                sources = []
            lines = [_source_line(s) for s in sources]
            lines = [line for line in lines if line]
            if lines:
                story.append(Paragraph("Источники:", styles["source"]))
                for line in lines:
                    story.append(Paragraph(_esc("— " + line),
                                           styles["source"]))
            if getattr(msg, "model", ""):
                story.append(Paragraph(
                    _esc(f"Модель: {msg.model}"), styles["source"]))


def build_chat_pdf(chat, messages, path: str, attachments=None) -> str:
    """Render the whole consultation (chronological) to a PDF file.

    `chat` is a Chat row, `messages` its Message rows in order,
    `attachments` optional ChatAttachment rows (grouped by message).
    Returns the path. An empty chat still yields a valid PDF with a
    note that there are no messages yet.
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    styles, fname = _styles()
    is_lawyer = getattr(chat, "mode", "general") == "lawyer"
    mode_label = "Чат с юристом" if is_lawyer else "Обычный чат"
    assistant_label = "Юрист" if is_lawyer else "Ассистент"

    story = [
        Paragraph(_esc(f"Консультация: {chat.title or 'Диалог'}"),
                  styles["title"]),
        Paragraph(_esc(f"{mode_label} · начат {_fmt_dt(chat.created_at)} · "
                       f"сообщений: {len(messages)} · "
                       f"экспортировано "
                       f"{datetime.now().strftime('%d.%m.%Y %H:%M')}"),
                  styles["meta"]),
    ]
    if not messages:
        story.append(Paragraph("В диалоге пока нет сообщений.",
                               styles["body"]))
    _append_messages(story, messages, styles, assistant_label,
                     attachments=attachments)
    SimpleDocTemplate(path, pagesize=A4, topMargin=50, bottomMargin=50,
                      leftMargin=60, rightMargin=60).build(
        story, onFirstPage=_make_footer(fname),
        onLaterPages=_make_footer(fname))
    return path
