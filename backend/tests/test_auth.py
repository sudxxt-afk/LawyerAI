import uuid

import pyotp
from jose import jwt


def _email():
    return f"t-{uuid.uuid4().hex[:8]}@example.com"


def test_register_and_login(client):
    email = _email()
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                    "consent": True})
    assert r.status_code == 200, r.text
    assert r.json()["access_token"]
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                    "consent": True})
    assert r.status_code == 200
    # cookie is set (HttpOnly)
    assert "lawyerai_token" in r.headers.get("set-cookie", "")


def test_register_without_consent_400(client):
    # 152-ФЗ: registration without explicit consent is refused.
    r = client.post("/api/auth/register",
                    json={"email": _email(), "password": "StrongPass123"})
    assert r.status_code == 400, r.text


def test_wrong_password_401(client):
    email = _email()
    client.post("/api/auth/register",
                json={"email": email, "password": "StrongPass123",
                    "consent": True})
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "WrongPass123"})
    assert r.status_code == 401


def test_password_too_long_rejected(client):
    r = client.post("/api/auth/register",
                    json={"email": _email(), "password": "x" * 100, "consent": True})
    assert r.status_code == 400


def test_password_too_short_rejected(client):
    r = client.post("/api/auth/register",
                    json={"email": _email(), "password": "short", "consent": True})
    assert r.status_code == 400


def test_common_password_rejected(client):
    r = client.post("/api/auth/register",
                    json={"email": _email(), "password": "password", "consent": True})
    assert r.status_code == 400


def test_lockout_after_5_failures(client):
    email = _email()
    client.post("/api/auth/register",
                json={"email": email, "password": "StrongPass123",
                    "consent": True})
    for _ in range(5):
        client.post("/api/auth/login",
                    json={"email": email, "password": "WrongPass123"})
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "WrongPass123"})
    assert r.status_code == 429
    # correct password is also blocked while locked out
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                    "consent": True})
    assert r.status_code == 429


def test_fake_jwt_with_default_secret_401(client):
    token = jwt.encode({"sub": "1", "type": "access"},
                       "dev-secret-change-me", algorithm="HS256")
    r = client.get("/api/auth/me",
                   headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_refresh_token_as_access_401(client, user_headers):
    headers, email = user_headers
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                    "consent": True})
    refresh = r.json()["refresh_token"]
    r = client.get("/api/auth/me",
                   headers={"Authorization": f"Bearer {refresh}"})
    assert r.status_code == 401


def test_refresh_rotation_revokes_old(client, user_headers):
    headers, email = user_headers
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                    "consent": True})
    refresh1 = r.json()["refresh_token"]
    r = client.post("/api/auth/refresh", json={"refresh_token": refresh1})
    assert r.status_code == 200
    refresh2 = r.json()["refresh_token"]
    assert refresh2 != refresh1
    # old refresh token is dead
    r = client.post("/api/auth/refresh", json={"refresh_token": refresh1})
    assert r.status_code == 401


def test_revoked_token_401(client, user_headers):
    headers, email = user_headers
    # create a second session, then delete it -> all sessions revoked
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                    "consent": True})
    token2 = r.json()["access_token"]
    sessions = client.get("/api/auth/sessions", headers=headers).json()
    assert sessions
    sid = sessions[0]["id"]
    r = client.delete(f"/api/auth/sessions/{sid}", headers=headers)
    assert r.status_code == 200
    r = client.get("/api/auth/me",
                   headers={"Authorization": f"Bearer {token2}"})
    assert r.status_code == 401


def test_cookie_auth_works(client, user_headers):
    headers, email = user_headers
    # fresh client without Authorization header, but with the login cookie
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                    "consent": True})
    assert r.status_code == 200
    r = client.get("/api/auth/me")
    assert r.status_code == 200, r.text


