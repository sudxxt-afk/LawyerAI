"""Fix-auth-limits: tests for the code-review findings fixed on
feature/fix-auth-limits (H2/H3/H4/H5/H6, M-S1/S2/S3/S4/S6/S7/S8,
M-A1/A2/A5/A7, M-T4, and the LOWs in the touched files)."""
import hashlib
import io
import os
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pyotp
import pytest

from test_documents import _fill
from test_web_search import DDG_FIXTURE, FakeResp
from test_webhook import _payload, _pending_order, _post_webhook


def _email():
    return f"fx-{uuid.uuid4().hex[:8]}@example.com"


def _user_id(email):
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        return db.query(User).filter_by(email=email).first().id
    finally:
        db.close()


def _enable_2fa(client, headers, password="StrongPass123"):
    """Run setup+enable for the authed user; return (secret, backup)."""
    r = client.post("/api/auth/2fa/setup", json={"password": password},
                    headers=headers)
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    code = pyotp.TOTP(secret).now()
    r = client.post("/api/auth/2fa/enable", json={"code": code},
                    headers=headers)
    assert r.status_code == 200, r.text
    return secret, r.json()["backup_codes"]


# --- H2: /lawyer/search is metered + deep is tariff-gated --------------

def test_search_counts_against_lawyer_limit(client, user_headers):
    headers, _ = user_headers  # free tariff: 10 lawyer req/day
    for i in range(10):
        r = client.post("/api/lawyer/search",
                        json={"query": f"увольнение ст 81 {i}"},
                        headers=headers)
        assert r.status_code == 200, r.text
    r = client.post("/api/lawyer/search",
                    json={"query": "одиннадцатый"}, headers=headers)
    assert r.status_code == 402
    assert r.json()["detail"]["tariff"] == "free"


def test_search_deep_downgraded_for_free(client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/lawyer/search",
                    json={"query": "увольнение ст 81", "depth": "deep"},
                    headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["depth"] == "quick"
    assert r.json()["deep_blocked_reason"]


def test_search_deep_allowed_for_pro(client, user_headers):
    headers, _ = user_headers
    assert client.post("/api/billing/subscribe", json={"tariff": "pro"},
                       headers=headers).status_code == 200
    r = client.post("/api/lawyer/search",
                    json={"query": "увольнение ст 81", "depth": "deep"},
                    headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["depth"] == "deep"
    assert r.json()["deep_blocked_reason"] == ""


def test_search_query_too_long_422(client, user_headers):
    # M-S1: unbounded LLM input is capped.
    headers, _ = user_headers
    r = client.post("/api/lawyer/search", json={"query": "x" * 2001},
                    headers=headers)
    assert r.status_code == 422


# --- H3/H4: documents limits + title-only patch ------------------------

def test_duplicate_counts_against_docs_limit(client, user_headers):
    headers, _ = user_headers  # free: 1 doc/month
    slug, answers = _fill(client, headers)
    doc_id = client.post(
        "/api/documents", json={"template_slug": slug, "answers": answers},
        headers=headers).json()["id"]
    r = client.post(f"/api/documents/{doc_id}/duplicate", headers=headers)
    assert r.status_code == 402


def test_patch_with_answers_counts_against_docs_limit(client, user_headers):
    headers, _ = user_headers  # free: 1 doc/month
    slug, answers = _fill(client, headers)
    doc_id = client.post(
        "/api/documents", json={"template_slug": slug, "answers": answers},
        headers=headers).json()["id"]
    r = client.patch(f"/api/documents/{doc_id}",
                     json={"answers": answers}, headers=headers)
    assert r.status_code == 402


def test_title_only_patch_no_version_no_limit(client, user_headers):
    # H4: PATCH with only {"title": ...} renames without a new version,
    # without regenerating files, and without consuming the docs limit.
    headers, _ = user_headers  # free: 1 doc/month, already spent below
    slug, answers = _fill(client, headers)
    doc_id = client.post(
        "/api/documents", json={"template_slug": slug, "answers": answers},
        headers=headers).json()["id"]
    r = client.patch(f"/api/documents/{doc_id}",
                     json={"title": "Переименованный"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Переименованный"
    assert r.json()["current_version"] == 1
    r = client.get(f"/api/documents/{doc_id}", headers=headers)
    assert len(r.json()["versions"]) == 1
    # ...and the rename still works when the docs limit is exhausted.
    r = client.patch(f"/api/documents/{doc_id}",
                     json={"title": "Ещё раз"}, headers=headers)
    assert r.status_code == 200, r.text


def test_patch_with_neither_title_nor_answers_400(client, user_headers):
    headers, _ = user_headers
    slug, answers = _fill(client, headers)
    doc_id = client.post(
        "/api/documents", json={"template_slug": slug, "answers": answers},
        headers=headers).json()["id"]
    r = client.patch(f"/api/documents/{doc_id}", json={}, headers=headers)
    assert r.status_code == 400


# --- H5: TOTP secret encrypted at rest ---------------------------------

def test_totp_secret_stored_encrypted(client, user_headers):
    headers, email = user_headers
    secret, _ = _enable_2fa(client, headers)
    from app.auth import decrypt_totp_secret
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        stored = db.query(User).filter_by(email=email).first().totp_secret
    finally:
        db.close()
    assert stored.startswith("enc:v1:")
    assert decrypt_totp_secret(stored) == secret
    # ...and login with a TOTP code still works off the encrypted row.
    code = pyotp.TOTP(secret).now()
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                          "totp_code": code})
    assert r.status_code == 200, r.text


def test_legacy_plaintext_totp_secret_verifies_and_reencrypts(
        client, user_headers):
    # H5 migration: a pre-fix plaintext secret still verifies as-is and
    # is re-encrypted on the next successful use.
    headers, email = user_headers
    secret, _ = _enable_2fa(client, headers)
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        u = db.query(User).filter_by(email=email).first()
        u.totp_secret = secret  # simulate a pre-H5 plaintext row
        db.commit()
    finally:
        db.close()
    code = pyotp.TOTP(secret).now()
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                          "totp_code": code})
    assert r.status_code == 200, r.text
    db = SessionLocal()
    try:
        stored = db.query(User).filter_by(email=email).first().totp_secret
    finally:
        db.close()
    assert stored.startswith("enc:v1:")


