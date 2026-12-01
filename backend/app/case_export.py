"""Export a whole case (matter) to PDF (IDEAS.md #34).

Builds on the chat PDF export (#18): one case file with every
consultation in the case (chronological, with sources — rendered by
the shared _append_messages, so a consultation looks the same here
as in its own export) plus the list of the case's documents.

Escaping is the same as in chat_export: every piece of user text
(case/chat titles, message text) goes through _esc() before it
reaches ReportLab Paragraph markup.
"""
from datetime import datetime

from .chat_export import (GENERATED_DIR, _append_messages, _esc, _fmt_dt,
                          _make_footer, _styles)

__all__ = ["GENERATED_DIR", "build_case_pdf"]

_STATUS_LABELS = {"active": "активный", "trash": "в корзине"}


def build_case_pdf(case, chats, documents, path: str) -> str:
    """Render the whole case to a PDF file.

    `case` is a Case row; `chats` is a list of (chat, messages,
    attachments) tuples in the order they should appear;
    `documents` is a list of Document rows. Returns the path. An
    empty case still yields a valid PDF with a note that there is
    nothing in it yet.
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    styles, fname = _styles()
    total_messages = sum(len(messages) for _chat, messages, _att in chats)
    story = [
        Paragraph(_esc(f"Дело: {case.title or 'Без названия'}"),
                  styles["title"]),
        Paragraph(_esc(f"Создано {_fmt_dt(case.created_at)} · "
                       f"консультаций: {len(chats)} · "
                       f"сообщений: {total_messages} · "
                       f"документов: {len(documents)} · "
                       f"экспортировано "
                       f"{datetime.now().strftime('%d.%m.%Y %H:%M')}"),
                  styles["meta"]),
    ]
    if not chats and not documents:
        story.append(Paragraph("В деле пока нет консультаций и документов.",
                               styles["body"]))
    if chats:
        story.append(Paragraph("Консультации", styles["section"]))
    for chat, messages, attachments in chats:
        is_lawyer = getattr(chat, "mode", "general") == "lawyer"
        mode_label = "Чат с юристом" if is_lawyer else "Обычный чат"
        assistant_label = "Юрист" if is_lawyer else "Ассистент"
        story.append(Paragraph(
            _esc(f"{chat.title or 'Диалог'} · {mode_label} · "
                 f"сообщений: {len(messages)}"),
            styles["role"]))
        if not messages:
            story.append(Paragraph("В диалоге пока нет сообщений.",
                                   styles["body"]))
        _append_messages(story, messages, styles, assistant_label,
                         attachments=attachments)
    if documents:
        story.append(Paragraph("Документы", styles["section"]))
        for doc in documents:
            status = _STATUS_LABELS.get(getattr(doc, "status", ""),
                                        getattr(doc, "status", "") or "—")
            template = getattr(doc, "template_slug", "") or "без шаблона"
            story.append(Paragraph(
                _esc(f"— {doc.title or 'Без названия'} · {template} · "
                     f"версия {getattr(doc, 'current_version', 1)} · "
                     f"{status} · создан {_fmt_dt(doc.created_at)}"),
                styles["body"]))
    SimpleDocTemplate(path, pagesize=A4, topMargin=50, bottomMargin=50,
                      leftMargin=60, rightMargin=60).build(
        story, onFirstPage=_make_footer(fname),
        onLaterPages=_make_footer(fname))
    return path