def test_forgot_reset_flow(client, monkeypatch):
    from conftest import make_reset_code

    # SMTP "configured" with a stubbed transport: no real mail is sent.
    monkeypatch.setattr("app.mail.smtp_configured", lambda: True)
    monkeypatch.setattr("app.mail.send_reset_code",
                        lambda email, code: True)
    email = _email()
    client.post("/api/auth/register",
                json={"email": email, "password": "StrongPass123",
                    "consent": True})
    r = client.post("/api/auth/forgot", json={"email": email})
    assert r.status_code == 200
    # C-NEW-1: the code is never returned in the response, even for an
    # existing email.
    assert "dev_code" not in r.json()
    code = make_reset_code(email)
    # wrong code fails
    r = client.post("/api/auth/reset",
                    json={"email": email, "code": "000000",
                          "new_password": "NewStrongPass123"})
    assert r.status_code == 400
    # right code works
    r = client.post("/api/auth/reset",
                    json={"email": email, "code": code,
                          "new_password": "NewStrongPass123"})
    assert r.status_code == 200, r.text
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "NewStrongPass123"})
    assert r.status_code == 200


def test_forgot_unknown_email_same_response(client, monkeypatch):
    monkeypatch.setattr("app.mail.smtp_configured", lambda: True)
    monkeypatch.setattr("app.mail.send_reset_code",
                        lambda email, code: True)
    r = client.post("/api/auth/forgot", json={"email": "nobody@example.com"})
    assert r.status_code == 200
    assert "dev_code" not in r.json()


def test_forgot_without_smtp_503(client):
    # Honest stub: without SMTP the endpoint says so (503) instead of
    # a fake "код отправлен".
    r = client.post("/api/auth/forgot", json={"email": "nobody@example.com"})
    assert r.status_code == 503, r.text


def test_reset_code_max_attempts(client, monkeypatch):
    from conftest import make_reset_code

    monkeypatch.setattr("app.mail.smtp_configured", lambda: True)
    monkeypatch.setattr("app.mail.send_reset_code",
                        lambda email, code: True)
    email = _email()
    client.post("/api/auth/register",
                json={"email": email, "password": "StrongPass123",
                    "consent": True})
    client.post("/api/auth/forgot", json={"email": email})
    code = make_reset_code(email)
    for _ in range(5):
        client.post("/api/auth/reset",
                    json={"email": email, "code": "000000",
                          "new_password": "NewStrongPass123"})
    r = client.post("/api/auth/reset",
                    json={"email": email, "code": code,
                          "new_password": "NewStrongPass123"})
    assert r.status_code == 400  # code invalidated after 5 attempts


def test_2fa_flow(client):
    email = _email()
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                    "consent": True})
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    # M-S3: 2FA setup needs step-up auth — setup without the current
    # password is refused (a stolen session alone must not plant an
    # authenticator). The old test called setup with no body.
    r = client.post("/api/auth/2fa/setup", headers=headers)
    assert r.status_code == 401, r.text
    r = client.post("/api/auth/2fa/setup",
                    json={"password": "StrongPass123"}, headers=headers)
    assert r.status_code == 200
    secret = r.json()["secret"]
    code = pyotp.TOTP(secret).now()
    r = client.post("/api/auth/2fa/enable", json={"code": code}, headers=headers)
    assert r.status_code == 200, r.text
    backup = r.json()["backup_codes"]
    assert len(backup) == 10
    # login without code -> totp required (old token is revoked after enable)
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                    "consent": True})
    assert r.status_code == 401
    # login with TOTP code works
    code = pyotp.TOTP(secret).now()
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                          "totp_code": code})
    assert r.status_code == 200, r.text
    # backup code works once
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                          "totp_code": backup[0]})
    assert r.status_code == 200
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                          "totp_code": backup[0]})
    assert r.status_code == 401


def test_change_password_revokes_sessions(client, user_headers):
    headers, email = user_headers
    r = client.post("/api/auth/change-password",
                    json={"old_password": "StrongPass123",
                          "new_password": "NewStrongPass123"}, headers=headers)
    assert r.status_code == 200
    r = client.get("/api/auth/me", headers=headers)
    assert r.status_code == 401
