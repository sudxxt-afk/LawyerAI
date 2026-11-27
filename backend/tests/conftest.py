"""Pytest fixtures: isolated temp DB, test client, auth helpers."""
import os
import sys

os.environ["JWT_SECRET"] = "test-jwt-secret-that-is-long-enough-0123456789"
os.environ["DOWNLOAD_SECRET"] = "test-download-secret-long-enough-0123456789"
os.environ["BILLING_WEBHOOK_SECRET"] = "test-webhook-secret-0123456789abcdef"
os.environ["DATABASE_URL"] = f"sqlite:////tmp/lawyerai_test_{os.getpid()}.db"
os.environ["RATE_GLOBAL_N"] = "10000"
os.environ["RATE_LOGIN_N"] = "1000"
os.environ["RATE_REGISTER_N"] = "1000"
os.environ["OPENROUTER_API_KEY"] = ""

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + "/..")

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
                          "name": "Test User"})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, email


@pytest.fixture()
def admin_headers(client):
    r = client.post("/api/auth/login",
                    json={"email": "admin@lawyerai.ru",
                          "password": "Admin123!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def make_chat(client, headers, mode="lawyer"):
    r = client.post("/api/chats", json={"mode": mode}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]
