"""Regression tests for the QA-findings fixes (feature/qa-fixes)."""
from app.contracts import format_date_ru
from app.tariffs import get_tariff, limit_exceeded_response
from test_documents import _fill


def test_format_date_ru_iso():
    assert format_date_ru("2026-11-28") == "28 ноября 2026 г."


def test_format_date_ru_dotted():
    assert format_date_ru("28.11.2026") == "28 ноября 2026 г."
    assert format_date_ru("01.03.2026") == "1 марта 2026 г."


def test_format_date_ru_passthrough():
    assert format_date_ru("не дата") == "не дата"
    assert format_date_ru("") == ""


def test_limit_docs_message_has_number():
    msg = limit_exceeded_response(get_tariff("free"), "docs")["message"]
    assert "1 в месяц" in msg
    assert "документов." not in msg.replace("документов:", "")


def test_limit_lawyer_message_has_number():
    msg = limit_exceeded_response(get_tariff("free"), "lawyer")["message"]
    assert "10 в день" in msg


def test_me_returns_is_admin_for_admin(client, admin_headers):
    r = client.get("/api/auth/me", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["is_admin"] is True
    assert r.json()["role"] == "admin"


def test_me_returns_is_admin_false_for_user(client, user_headers):
    headers, _ = user_headers
    r = client.get("/api/auth/me", headers=headers)
    assert r.status_code == 200
    assert r.json()["is_admin"] is False


def test_duplicate_register_bypasses_rate_limit(client, user_headers,
                                                monkeypatch):
    """CORRECTED (review LOW, fix-auth-limits): the old test asserted
    that a duplicate email BYPASSES the register rate limit and gets a
    clear "уже существует" 400. That exemption enabled fast email
    enumeration, so it was removed: a duplicate registration is now
    rate-limited like any other attempt (429 when the limit is
    exhausted) and the message no longer confirms the email is taken.
    """
    _, email = user_headers
    monkeypatch.setattr("app.main.REGISTER_LIMIT", (0, 3600))
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "name": "Dup", "consent": True})
    assert r.status_code == 429, r.text


def test_new_register_still_rate_limited(client, monkeypatch):
    monkeypatch.setattr("app.main.REGISTER_LIMIT", (0, 3600))
    r = client.post("/api/auth/register",
                    json={"email": "brand-new@example.com",
                          "password": "StrongPass123", "name": "New",
                          "consent": True})
    assert r.status_code == 429, r.text


def test_documents_list_has_name_type_version(client, user_headers):
    headers, _ = user_headers
    slug, answers = _fill(client, headers)
    r = client.post("/api/documents",
                    json={"template_slug": slug, "answers": answers},
                    headers=headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"], body
    assert body["type"], body
    assert body["version"] == 1
    r = client.get("/api/documents", headers=headers)
    assert r.status_code == 200
    item = r.json()[0]
    assert item["name"] and item["type"] and item["version"] == 1


def test_mock_chat_message_is_demo_without_model_tokens(client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/chats", json={"mode": "general"}, headers=headers)
    chat_id = r.json()["id"]
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "Привет", "stream": False},
                    headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["model"] == "demo"
    assert r.json()["tokens"] == 0
