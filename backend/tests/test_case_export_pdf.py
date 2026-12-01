"""Case export to PDF (IDEAS.md #34).

GET /api/cases/{id}/export-pdf returns the whole case as one PDF:
every consultation in the case (chronological, with sources) plus
the list of the case's documents. Owner only.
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
    finally:
        db.close()


def _seed_document(email, case_id, title, template_slug="",
                   status="active", version=1):
    """Insert a Document row straight into the DB."""
    from app.db import SessionLocal
    from app.models import Document, User

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email.lower()).first()
        assert user is not None
        doc = Document(user_id=user.id, case_id=case_id, title=title,
                       template_slug=template_slug, status=status,
                       current_version=version)
        db.add(doc)
        db.commit()
        return doc.id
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


def _make_case(client, headers, title="Увольнение"):
    r = client.post("/api/cases", json={"title": title}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _bind_chat(client, headers, case_id, chat_id):
    r = client.post(f"/api/cases/{case_id}/chats/{chat_id}",
                    headers=headers)
    assert r.status_code == 200, r.text


def _full_case(client, headers, email):
    """Case with a lawyer chat, a general chat and two documents."""
    case_id = _make_case(client, headers)
    lawyer_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, lawyer_id, [
        ("user", "Могут ли меня уволить во время отпуска?", []),
        ("assistant", "Нет, увольнение по инициативе работодателя "
                      "в период отпуска запрещено.",
         [{"act": "Трудовой кодекс РФ", "article": "81",
           "part": "", "edition_date": "",
           "url": "https://www.consultant.ru/document/cons_doc_LAW_34683/",
           "title": "Трудовой кодекс РФ — ст. 81"}]),
    ])
    _bind_chat(client, headers, case_id, lawyer_id)
    general_id = make_chat(client, headers, "general")
    _seed_messages(email, general_id, [
        ("user", "Привет", []),
        ("assistant", "Здравствуйте!", []),
    ])
    _bind_chat(client, headers, case_id, general_id)
    _seed_document(email, case_id, "Претензия работодателю",
                   template_slug="pretenziya-rabotodatelyu")
    _seed_document(email, case_id, "Старый договор", status="trash")
    return case_id


def test_export_owner_gets_valid_pdf(client, user_headers):
    headers, email = user_headers
    case_id = _full_case(client, headers, email)
    r = client.get(f"/api/cases/{case_id}/export-pdf", headers=headers)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content.startswith(b"%PDF"), "not a PDF"
    assert len(r.content) > 1000
    assert f"case_{case_id}_" in r.headers.get("content-disposition", "")
    assert r.headers["content-disposition"].endswith('.pdf"')
    text = _pdf_text(r.content)
    assert "Увольнение" in text
    assert "Консультации" in text
    assert "Могут ли меня уволить во время отпуска?" in text
    assert "увольнение по инициативе работодателя" in text
    assert "Трудовой кодекс РФ" in text
    assert "81" in text
    assert "Привет" in text
    assert "Документы" in text
    assert "Претензия работодателю" in text
    assert "pretenziya-rabotodatelyu" in text
    assert "Старый договор" in text
    assert "в корзине" in text


def test_export_empty_case_is_valid_pdf(client, user_headers):
    headers, _email = user_headers
    case_id = _make_case(client, headers, "Пустое дело")
    r = client.get(f"/api/cases/{case_id}/export-pdf", headers=headers)
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    text = _pdf_text(r.content)
    assert "Пустое дело" in text
    assert "пока нет консультаций и документов" in text


def test_export_unbound_chat_not_included(client, user_headers):
    headers, email = user_headers
    case_id = _make_case(client, headers)
    stray_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, stray_id, [
        ("user", "Секретный вопрос не из дела", []),
    ])
    r = client.get(f"/api/cases/{case_id}/export-pdf", headers=headers)
    assert r.status_code == 200, r.text
    assert "Секретный вопрос не из дела" not in _pdf_text(r.content)


def test_export_foreign_case_404(client, user_headers):
    headers, email = user_headers
    case_id = _full_case(client, headers, email)
    r = client.get(f"/api/cases/{case_id}/export-pdf",
                   headers=_other_user_headers(client))
    assert r.status_code == 404


def test_export_missing_case_404(client, user_headers):
    headers, _email = user_headers
    r = client.get("/api/cases/999999/export-pdf", headers=headers)
    assert r.status_code == 404


def test_export_unauthenticated_401(client, user_headers):
    headers, email = user_headers
    case_id = _full_case(client, headers, email)
    client.cookies.clear()  # no cookie: Bearer-only client
    r = client.get(f"/api/cases/{case_id}/export-pdf")
    assert r.status_code == 401


def test_export_escapes_angle_brackets(client, user_headers):
    """Same ReportLab escaping rule as the chat export (#18): text
    with angle brackets must render literally, not as markup."""
    headers, email = user_headers
    case_id = _make_case(client, headers, "Дело <b>срочное</b>")
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [
        ("user", "Сравните: a < b и тег <span>", []),
    ])
    _bind_chat(client, headers, case_id, chat_id)
    r = client.get(f"/api/cases/{case_id}/export-pdf", headers=headers)
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    text = _pdf_text(r.content)
    assert "Дело <b>срочное</b>" in text
    assert "a < b" in text
    assert "<span>" in text