def test_totp_encryption_key_env_roundtrip(monkeypatch):
    # TOTP_ENCRYPTION_KEY (a Fernet key) encrypts; decryption with a
    # different key fails closed (returns ""), never raising.
    from cryptography.fernet import Fernet

    from app import auth as auth_mod

    key_a = Fernet.generate_key().decode()
    key_b = Fernet.generate_key().decode()
    monkeypatch.setenv("TOTP_ENCRYPTION_KEY", key_a)
    token = auth_mod.encrypt_totp_secret("JBSWY3DPEHPK3PXP")
    assert token.startswith("enc:v1:")
    assert auth_mod.decrypt_totp_secret(token) == "JBSWY3DPEHPK3PXP"
    monkeypatch.setenv("TOTP_ENCRYPTION_KEY", key_b)
    assert auth_mod.decrypt_totp_secret(token) == ""


# --- H6: atomic check-and-bump ------------------------------------------

def test_usage_counter_unique_constraint_exists():
    from sqlalchemy import inspect

    from app.db import engine

    insp = inspect(engine)
    uniques = [c["name"] for c in insp.get_unique_constraints(
        "usage_counters")]
    indexes = [i["name"] for i in insp.get_indexes("usage_counters")]
    assert ("uq_usage_counters_user_date" in uniques
            or "uq_usage_counters_user_date" in indexes)


def test_concurrent_bump_never_exceeds_limit(client, user_headers):
    # H6: 100 parallel requests against a 10/day limit -> exactly 10 win.
    _, email = user_headers
    uid = _user_id(email)
    outcomes = []  # list.append is atomic under the GIL; dict += is not

    def one(_):
        from fastapi import HTTPException

        from app.db import SessionLocal
        from app.deps import check_and_bump
        from app.models import User

        db = SessionLocal()
        try:
            user = db.get(User, uid)
            try:
                check_and_bump(db, user, "lawyer")
                outcomes.append("ok")
            except HTTPException as exc:
                if exc.status_code == 402:
                    outcomes.append("limited")
                else:
                    outcomes.append("other")
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=20) as pool:
        list(pool.map(one, range(100)))
    assert outcomes.count("ok") == 10
    assert outcomes.count("limited") == 90
    assert outcomes.count("other") == 0


