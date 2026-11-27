"""Billing webhook (H-07): HMAC signature + idempotency by external_id."""
import hashlib
import hmac
import json
import uuid

SECRET = "test-webhook-secret-0123456789abcdef"


def _sign(raw: bytes) -> str:
    return hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()


def _payload(**over):
    base = {"external_id": f"ext-{uuid.uuid4().hex[:12]}", "user_id": 1,
            "tariff": "pro", "amount_kopecks": 299000, "status": "paid",
            "provider": "mock", "period": "month"}
    base.update(over)
    return base


def test_webhook_without_signature_403(client):
    raw = json.dumps(_payload()).encode()
    r = client.post("/api/billing/webhook", content=raw,
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 403


def test_webhook_bad_signature_403(client):
    raw = json.dumps(_payload()).encode()
    r = client.post("/api/billing/webhook", content=raw,
                    headers={"Content-Type": "application/json",
                             "X-Signature": "deadbeef"})
    assert r.status_code == 403


def test_webhook_ok_and_idempotent(client, user_headers):
    headers, email = user_headers
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    user = db.query(User).filter_by(email=email).first()
    uid = user.id
    db.close()
    payload = _payload(user_id=uid)
    raw = json.dumps(payload).encode()
    r = client.post("/api/billing/webhook", content=raw,
                    headers={"Content-Type": "application/json",
                             "X-Signature": _sign(raw)})
    assert r.status_code == 200, r.text
    assert r.json()["duplicate"] is False
    # repeat -> duplicate, no second payment
    r2 = client.post("/api/billing/webhook", content=raw,
                     headers={"Content-Type": "application/json",
                              "X-Signature": _sign(raw)})
    assert r2.status_code == 200
    assert r2.json()["duplicate"] is True
    assert r2.json()["payment_id"] == r.json()["payment_id"]
    invoices = client.get("/api/billing/invoices", headers=headers).json()
    assert sum(1 for i in invoices if i["amount_kopecks"] == 299000) == 1
