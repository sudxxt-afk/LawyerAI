"""Auth + API contract tests.

Plan §14/§15: JWT auth, register/login/refresh/sessions, 401 for
unauthenticated /api/* (except /health and /api/tariffs), 5 failed
logins -> pause + captcha (429/lockout), roles (admin/support/user).

Two layers:
1. RUNNABLE library tests — bcrypt + JWT round-trips with the exact
   libraries from backend/requirements.txt (passlib, python-jose).
2. CONTRACT tests via FastAPI TestClient — SKIPPED until app.main exists.
"""
import pytest

from qa_reference import require_backend_module


class TestPasswordHashing:
    def test_bcrypt_round_trip(self):
        crypt = pytest.importorskip("passlib.context", reason="passlib not installed")
        ctx = crypt.CryptContext(schemes=["bcrypt"], deprecated="auto")
        h = ctx.hash("CorrectHorse123!")
        assert ctx.verify("CorrectHorse123!", h) is True
        assert ctx.verify("wrong-password", h) is False
        assert h != "CorrectHorse123!"

    def test_same_password_hashes_differ(self):
        crypt = pytest.importorskip("passlib.context", reason="passlib not installed")
        ctx = crypt.CryptContext(schemes=["bcrypt"], deprecated="auto")
        assert ctx.hash("pw123456") != ctx.hash("pw123456")


class TestJWT:
    def test_jwt_round_trip(self):
        jose = pytest.importorskip("jose", reason="python-jose not installed")
        from jose import jwt
        token = jwt.encode({"sub": "user-1", "role": "user"}, "secret", algorithm="HS256")
        assert jwt.decode(token, "secret", algorithms=["HS256"])["sub"] == "user-1"

    def test_wrong_secret_rejected(self):
        pytest.importorskip("jose", reason="python-jose not installed")
        from jose import JWTError, jwt
        token = jwt.encode({"sub": "user-1"}, "secret", algorithm="HS256")
        with pytest.raises(JWTError):
            jwt.decode(token, "other-secret", algorithms=["HS256"])

    def test_expired_token_rejected(self):
        pytest.importorskip("jose", reason="python-jose not installed")
        from datetime import datetime, timedelta, timezone
        from jose import ExpiredSignatureError, jwt
        past = datetime.now(timezone.utc) - timedelta(hours=1)
        token = jwt.encode({"sub": "user-1", "exp": past}, "secret", algorithm="HS256")
        with pytest.raises(ExpiredSignatureError):
            jwt.decode(token, "secret", algorithms=["HS256"])


class TestAuthAPI:
    """CONTRACT tests — run only when the FastAPI app exists."""

    def _client(self):
        main = require_backend_module("main")
        from fastapi.testclient import TestClient
        return TestClient(main.app)

    def test_health_open_and_tariffs_open(self):
        c = self._client()
        assert c.get("/health").status_code == 200
        assert c.get("/api/tariffs").status_code == 200

    def test_unauthenticated_api_requires_token(self):
        c = self._client()
        for path in ("/api/chats", "/api/documents", "/api/settings"):
            assert c.get(path).status_code == 401, path

    def test_register_login_me_flow(self):
        c = self._client()
        email = "qa+test@example.com"
        r = c.post("/api/auth/register", json={
            "email": email, "password": "Test12345!",
            "name": "QA", "user_type": "lawyer", "consent": True})
        assert r.status_code in (200, 201), r.text
        token = r.json()["access_token"]
        assert token
        me = c.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["email"] == email

    def test_duplicate_register_rejected(self):
        c = self._client()
        body = {"email": "qa+dup@example.com", "password": "Test12345!",
                "name": "QA", "user_type": "lawyer", "consent": True}
        assert c.post("/api/auth/register", json=body).status_code in (200, 201)
        assert c.post("/api/auth/register", json=body).status_code in (400, 409)

    def test_wrong_password_rejected(self):
        c = self._client()
        r = c.post("/api/auth/login", json={
            "email": "qa+test@example.com", "password": "Wrong12345!"})
        assert r.status_code == 401

    def test_five_failed_logins_lock_out(self):
        c = self._client()
        for _ in range(5):
            c.post("/api/auth/login", json={
                "email": "qa+lock@example.com", "password": "Wrong12345!"})
        r = c.post("/api/auth/login", json={
            "email": "qa+lock@example.com", "password": "Wrong12345!"})
        assert r.status_code in (401, 429), r.text
        # After 5 failures the plan requires a pause/captcha: the 6th
        # attempt must not be a plain 401 handled like the first ones.
        assert r.status_code == 429 or "captcha" in r.text.lower() or "пауза" in r.text.lower()

    def test_tariff_limit_blocks_11th_lawyer_request(self):
        """Free tariff: 10 lawyer requests/day — the 11th must fail with
        402 + an upgrade hint, not silently. Needs a free test user."""
        c = self._client()
        r = c.post("/api/auth/register", json={
            "email": "qa+free@example.com", "password": "Test12345!",
            "name": "QA", "user_type": "individual", "consent": True})
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        chat = c.post("/api/chats", json={"mode": "lawyer"}, headers=headers).json()
        last_status = None
        for _ in range(11):
            resp = c.post(f"/api/chats/{chat['id']}/messages",
                          json={"content": "тест"}, headers=headers)
            last_status = resp.status_code
            if resp.status_code == 402:
                break
        assert last_status == 402, "11th lawyer request on free tariff must be 402"
