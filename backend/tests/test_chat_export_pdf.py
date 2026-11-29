"""Chat export to PDF (IDEAS.md #18).

GET /api/chats/{id}/export-pdf returns the whole consultation as a
PDF: user questions, assistant answers, sources. Owner only.
"""
import io
import json
import uuid

import pytest
from conftest import make_chat


def _seed_messages(email, chat_id, rows):
    """Insert Message rows straight into the DB (no LLM calls)."""
    from app.db import SessionLocal
    from app.models import Message, User

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email.lower()).first()
        assert user is not None
        for role, content, sources in rows:
            db.add(Message(chat_id=chat_id, role=role, content=content,
                           sources_json=json.dumps(sources or [],
                                                   ensure_ascii=False)))
        db.commit()
        return [m.id for m in db.query(Message).filter_by(chat_id=chat_id)
                .order_by(Message.id).all()]
    finally:
        db.close()


def _other_user_headers(client):
    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "name": "Other User", "consent": True})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _pdf_text(body: bytes) -> str:
    """Extracted text of a PDF response (pypdf is a declared dep)."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(body))
    assert len(reader.pages) >= 1
    return "\n".join((p.extract_text() or "") for p in reader.pages)


def _lawyer_chat(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    return headers, email, chat_id


def test_export_owner_gets_valid_pdf(client, user_headers):
    headers, email, chat_id = _lawyer_chat(client, user_headers)
    _seed_messages(email, chat_id, [
        ("user", "Могут ли меня уволить во время отпуска?", []),
        ("assistant", "Нет, увольнение по инициативе работодателя "
                      "в период отпуска запрещено.",
         [{"act": "Трудовой кодекс РФ", "article": "81",
           "part": "", "edition_date": "",
           "url": "https://www.consultant.ru/document/cons_doc_LAW_34683/",
           "title": "Трудовой кодекс РФ — ст. 81"}]),
    ])
    r = client.get(f"/api/chats/{chat_id}/export-pdf", headers=headers)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content.startswith(b"%PDF"), "not a PDF"
    assert len(r.content) > 1000
    assert f"chat_{chat_id}_" in r.headers.get("content-disposition", "")
    assert r.headers["content-disposition"].endswith('.pdf"')
    text = _pdf_text(r.content)
    assert "Могут ли меня уволить во время отпуска?" in text
    assert "увольнение по инициативе работодателя" in text
    assert "Трудовой кодекс РФ" in text
    assert "81" in text
    assert "Юрист" in text


def test_export_general_mode_labels_assistant(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "general")
    _seed_messages(email, chat_id, [
        ("user", "Привет", []),
        ("assistant", "Здравствуйте!", []),
    ])
    r = client.get(f"/api/chats/{chat_id}/export-pdf", headers=headers)
    assert r.status_code == 200, r.text
    text = _pdf_text(r.content)
    assert "Ассистент" in text
    assert "Юрист" not in text


def test_export_foreign_chat_404(client, user_headers):
    _headers, _email, chat_id = _lawyer_chat(client, user_headers)
    r = client.get(f"/api/chats/{chat_id}/export-pdf",
                   headers=_other_user_headers(client))
    assert r.status_code == 404


def test_export_missing_chat_404(client, user_headers):
    headers, _email = user_headers
    r = client.get("/api/chats/999999/export-pdf", headers=headers)
    assert r.status_code == 404


def test_export_unauthenticated_401(client, user_headers):
    _headers, _email, chat_id = _lawyer_chat(client, user_headers)
    client.cookies.clear()  # no cookie: Bearer-only client
    r = client.get(f"/api/chats/{chat_id}/export-pdf")
    assert r.status_code == 401


def test_export_empty_chat_is_valid_pdf(client, user_headers):
    headers, _email, chat_id = _lawyer_chat(client, user_headers)
    r = client.get(f"/api/chats/{chat_id}/export-pdf", headers=headers)
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    text = _pdf_text(r.content)
    assert "пока нет сообщений" in text


def test_export_escapes_angle_brackets(client, user_headers):
    """ReportLab Paragraph treats <...> as markup: unescaped text
    with angle brackets breaks generation (or injects formatting).
    The export must render it literally."""
    headers, email, chat_id = _lawyer_chat(client, user_headers)
    _seed_messages(email, chat_id, [
        ("user", 'Сравните: a < b и c > d, тег <span> и & "кавычки"', []),
        ("assistant", "В тексте есть <b>жирный</b> фрагмент.", []),
    ])
    r = client.get(f"/api/chats/{chat_id}/export-pdf", headers=headers)
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    text = _pdf_text(r.content)
    assert "a < b" in text
    assert "c > d" in text
    assert "<span>" in text
    assert "<b>жирный</b>" in text