# --- M-S2: wrong TOTP counts toward lockout ------------------------------

def test_wrong_totp_counts_toward_lockout(client, user_headers):
    headers, email = user_headers
    secret, _ = _enable_2fa(client, headers)
    for _ in range(5):
        r = client.post("/api/auth/login",
                        json={"email": email, "password": "StrongPass123",
                              "totp_code": "000000"})
        assert r.status_code == 401
    # Locked out now: even the correct code gets 429, not 401/200.
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123",
                          "totp_code": pyotp.TOTP(secret).now()})
    assert r.status_code == 429


# --- M-S3: step-up auth ---------------------------------------------------

def test_2fa_setup_requires_step_up(client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/auth/2fa/setup", headers=headers)
    assert r.status_code == 401
    r = client.post("/api/auth/2fa/setup",
                    json={"password": "WrongPass123"}, headers=headers)
    assert r.status_code == 401
    r = client.post("/api/auth/2fa/setup",
                    json={"password": "StrongPass123"}, headers=headers)
    assert r.status_code == 200


def test_delete_account_requires_step_up(client, user_headers):
    headers, email = user_headers
    r = client.delete("/api/account", headers=headers)
    assert r.status_code == 401
    r = client.request("DELETE", "/api/account",
                       json={"password": "WrongPass123"}, headers=headers)
    assert r.status_code == 401
    # Still alive after the refused attempts.
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    r = client.request("DELETE", "/api/account",
                       json={"password": "StrongPass123"}, headers=headers)
    assert r.status_code == 200, r.text
    assert client.get("/api/auth/me", headers=headers).status_code == 401


# --- M-S4 + M-A5: deletion keeps audit, drops versions --------------------

def test_delete_account_keeps_audit_and_drops_versions(client, user_headers):
    headers, email = user_headers
    slug, answers = _fill(client, headers)
    doc_id = client.post(
        "/api/documents", json={"template_slug": slug, "answers": answers},
        headers=headers).json()["id"]
    uid = _user_id(email)
    r = client.request("DELETE", "/api/account",
                       json={"password": "StrongPass123"}, headers=headers)
    assert r.status_code == 200, r.text
    from app.db import SessionLocal
    from app.models import AuditLog, Document, DocumentVersion

    db = SessionLocal()
    try:
        assert db.query(Document).filter_by(id=doc_id).first() is None
        assert db.query(DocumentVersion).filter_by(
            document_id=doc_id).count() == 0  # M-A5: no orphans
        rows = db.query(AuditLog).filter_by(actor_id=uid).all()
        actions = [a.action for a in rows]
        assert "register" in actions  # M-S4: audit trail kept
        assert "delete_account" in actions  # ...and the deletion logged
    finally:
        db.close()


# --- M-S7: salted slow reset codes ----------------------------------------

def test_reset_code_hash_is_salted_pbkdf2(client, user_headers, monkeypatch):
    from conftest import make_reset_code

    monkeypatch.setattr("app.mail.smtp_configured", lambda: True)
    monkeypatch.setattr("app.mail.send_reset_code",
                        lambda email, code: True)
    _, email = user_headers
    client.post("/api/auth/forgot", json={"email": email})
    make_reset_code(email, "123456")
    from app.db import SessionLocal
    from app.models import PasswordReset

    db = SessionLocal()
    try:
        row = db.query(PasswordReset).filter_by(
            email=email.lower(), used=False).first()
        assert row.code_hash.startswith("pbkdf2$100000$")
        assert row.code_hash != hashlib.sha256(b"123456").hexdigest()
    finally:
        db.close()


def test_legacy_sha256_reset_code_still_verifies(client, user_headers):
    # M-S7 fallback: rows written before the fix (bare sha256) still
    # verify — they expire after 10 minutes anyway.
    _, email = user_headers
    from datetime import datetime, timedelta, timezone

    from app.db import SessionLocal
    from app.models import PasswordReset

    db = SessionLocal()
    try:
        db.query(PasswordReset).filter_by(email=email.lower(),
                                          used=False).update({"used": True})
        db.add(PasswordReset(
            email=email.lower(),
            code_hash=hashlib.sha256(b"123456").hexdigest(),
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None)
            + timedelta(minutes=10)))
        db.commit()
    finally:
        db.close()
    r = client.post("/api/auth/reset",
                    json={"email": email, "code": "123456",
                          "new_password": "NewStrongPass123"})
    assert r.status_code == 200, r.text


