"""Billing security (C-NEW-3): the mock provider grants paid tariffs
only in dev. In production paid tariffs return 501 until a real payment
provider is connected; the free tariff is always available."""
import pytest


@pytest.fixture()
def prod_env(monkeypatch):
    monkeypatch.setattr("app.config.ENV", "prod")
    yield
    monkeypatch.setattr("app.config.ENV", "dev")


def test_subscribe_pro_blocked_in_prod(client, user_headers, prod_env):
    headers, _ = user_headers
    r = client.post("/api/billing/subscribe", json={"tariff": "pro"},
                    headers=headers)
    assert r.status_code == 501, r.text
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["tariff"] == "free"


def test_subscribe_free_allowed_in_prod(client, user_headers, prod_env):
    headers, _ = user_headers
    r = client.post("/api/billing/subscribe", json={"tariff": "free"},
                    headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "paid"


def test_subscribe_pro_allowed_in_dev(client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/billing/subscribe", json={"tariff": "pro"},
                    headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["amount_kopecks"] == 299000
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["tariff"] == "pro"


def test_forgot_never_returns_code(client, user_headers, monkeypatch):
    # C-NEW-1: no dev_code for an existing email either.
    monkeypatch.setattr("app.mail.smtp_configured", lambda: True)
    monkeypatch.setattr("app.mail.send_reset_code",
                        lambda email, code: True)
    _, email = user_headers
    r = client.post("/api/auth/forgot", json={"email": email})
    assert r.status_code == 200
    assert "dev_code" not in r.json()
    assert "code" not in r.json()
