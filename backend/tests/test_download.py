"""Signed download links (C-07)."""
import uuid

from app import downloads


def _make_doc(client, headers):
    templates = client.get("/api/templates", headers=headers).json()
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
    r = client.post("/api/documents",
                    json={"template_slug": tpl["slug"], "answers": answers},
                    headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _other_user(client):
    email = f"dl-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123", "consent": True})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()["user"]["id"]


def test_download_without_signature_403(client, user_headers):
    headers, _ = user_headers
    doc_id = _make_doc(client, headers)
    r = client.get(f"/api/documents/{doc_id}/download?format=docx",
                   headers=headers)
    assert r.status_code == 403


def test_download_expired_410(client, user_headers):
    headers, _ = user_headers
    doc_id = _make_doc(client, headers)
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    user = db.query(User).filter_by(email=user_headers[1]).first()
    uid = user.id
    db.close()
    url = downloads.signed_url(doc_id, uid, "docx", ttl=-10)
    r = client.get(url, headers=headers)
    assert r.status_code == 410


def test_download_foreign_signature_403(client, user_headers):
    headers, _ = user_headers
    doc_id = _make_doc(client, headers)
    other_headers, other_id = _other_user(client)
    url = downloads.signed_url(doc_id, other_id, "docx")
    r = client.get(url, headers=headers)
    assert r.status_code == 403


def test_download_valid_link_200(client, user_headers):
    headers, _ = user_headers
    doc_id = _make_doc(client, headers)
    r = client.post(f"/api/documents/{doc_id}/download-link?format=docx",
                    headers=headers)
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    r = client.get(url, headers=headers)
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers.get("content-disposition", "")
    assert len(r.content) > 100
    # PDF too
    r = client.post(f"/api/documents/{doc_id}/download-link?format=pdf",
                    headers=headers)
    r = client.get(r.json()["url"], headers=headers)
    assert r.status_code == 200
    assert r.content[:4] == b"%PDF"