# --- M-S8: refresh reuse revokes the family -------------------------------

def test_refresh_reuse_revokes_family(client, user_headers):
    headers, email = user_headers
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    refresh1 = r.json()["refresh_token"]
    r = client.post("/api/auth/refresh", json={"refresh_token": refresh1})
    assert r.status_code == 200
    refresh2 = r.json()["refresh_token"]
    access2 = r.json()["access_token"]
    # Reusing the rotated token: 401, and the whole family dies.
    r = client.post("/api/auth/refresh", json={"refresh_token": refresh1})
    assert r.status_code == 401
    r = client.post("/api/auth/refresh", json={"refresh_token": refresh2})
    assert r.status_code == 401
    r = client.get("/api/auth/me",
                   headers={"Authorization": f"Bearer {access2}"})
    assert r.status_code == 401
    from app.db import SessionLocal
    from app.models import AuditLog

    db = SessionLocal()
    try:
        assert db.query(AuditLog).filter_by(
            action="refresh_token_reuse").count() >= 1
    finally:
        db.close()


# --- M-A2: refresh blocked for inactive accounts; login order -------------

def test_refresh_blocked_for_inactive_user(client, user_headers):
    headers, email = user_headers
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    refresh = r.json()["refresh_token"]
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        db.query(User).filter_by(email=email).update({"is_active": False})
        db.commit()
    finally:
        db.close()
    r = client.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 401


def test_blocked_login_does_not_rehash(client):
    # M-A2: is_active is checked BEFORE the rehash commit — a blocked
    # account with a legacy bcrypt hash keeps its old hash after a
    # (correct-password) login attempt.
    import bcrypt

    email = _email()
    client.post("/api/auth/register",
                json={"email": email, "password": "StrongPass123",
                      "consent": True})
    legacy = bcrypt.hashpw(b"StrongPass123",
                           bcrypt.gensalt()).decode()
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        db.query(User).filter_by(email=email).update(
            {"password_hash": legacy, "is_active": False})
        db.commit()
    finally:
        db.close()
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    assert r.status_code == 403
    db = SessionLocal()
    try:
        assert db.query(User).filter_by(
            email=email).first().password_hash == legacy
    finally:
        db.close()


# --- M-A1: CORS is outermost ----------------------------------------------

def test_rate_limit_429_carries_cors_headers(client, monkeypatch):
    import app.main as main
    from app.rate_store import reset_rate_store

    # Drop the process-wide store so the limiter starts empty
    # (IDEAS.md #28: the old main._RATE dict is gone).
    reset_rate_store()
    monkeypatch.setattr(main, "GLOBAL_LIMIT", (1, 60))
    origin = {"Origin": "http://localhost:5173"}
    r = client.get("/api/auth/me", headers=origin)
    assert r.status_code == 401  # passed the limiter, failed auth
    r = client.get("/api/auth/me", headers=origin)
    assert r.status_code == 429
    assert r.headers.get("access-control-allow-origin") == (
        "http://localhost:5173")


# --- M-A7: webhook malformed user_id -> 400, not 500 -----------------------

def test_webhook_malformed_user_id_400(client, user_headers):
    _, email = user_headers
    uid = _user_id(email)
    _, ext = _pending_order(uid)
    r = _post_webhook(client, _payload(external_id=ext, user_id="abc"))
    assert r.status_code == 400, r.text


# --- M-T4: admin kb/reload + audit limit ------------------------------------

