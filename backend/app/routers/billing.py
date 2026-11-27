"""Billing: mock provider (plan 15) + signed webhook (H-07).

Money is stored in kopecks (Integer), never Float. Webhook: HMAC signature
over the raw body (BILLING_WEBHOOK_SECRET), idempotent by external_id.
"""
import hashlib
import hmac
import json
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import config
from ..db import get_db
from ..deps import audit, get_current_user
from ..models import Payment, User
from ..tariffs import TARIFFS

router = APIRouter(tags=["billing"])

PROVIDER = "mock"


class SubscribeIn(BaseModel):
    tariff: str
    period: str = "month"


def _to_rub(kopecks: int) -> float:
    return round(kopecks / 100, 2)


@router.get("/billing/invoices")
def invoices(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Payment).filter_by(user_id=user.id).order_by(
        Payment.created_at.desc()).all()
    return [{"id": p.id, "tariff": p.tariff, "amount_kopecks": p.amount,
             "amount": _to_rub(p.amount),
             "currency": p.currency, "provider": p.provider, "status": p.status,
             "period": p.period, "auto_renew": p.auto_renew,
             "created_at": p.created_at.isoformat() if p.created_at else None}
            for p in rows]


@router.post("/billing/subscribe")
def subscribe(data: SubscribeIn, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    tariff = TARIFFS.get(data.tariff)
    if not tariff:
        raise HTTPException(400, "Неизвестный тариф")
    if data.period not in ("month", "year"):
        raise HTTPException(400, "period должен быть month или year")
    amount_kopecks = tariff["price"] * 100 * (12 if data.period == "year" else 1)
    if data.period == "year":
        amount_kopecks = round(amount_kopecks * 0.8)  # 20% discount for a year
    payment = Payment(user_id=user.id, tariff=data.tariff,
                      amount=amount_kopecks,
                      provider=PROVIDER, status="paid" if amount_kopecks == 0 else "pending",
                      period=data.period,
                      external_id=f"mock_{uuid.uuid4().hex}")
    db.add(payment)
    # Mock provider: payment is confirmed immediately in dev mode.
    payment.status = "paid"
    user.tariff = data.tariff
    db.commit()
    audit(db, user.id, "subscribe", "payment", payment.id,
          after={"tariff": data.tariff, "amount_kopecks": amount_kopecks,
                 "provider": PROVIDER})
    return {"ok": True, "payment_id": payment.id, "tariff": data.tariff,
            "amount_kopecks": amount_kopecks, "amount": _to_rub(amount_kopecks),
            "status": payment.status, "provider": PROVIDER, "mock": True}


@router.post("/billing/cancel-autorenew")
def cancel_autorenew(user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    payment = db.query(Payment).filter_by(user_id=user.id).order_by(
        Payment.created_at.desc()).first()
    if not payment:
        raise HTTPException(404, "Нет активных подписок")
    payment.auto_renew = False
    db.commit()
    return {"ok": True, "auto_renew": False}


@router.post("/billing/webhook")
async def billing_webhook(request: Request, db: Session = Depends(get_db)):
    """Provider webhook: HMAC signature + idempotency by external_id (H-07)."""
    raw = await request.body()
    secret = config.billing_webhook_secret()
    if secret:
        signature = request.headers.get("x-signature", "")
        expect = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expect, signature):
            raise HTTPException(403, "Неверная подпись вебхука")
    try:
        payload = json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(400, "Некорректный JSON")
    external_id = str(payload.get("external_id", ""))
    if not external_id:
        raise HTTPException(400, "Нет external_id")
    # Idempotency: a repeated webhook returns 200 without double-charging.
    existing = db.query(Payment).filter_by(external_id=external_id).first()
    if existing:
        return {"ok": True, "duplicate": True, "payment_id": existing.id,
                "status": existing.status}
    user_id = payload.get("user_id")
    tariff = payload.get("tariff")
    amount_kopecks = int(payload.get("amount_kopecks", 0))
    status = payload.get("status", "paid")
    if tariff not in TARIFFS or amount_kopecks < 0:
        raise HTTPException(400, "Некорректные данные платежа")
    payment = Payment(user_id=user_id, tariff=tariff, amount=amount_kopecks,
                      provider=payload.get("provider", "mock"), status=status,
                      period=payload.get("period", "month"),
                      external_id=external_id)
    db.add(payment)
    if status == "paid" and user_id:
        user = db.query(User).get(int(user_id))
        if user:
            user.tariff = tariff
    db.commit()
    audit(db, user_id, "billing_webhook", "payment", payment.id,
          after={"external_id": external_id, "tariff": tariff,
                 "amount_kopecks": amount_kopecks, "status": status})
    return {"ok": True, "duplicate": False, "payment_id": payment.id,
            "status": status}
