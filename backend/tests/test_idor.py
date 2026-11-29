"""IDOR tests (C-04): user B gets 404 (not 403) on user A's resources."""
import uuid

from conftest import make_chat


def _user(client):
    email = f"idor-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123", "consent": True})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _answers_for_template(client, headers):
    templates = client.get("/api/templates", headers=headers).json()
    assert templates, "no templates seeded"
    tpl = templates[0]
    answers = {}
    for f in tpl["fields"]:
        if not f["required"]:
            continue
        t = f["type"]
        if t == "date":
            answers[f["key"]] = "27.11.2026"
        elif t == "sum":
            answers[f["key"]] = "1000"
        elif t == "inn":
            answers[f["key"]] = "7707083893"
        elif t == "email":
            answers[f["key"]] = "test@example.com"
        elif t == "phone":
            answers[f["key"]] = "+7 900 123-45-67"
        else:
            answers[f["key"]] = "Тест"
    return tpl["slug"], answers


def test_chat_idor(client):
    a, b = _user(client), _user(client)
    chat_id = make_chat(client, a, "lawyer")
    for url in (f"/api/chats/{chat_id}",
                f"/api/chats/{chat_id}/messages"):
        assert client.get(url, headers=b).status_code == 404
    assert client.post(f"/api/chats/{chat_id}/messages",
                       json={"content": "hi", "stream": False},
                       headers=b).status_code == 404
    assert client.delete(f"/api/chats/{chat_id}", headers=b).status_code == 404


def test_document_idor(client):
    a, b = _user(client), _user(client)
    slug, answers = _answers_for_template(client, a)
    r = client.post("/api/documents",
                    json={"template_slug": slug, "answers": answers}, headers=a)
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]
    assert client.get(f"/api/documents/{doc_id}", headers=b).status_code == 404
    assert client.post(f"/api/documents/{doc_id}/download-link",
                       headers=b).status_code == 404
    assert client.delete(f"/api/documents/{doc_id}", headers=b).status_code == 404


def test_admin_forbidden_for_user(client, user_headers):
    headers, _ = user_headers
    assert client.get("/api/admin/stats", headers=headers).status_code == 403
    assert client.get("/api/admin/users", headers=headers).status_code == 403
    assert client.get("/api/settings/admin", headers=headers).status_code == 403
    assert client.get("/api/prompts", headers=headers).status_code == 403


def test_support_cannot_see_message_content(client, admin_headers):
    # make a support user directly in the DB
    from app.db import SessionLocal
    from app.models import User
    from app.auth import hash_password

    db = SessionLocal()
    email = f"support-{uuid.uuid4().hex[:8]}@example.com"
    db.add(User(email=email, password_hash=hash_password("StrongPass123"),
                name="Support", role="support"))
    db.commit()
    db.close()
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123", "consent": True})
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    # support can read quality queue but without message text
    r = client.get("/api/admin/quality", headers=headers)
    assert r.status_code == 200
    for item in r.json():
        assert "content" not in item
        assert "question" not in item
    # but support cannot access admin-only stats
    assert client.get("/api/admin/stats", headers=headers).status_code == 403
