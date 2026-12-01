"""Cases (folders) for chats and documents (IDEAS.md #30)."""
from test_documents import _fill


def _other_headers(client):
    """A second, distinct user: the user_headers fixture is evaluated
    once per test, so unpacking it twice gives the SAME user."""
    import uuid

    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "name": "Other User", "consent": True})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _case(client, headers, title="Дело №1", color="#c41e2a"):
    r = client.post("/api/cases", json={"title": title, "color": color},
                    headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _chat(client, headers, case_id=None):
    body = {"mode": "general"}
    if case_id is not None:
        body["case_id"] = case_id
    r = client.post("/api/chats", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _doc(client, headers, case_id=None):
    slug, answers = _fill(client, headers)
    body = {"template_slug": slug, "answers": answers}
    if case_id is not None:
        body["case_id"] = case_id
    r = client.post("/api/documents", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _audit_rows(action):
    from app.db import SessionLocal
    from app.models import AuditLog

    db = SessionLocal()
    try:
        return db.query(AuditLog).filter_by(action=action).all()
    finally:
        db.close()


def test_create_case_defaults(client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/cases", json={}, headers=headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["title"] == "Новое дело"
    assert body["color"] == ""
    assert body["chats_count"] == 0
    assert body["documents_count"] == 0
    assert body["created_at"]


def test_create_case_validation(client, user_headers):
    headers, _ = user_headers
    # Colour must be a hex code (or empty).
    assert client.post("/api/cases", json={"title": "x", "color": "red"},
                       headers=headers).status_code == 422
    assert client.post("/api/cases", json={"title": "x", "color": "#12345"},
                       headers=headers).status_code == 422
    assert client.post("/api/cases", json={"title": "x" * 256},
                       headers=headers).status_code == 422
    r = client.post("/api/cases",
                    json={"title": "  Спор с УК  ", "color": "#A0B1C2"},
                    headers=headers)
    assert r.status_code == 201, r.text
    assert r.json()["title"] == "Спор с УК"
    assert r.json()["color"] == "#A0B1C2"


def test_list_cases_only_own(client, user_headers):
    headers, _ = user_headers
    headers2 = _other_headers(client)
    _case(client, headers, "Моё дело")
    _case(client, headers2, "Чужое дело")
    mine = client.get("/api/cases", headers=headers).json()
    assert [c["title"] for c in mine] == ["Моё дело"]
    theirs = client.get("/api/cases", headers=headers2).json()
    assert [c["title"] for c in theirs] == ["Чужое дело"]


def test_get_case_and_foreign_404(client, user_headers):
    headers, _ = user_headers
    headers2 = _other_headers(client)
    case = _case(client, headers)
    assert client.get(f"/api/cases/{case['id']}",
                      headers=headers).status_code == 200
    assert client.get(f"/api/cases/{case['id']}",
                      headers=headers2).status_code == 404
    assert client.get("/api/cases/999999",
                      headers=headers).status_code == 404


def test_patch_case_rename_and_color(client, user_headers):
    headers, _ = user_headers
    case = _case(client, headers, "Старое", "#111111")
    r = client.patch(f"/api/cases/{case['id']}",
                     json={"title": "Новое", "color": "#00ff00"},
                     headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Новое"
    assert r.json()["color"] == "#00ff00"
    # Empty title and bad colour are rejected, old values stay.
    assert client.patch(f"/api/cases/{case['id']}", json={"title": "   "},
                        headers=headers).status_code == 422
    assert client.patch(f"/api/cases/{case['id']}", json={"color": "blue"},
                        headers=headers).status_code == 422
    assert client.get(f"/api/cases/{case['id']}",
                      headers=headers).json()["title"] == "Новое"


def test_patch_foreign_case_404(client, user_headers):
    headers, _ = user_headers
    headers2 = _other_headers(client)
    case = _case(client, headers)
    assert client.patch(f"/api/cases/{case['id']}", json={"title": "Х"},
                        headers=headers2).status_code == 404


def test_bind_unbind_chat(client, user_headers):
    headers, _ = user_headers
    case = _case(client, headers)
    chat = _chat(client, headers)
    assert chat["case_id"] is None
    r = client.post(f"/api/cases/{case['id']}/chats/{chat['id']}",
                    headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "chat_id": chat["id"],
                        "case_id": case["id"]}
    got = client.get(f"/api/chats/{chat['id']}", headers=headers).json()
    assert got["case_id"] == case["id"]
    # Counts follow the binding.
    assert client.get(f"/api/cases/{case['id']}",
                      headers=headers).json()["chats_count"] == 1
    r = client.delete(f"/api/cases/{case['id']}/chats/{chat['id']}",
                      headers=headers)
    assert r.status_code == 200, r.text
    assert client.get(f"/api/chats/{chat['id']}",
                      headers=headers).json()["case_id"] is None
    # Unbinding a chat that is not in this case is 404.
    assert client.delete(f"/api/cases/{case['id']}/chats/{chat['id']}",
                         headers=headers).status_code == 404


def test_bind_chat_foreign_404(client, user_headers):
    headers, _ = user_headers
    headers2 = _other_headers(client)
    case = _case(client, headers)
    foreign_chat = _chat(client, headers2)
    assert client.post(f"/api/cases/{case['id']}/chats/{foreign_chat['id']}",
                       headers=headers).status_code == 404
    own_chat = _chat(client, headers)
    assert client.post(f"/api/cases/999999/chats/{own_chat['id']}",
                       headers=headers).status_code == 404
    # A foreign case id must not leak through the bind endpoint.
    foreign_case = _case(client, headers2)
    assert client.post(f"/api/cases/{foreign_case['id']}/chats/{own_chat['id']}",
                       headers=headers).status_code == 404


def test_create_chat_inside_case(client, user_headers):
    headers, _ = user_headers
    headers2 = _other_headers(client)
    case = _case(client, headers)
    chat = _chat(client, headers, case_id=case["id"])
    assert chat["case_id"] == case["id"]
    foreign_case = _case(client, headers2)
    r = client.post("/api/chats",
                    json={"mode": "general", "case_id": foreign_case["id"]},
                    headers=headers)
    assert r.status_code == 404


def test_chats_filter_by_case(client, user_headers):
    headers, _ = user_headers
    headers2 = _other_headers(client)
    case = _case(client, headers)
    other = _case(client, headers, "Другое дело")
    in_case = _chat(client, headers, case_id=case["id"])
    _chat(client, headers, case_id=other["id"])
    _chat(client, headers)
    rows = client.get(f"/api/chats?case_id={case['id']}",
                      headers=headers).json()
    assert [c["id"] for c in rows] == [in_case["id"]]
    # Foreign case filter is 404, not an empty list.
    foreign_case = _case(client, headers2)
    assert client.get(f"/api/chats?case_id={foreign_case['id']}",
                      headers=headers).status_code == 404


def test_bind_unbind_document_and_filter(client, user_headers):
    headers, _ = user_headers
    case = _case(client, headers)
    doc = _doc(client, headers)
    assert doc["case_id"] is None
    r = client.post(f"/api/cases/{case['id']}/documents/{doc['id']}",
                    headers=headers)
    assert r.status_code == 200, r.text
    rows = client.get(f"/api/documents?case_id={case['id']}",
                      headers=headers).json()
    assert [d["id"] for d in rows] == [doc["id"]]
    assert client.get(f"/api/cases/{case['id']}",
                      headers=headers).json()["documents_count"] == 1
    r = client.delete(f"/api/cases/{case['id']}/documents/{doc['id']}",
                      headers=headers)
    assert r.status_code == 200, r.text
    assert client.get(f"/api/documents/{doc['id']}",
                      headers=headers).json()["case_id"] is None
    assert client.delete(f"/api/cases/{case['id']}/documents/{doc['id']}",
                         headers=headers).status_code == 404


def test_bind_document_foreign_404(client, user_headers):
    headers, _ = user_headers
    headers2 = _other_headers(client)
    case = _case(client, headers)
    foreign_doc = _doc(client, headers2)
    assert client.post(
        f"/api/cases/{case['id']}/documents/{foreign_doc['id']}",
        headers=headers).status_code == 404


def test_create_document_inside_case(client, user_headers):
    headers, _ = user_headers
    case = _case(client, headers)
    doc = _doc(client, headers, case_id=case["id"])
    assert doc["case_id"] == case["id"]


def test_documents_filter_foreign_case_404(client, user_headers):
    headers, _ = user_headers
    headers2 = _other_headers(client)
    foreign_case = _case(client, headers2)
    assert client.get(f"/api/documents?case_id={foreign_case['id']}",
                      headers=headers).status_code == 404


def test_delete_case_unbinds_instead_of_deleting(client, user_headers):
    headers, _ = user_headers
    case = _case(client, headers)
    chat = _chat(client, headers, case_id=case["id"])
    doc = _doc(client, headers, case_id=case["id"])
    r = client.delete(f"/api/cases/{case['id']}", headers=headers)
    assert r.status_code == 200, r.text
    assert client.get(f"/api/cases/{case['id']}",
                      headers=headers).status_code == 404
    # The chat and the document survive, only unlinked.
    assert client.get(f"/api/chats/{chat['id']}",
                      headers=headers).json()["case_id"] is None
    assert client.get(f"/api/documents/{doc['id']}",
                      headers=headers).json()["case_id"] is None
    assert client.get("/api/cases", headers=headers).json() == []


def test_delete_foreign_case_404(client, user_headers):
    headers, _ = user_headers
    headers2 = _other_headers(client)
    case = _case(client, headers)
    assert client.delete(f"/api/cases/{case['id']}",
                         headers=headers2).status_code == 404


def test_cases_require_auth(client, user_headers):
    headers, _ = user_headers
    case = _case(client, headers)
    client.cookies.clear()
    assert client.get("/api/cases").status_code == 401
    assert client.post("/api/cases",
                       json={"title": "x"}).status_code == 401
    assert client.get(f"/api/cases/{case['id']}").status_code == 401
    assert client.patch(f"/api/cases/{case['id']}",
                        json={"title": "x"}).status_code == 401
    assert client.delete(f"/api/cases/{case['id']}").status_code == 401


def test_case_mutations_audit_logged(client, user_headers):
    headers, _ = user_headers
    case = _case(client, headers)
    chat = _chat(client, headers)
    client.patch(f"/api/cases/{case['id']}", json={"title": "Новое"},
                 headers=headers)
    client.post(f"/api/cases/{case['id']}/chats/{chat['id']}",
                headers=headers)
    client.delete(f"/api/cases/{case['id']}/chats/{chat['id']}",
                  headers=headers)
    client.delete(f"/api/cases/{case['id']}", headers=headers)
    assert _audit_rows("case.create")
    assert _audit_rows("case.update")
    assert _audit_rows("case.bind_chat")
    assert _audit_rows("case.unbind_chat")
    assert _audit_rows("case.delete")
    rows = _audit_rows("case.create")
    assert str(case["id"]) in [r.entity_id for r in rows]
