"""Tests for the stub-hunt fixes (feature/fix-stubs-backend).

Covers only the new honest behaviour: no silent mock on LLM failure,
honest password reset, consent, settings that actually work, deep-search
tariff gate, billing usage, account purge, /health without mock_mode.
"""
import pytest
from conftest import make_chat


# --- P0: OpenRouter failure with a key is a 503, never a silent mock ---

@pytest.fixture()
def with_openrouter_key(monkeypatch):
    """Simulate a configured OpenRouter key whose upstream is down."""
    monkeypatch.setattr("app.llm.API_KEY", "sk-test-key")

    def _boom(*args, **kwargs):
        raise RuntimeError("upstream 500")

    monkeypatch.setattr("app.llm.chat_complete", _boom)
    return True


def test_lawyer_chat_openrouter_failure_503(client, user_headers,
                                            with_openrouter_key):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "ЖК ст 155", "stream": False},
                    headers=headers)
    assert r.status_code == 503, r.text
    assert "недоступен" in r.text


def test_general_chat_openrouter_failure_503(client, user_headers,
                                             with_openrouter_key):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "привет", "stream": False},
                    headers=headers)
    assert r.status_code == 503, r.text


def test_mock_mode_still_works_without_key(client, user_headers):
    # No key -> mock answers still work (the honest demo mode).
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "ЖК ст 155", "stream": False},
                    headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["model"] == "demo"


# --- P1: deep search is a paid feature ---------------------------------

def test_free_user_deep_downgraded_no_web(client, user_headers):
    headers, _ = user_headers  # free tariff: no deep_search
    chat_id = make_chat(client, headers, "lawyer")
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "ЖК ст 155 до какого числа платить",
                          "depth": "deep", "stream": False},
                    headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["web_search"]["used"] is False
    assert "недоступен на вашем тарифе" in body["content"]


# --- P1: admin prompt versions actually drive the model ---------------

def test_active_prompt_version_used(client, admin_headers):
    from app.db import SessionLocal
    from app.llm import get_system_prompt

    db = SessionLocal()
    try:
        r = client.post("/api/prompts",
                        json={"kind": "lawyer",
                              "text": "ТЫ ТЕСТОВЫЙ ПРОМПТ ЮРИСТА v99"},
                        headers=admin_headers)
        assert r.status_code == 200, r.text
        assert get_system_prompt("lawyer", db) == \
            "ТЫ ТЕСТОВЫЙ ПРОМПТ ЮРИСТА v99"
    finally:
        db.close()


def test_prompt_falls_back_to_builtin_when_none_active():
    from app.llm import GENERAL_SYSTEM, get_system_prompt

    # No DB -> built-in constant (used by the mock path and by tests
    # that call the helper without a session).
    assert get_system_prompt("general", None) == GENERAL_SYSTEM


# --- New: billing usage -------------------------------------------------

