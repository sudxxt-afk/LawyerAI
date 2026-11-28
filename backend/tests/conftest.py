"""Pytest fixtures: isolated temp DB, test client, auth helpers."""
import os
import sys

os.environ["JWT_SECRET"] = "test-jwt-secret-that-is-long-enough-0123456789"
os.environ["DOWNLOAD_SECRET"] = "test-download-secret-long-enough-0123456789"
os.environ["BILLING_WEBHOOK_SECRET"] = "test-webhook-secret-0123456789abcdef"
os.environ["ADMIN_PASSWORD"] = "TestAdminPassword123"
os.environ["DATABASE_URL"] = f"sqlite:////tmp/lawyerai_test_{os.getpid()}.db"
os.environ["RATE_GLOBAL_N"] = "10000"
os.environ["RATE_LOGIN_N"] = "1000"
os.environ["RATE_REGISTER_N"] = "1000"
os.environ["OPENROUTER_API_KEY"] = ""
# The app defaults to ENV=prod (fail closed); tests run in dev mode.
os.environ["ENV"] = "dev"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + "/..")
# backend/app on sys.path too: the merged QA tests import the pure
# helpers (num2words_ru, validation) as top-level modules.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "app"))

import pytest

DB_PATH = f"/tmp/lawyerai_test_{os.getpid()}.db"


@pytest.fixture(scope="session", autouse=True)
def _db():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    from app.db import Base, engine
    from app.seed import seed

    Base.metadata.create_all(bind=engine)
    seed()
    yield
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def user_headers(client):
    import uuid

    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "name": "Test User", "consent": True})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, email


# Test-only admin password (matches ADMIN_PASSWORD above; never a real
# secret — see backend/app/seed.py, C-NEW-2).
TEST_ADMIN_PASSWORD = "TestAdminPassword123"


@pytest.fixture()
def admin_headers(client):
    r = client.post("/api/auth/login",
                    json={"email": "admin@lawyerai.ru",
                          "password": TEST_ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def make_reset_code(email: str, code: str = "123456"):
    """Test helper (C-NEW-1): create a password-reset row with a KNOWN
    code directly in the test DB. The /auth/forgot endpoint never returns
    the code anymore, so tests cannot read it from the response."""
    from datetime import datetime, timedelta, timezone

    from app.auth import hash_reset_code
    from app.db import SessionLocal
    from app.models import PasswordReset

    db = SessionLocal()
    try:
        db.query(PasswordReset).filter_by(email=email.lower(), used=False).update(
            {"used": True})
        db.add(PasswordReset(
            email=email.lower(), code_hash=hash_reset_code(code),
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None)
            + timedelta(minutes=10)))
        db.commit()
    finally:
        db.close()
    return code


def make_chat(client, headers, mode="lawyer"):
    r = client.post("/api/chats", json={"mode": mode}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


# --- fixtures from the merged QA suite (qa_reference.py) -------------
# pytest only collects fixtures from conftest files, so they live here.


@pytest.fixture()
def kb():
    from qa_reference import KNOWLEDGE

    return KNOWLEDGE


@pytest.fixture()
def valid_inn10():
    return "7707083893"  # well-known checksum-valid 10-digit INN


@pytest.fixture()
def valid_inn12():
    from qa_reference import make_valid_inn12

    return make_valid_inn12()
