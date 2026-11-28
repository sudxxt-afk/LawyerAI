"""Billing webhook (H-07, C-NEW-4): HMAC signature + idempotency by
external_id + order verification.

The webhook NEVER creates an order from the request body: the pending
order must already exist (created by subscribe), and the tariff and
amount are verified against the tariff price list before anything is
granted. Without BILLING_WEBHOOK_SECRET the webhook fails closed (503).
"""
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


def _pending_order(user_id: int, tariff: str = "pro", amount: int = 299000,
                   period: str = "month", external_id: str = None):
    """Insert a pending order as subscribe() would for a real provider."""
    from app.db import SessionLocal
    from app.models import Payment

    external_id = external_id or f"ext-{uuid.uuid4().hex[:12]}"
    db = SessionLocal()
    try:
        p = Payment(user_id=user_id, tariff=tariff, amount=amount,
                    provider="mock", status="pending", period=period,
                    external_id=external_id)
        db.add(p)
        db.commit()
        db.refresh(p)
        return p.id, external_id
    finally:
        db.close()


def _user_id_for(email: str) -> int:
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        return db.query(User).filter_by(email=email).first().id
    finally:
        db.close()


def _post_webhook(client, payload, sign=True):
    raw = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if sign:
        headers["X-Signature"] = _sign(raw)
    return client.post("/api/billing/webhook", content=raw, headers=headers)


def test_webhook_without_signature_403(client):
    r = _post_webhook(client, _payload(), sign=False)
    assert r.status_code == 403


def test_webhook_bad_signature_403(client):
    raw = json.dumps(_payload()).encode()
    r = client.post("/api/billing/webhook", content=raw,
                    headers={"Content-Type": "application/json",
                             "X-Signature": "deadbeef"})
    assert r.status_code == 403


def test_webhook_unknown_order_404(client):
    # C-NEW-4: no order in the DB -> the webhook cannot grant anything.
    r = _post_webhook(client, _payload())
    assert r.status_code == 404


def test_webhook_ok_and_idempotent(client, user_headers):
    headers, email = user_headers
    uid = _user_id_for(email)
    _, ext = _pending_order(uid)
    r = _post_webhook(client, _payload(external_id=ext, user_id=uid))
    assert r.status_code == 200, r.text
    assert r.json()["duplicate"] is False
    # tariff is granted only after the verified webhook
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["tariff"] == "pro"
    # repeat -> duplicate, no second payment
    r2 = _post_webhook(client, _payload(external_id=ext, user_id=uid))
    assert r2.status_code == 200
    assert r2.json()["duplicate"] is True
    assert r2.json()["payment_id"] == r.json()["payment_id"]
    invoices = client.get("/api/billing/invoices", headers=headers).json()
    assert sum(1 for i in invoices if i["amount_kopecks"] == 299000) == 1


def test_webhook_wrong_amount_400(client, user_headers):
    headers, email = user_headers
    uid = _user_id_for(email)
    _, ext = _pending_order(uid)
    r = _post_webhook(client, _payload(external_id=ext, user_id=uid,
                                       amount_kopecks=100))
    assert r.status_code == 400
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["tariff"] == "free"


def test_webhook_tariff_mismatch_400(client, user_headers):
    headers, email = user_headers
    uid = _user_id_for(email)
    _, ext = _pending_order(uid, tariff="pro")
    r = _post_webhook(client, _payload(external_id=ext, user_id=uid,
                                       tariff="team", amount_kopecks=499000))
    assert r.status_code == 400


def test_webhook_user_mismatch_400(client, user_headers):
    _, email = user_headers
    uid = _user_id_for(email)
    _, ext = _pending_order(uid)
    # body claims a different user than the order belongs to
    r = _post_webhook(client, _payload(external_id=ext, user_id=uid + 9999))
    assert r.status_code == 400


def test_webhook_no_secret_fails_closed(client, user_headers, monkeypatch):
    # C-NEW-4: without BILLING_WEBHOOK_SECRET the webhook refuses everything.
    _, email = user_headers
    uid = _user_id_for(email)
    _, ext = _pending_order(uid)
    monkeypatch.setenv("BILLING_WEBHOOK_SECRET", "")
    r = _post_webhook(client, _payload(external_id=ext, user_id=uid))
    assert r.status_code == 503