def test_billing_usage_returns_real_numbers(client, user_headers):
    headers, _ = user_headers
    r = client.get("/api/billing/usage", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tariff"]["id"] == "free"
    assert body["tariff"]["lawyer_per_day"] == 10
    assert body["tariff"]["general_per_day"] == 20
    assert body["tariff"]["deep_search"] is False
    assert body["used"]["lawyer_today"] == 0
    assert body["remaining"]["lawyer"] == 10
    assert body["remaining"]["docs"] == 1


def test_billing_usage_counts_after_request(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    client.post(f"/api/chats/{chat_id}/messages",
                json={"content": "ЖК ст 155", "stream": False},
                headers=headers)
    r = client.get("/api/billing/usage", headers=headers)
    assert r.json()["used"]["lawyer_today"] == 1
    assert r.json()["remaining"]["lawyer"] == 9


# --- P1: maintenance and registration_open ------------------------------

def test_maintenance_blocks_api_but_not_login(client, user_headers,
                                              admin_headers):
    headers, _ = user_headers
    r = client.put("/api/settings/admin",
                   json={"system": {"maintenance": True}},
                   headers=admin_headers)
    assert r.status_code == 200, r.text
    try:
        r = client.get("/api/templates", headers=headers)
        assert r.status_code == 503, r.text
        # login still works during maintenance
        _, email = user_headers
        r = client.post("/api/auth/login",
                        json={"email": email, "password": "StrongPass123"})
        assert r.status_code == 200, r.text
    finally:
        # an admin can turn maintenance off again (exempt endpoint)
        r = client.put("/api/settings/admin",
                       json={"system": {"maintenance": False}},
                       headers=admin_headers)
        assert r.status_code == 200, r.text
    r = client.get("/api/templates", headers=headers)
    assert r.status_code == 200, r.text


def test_registration_closed_403(client, admin_headers):
    import uuid

    r = client.put("/api/settings/admin",
                   json={"system": {"registration_open": False}},
                   headers=admin_headers)
    assert r.status_code == 200, r.text
    try:
        r = client.post("/api/auth/register",
                        json={"email": f"closed-{uuid.uuid4().hex[:8]}@example.com",
                              "password": "StrongPass123", "consent": True})
        assert r.status_code == 403, r.text
    finally:
        r = client.put("/api/settings/admin",
                       json={"system": {"registration_open": True}},
                       headers=admin_headers)
        assert r.status_code == 200, r.text


# --- P1: account purge is real ------------------------------------------

def test_account_purge_deletes_user_and_data(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    client.post(f"/api/chats/{chat_id}/messages",
                json={"content": "ЖК ст 155", "stream": False},
                headers=headers)
    # M-S3: account deletion needs step-up auth (current password or a
    # valid TOTP code) — the old call with no body is now refused.
    r = client.request("DELETE", "/api/account",
                       json={"password": "StrongPass123"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["deleted"]["chats"] == 1
    # the user is gone: login fails, token is dead
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    assert r.status_code == 401
    r = client.get("/api/auth/me", headers=headers)
    assert r.status_code == 401


# --- P2: /health does not leak mock_mode ---------------------------------

def test_health_has_no_mock_mode(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    assert "mock_mode" not in r.json()


# --- Mobile-agent follow-ups: user_type at registration, Bearer logout ---

def test_register_saves_user_type(client):
    import uuid

    for user_type in ("company", "ip", "self-employed", "lawyer"):
        email = f"ut-{user_type}-{uuid.uuid4().hex[:8]}@example.com"
        r = client.post("/api/auth/register",
                        json={"email": email, "password": "StrongPass123",
                              "name": "Test", "consent": True,
                              "user_type": user_type})
        assert r.status_code == 200, r.text
        assert r.json()["user"]["user_type"] == user_type
        me = client.get("/api/auth/me", headers={
            "Authorization": f"Bearer {r.json()['access_token']}"}).json()
        assert me["user_type"] == user_type


def test_register_defaults_user_type_individual(client):
    import uuid

    email = f"ut-def-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "consent": True})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["user_type"] == "individual"


def test_register_rejects_unknown_user_type(client):
    import uuid

    email = f"ut-bad-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "consent": True, "user_type": "alien"})
    assert r.status_code == 422, r.text


def test_settings_rejects_unknown_user_type(client, user_headers):
    headers, _ = user_headers
    r = client.put("/api/settings",
                   json={"profile": {"user_type": "alien"}},
                   headers=headers)
    assert r.status_code == 400, r.text
    r = client.put("/api/settings",
                   json={"profile": {"user_type": "company"}},
                   headers=headers)
    assert r.status_code == 200, r.text
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["user_type"] == "company"


def test_logout_bearer_revokes_refresh(client, user_headers):
    # Mobile flow: no cookie, only the Bearer access token. After logout
    # the refresh token must be dead (before this fix it lived 7 days).
    headers, email = user_headers
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    assert r.status_code == 200, r.text
    access = r.json()["access_token"]
    refresh = r.json()["refresh_token"]
    client.cookies.clear()  # no cookie: Bearer-only client
    r = client.post("/api/auth/logout",
                    headers={"Authorization": f"Bearer {access}"})
    assert r.status_code == 200, r.text
    r = client.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 401, r.text
    r = client.get("/api/auth/me",
                   headers={"Authorization": f"Bearer {access}"})
    assert r.status_code == 401, r.text


def test_logout_cookie_still_works(client, user_headers):
    # Web flow: the login cookie is the only token presented.
    headers, email = user_headers
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    assert r.status_code == 200, r.text
    refresh = r.json()["refresh_token"]
    # no Authorization header: only the login cookie is presented
    r = client.post("/api/auth/logout")
    assert r.status_code == 200, r.text
    r = client.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 401, r.text


# --- P2: unknown model costs $0, never another model's price ------------

def test_cost_of_unknown_model_is_zero():
    from app.costs import cost_of

    assert cost_of("some/unknown-model-xyz", 1000, 1000) == 0.0
    assert cost_of("deepseek/deepseek-chat-v3.1", 1_000_000, 0) == 0.25


# --- Public catalogue for guests -------------------------------------------

def test_public_catalog_no_auth(client):
    r = client.get("/api/templates/public")
    assert r.status_code == 200, r.text
    items = r.json()
    assert len(items) >= 100, f"expected full catalogue, got {len(items)}"
    assert all("slug" in t and "title" in t for t in items)
    assert all("fields" not in t and "clauses" not in t for t in items)


def test_public_catalog_sort_popular(client):
    r = client.get("/api/templates/public?sort=popular")
    assert r.status_code == 200, r.text
    pops = [t.get("popularity", 0) for t in r.json()]
    assert pops == sorted(pops, reverse=True)