def test_admin_kb_reload(client, user_headers, admin_headers):
    headers, _ = user_headers
    r = client.post("/api/admin/kb/reload", headers=headers)
    assert r.status_code == 403
    r = client.post("/api/admin/kb/reload", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["chunks_before"] >= 0
    assert r.json()["chunks_after"] >= 0


def test_admin_audit_limit_clamped(client, admin_headers, user_headers):
    # A row exists (register audits); limit=-1 must return exactly one
    # row, never the whole table.
    r = client.get("/api/admin/audit?limit=-1", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert len(r.json()) == 1
    r = client.get("/api/admin/audit?limit=10000", headers=admin_headers)
    assert r.status_code == 200
    assert len(r.json()) <= 500
    headers, _ = user_headers
    r = client.get("/api/admin/audit", headers=headers)
    assert r.status_code == 403


# --- M-S6: COOKIE_SECURE default -------------------------------------------

def test_cookie_secure_defaults():
    # M-S6: Secure defaults to true when ENV=prod, false in dev, and an
    # explicit COOKIE_SECURE env value always wins. config reads env at
    # import, so this runs in subprocesses with a clean environment.
    import subprocess
    import sys

    code = ("import os, sys; sys.path.insert(0, 'app'); "
            "import app.config as c; print(c.COOKIE_SECURE)")
    env = {"PATH": os.environ["PATH"], "JWT_SECRET": "x" * 40,
           "DOWNLOAD_SECRET": "x" * 40}
    prod = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True,
        env={**env, "ENV": "prod"}, cwd=".")
    assert prod.stdout.strip() == "True", prod.stderr
    dev = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True,
        env={**env, "ENV": "dev"}, cwd=".")
    assert dev.stdout.strip() == "False", dev.stderr
    explicit = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True,
        env={**env, "ENV": "prod", "COOKIE_SECURE": "false"}, cwd=".")
    assert explicit.stdout.strip() == "False", explicit.stderr


# --- LOWs -------------------------------------------------------------------

def test_register_duplicate_neutral_message(client, user_headers):
    # Registration no longer confirms the email is taken.
    _, email = user_headers
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "name": "Dup", "consent": True})
    assert r.status_code == 400, r.text
    assert "уже существует" not in r.text


def test_forgot_reset_have_dedicated_rate_limits(client, monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "FORGOT_LIMIT", (0, 3600))
    r = client.post("/api/auth/forgot", json={"email": "x@example.com"})
    assert r.status_code == 429, r.text
    monkeypatch.setattr(main, "RESET_LIMIT", (0, 3600))
    r = client.post("/api/auth/reset",
                    json={"email": "x@example.com", "code": "123456",
                          "new_password": "NewStrongPass123"})
    assert r.status_code == 429, r.text


def test_export_zip_sanitizes_title(client, user_headers):
    headers, _ = user_headers
    slug, answers = _fill(client, headers)
    r = client.post("/api/documents",
                    json={"template_slug": slug, "title": "../../evil",
                          "answers": answers}, headers=headers)
    assert r.status_code == 201, r.text
    r = client.post("/api/export", headers=headers)
    assert r.status_code == 200, r.text
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert names
    assert not any(".." in n or n.startswith("/") for n in names)


def test_ddg_redirect_allowlist():
    from app.search import (DuckDuckGoSearchProvider,
                            _is_ddg_redirect_allowed)

    assert _is_ddg_redirect_allowed(
        "https://html.duckduckgo.com/html/?q=test") is True
    assert _is_ddg_redirect_allowed("https://duckduckgo.com/l/?uddg=x") is True
    assert _is_ddg_redirect_allowed("https://evil.com/") is False
    assert _is_ddg_redirect_allowed("http://html.duckduckgo.com/x") is False
    assert _is_ddg_redirect_allowed(
        "https://html.duckduckgo.com.evil.com/") is False

    def evil_getter(url, headers, timeout):
        return FakeResp(302, "", {"location": "https://evil.com/steal"})

    provider = DuckDuckGoSearchProvider(http_get=evil_getter)
    assert provider.search("ст 81 ТК") == []
    assert provider.last_status == "error"

    calls = {"n": 0}

    def ok_getter(url, headers, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResp(302, "", {
                "location": "https://html.duckduckgo.com/html/?q=x"})
        return FakeResp(200, DDG_FIXTURE)

    provider = DuckDuckGoSearchProvider(http_get=ok_getter)
    results = provider.search("ЖК ст 155")
    assert results
    assert calls["n"] == 2


def test_fetcher_redirect_recursion_bound():
    from app.fetcher import fetch_url

    # The bound is checked before any network/DNS work.
    with pytest.raises(ValueError, match="Too many redirects"):
        fetch_url("https://pravo.gov.ru/x", _redirects=6)
