"""Billing: mock provider (plan 15) + signed webhook (H-07).

Money is stored in kopecks (Integer), never Float. Webhook: HMAC signature
over the raw body (BILLING_WEBHOOK_SECRET), idempotent by external_id.
"""
import hashlib
import hmac
import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import config
from ..db import get_db
from ..deps import audit, get_current_user
from ..models import Payment, UsageCounter, User
from ..tariffs import TARIFFS, get_tariff

router = APIRouter(tags=["billing"])

PROVIDER = "mock"  # provider name used ONLY for the dev-only mock
# checkout in this router; Payment.provider in the DB has no default —
# a payment must name its real provider, never silently "mock".


def _expected_amount_kopecks(tariff: str, period: str, db=None) -> int:
    """Price of a tariff in kopecks — the single source of truth used by
    both subscribe() and the webhook check (C-NEW-4). Uses the EFFECTIVE
    tariff (admin overrides applied), so an admin price change is what
    the user is actually charged and what the webhook verifies."""
    t = get_tariff(tariff, db)
    amount = t["price"] * 100 * (12 if period == "year" else 1)
    if period == "year":
        amount = round(amount * 0.8)  # 20% discount for a year
    return amount


class SubscribeIn(BaseModel):
    tariff: str
    period: str = "month"


def _to_rub(kopecks: int) -> float:
    return round(kopecks / 100, 2)


@router.get("/billing/usage")
def usage(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Honest usage numbers for the frontend: tariff limits and what
    the user has actually spent today / this month. Never 404 — the
    counters exist for every user (created on first use)."""
    from datetime import date

    from ..deps import _today_counter

    tariff = get_tariff(user.tariff, db)
    counter = _today_counter(db, user.id)
    month = date.today().isoformat()[:7]
    docs_total = sum(
        d.docs_generated
        for d in db.query(UsageCounter).filter(
            UsageCounter.user_id == user.id,
            UsageCounter.date.like(month + "%")).all())
    lawyer_limit = tariff["lawyer_per_day"]
    general_limit = tariff["general_per_day"]
    docs_limit = tariff["docs_per_month"]
    return {
        "tariff": {
            "id": tariff["id"], "name": tariff["name"],
            "lawyer_per_day": lawyer_limit,
            "general_per_day": general_limit,
            "docs_per_month": docs_limit,
            # Idea #24: дневной лимит расходов на модель (None = без лимита).
            "max_cost_usd_per_day": tariff.get("max_cost_usd_per_day"),
            "deep_search": bool(tariff.get("deep_search")),
            "review": bool(tariff.get("review")),
            "max_file_mb": tariff["max_file_mb"],
        },
        "used": {
            "lawyer_today": counter.lawyer_requests,
            "general_today": counter.chat_requests,
            "docs_this_month": docs_total,
            "tokens_today": counter.tokens,
            "cost_usd_today": counter.cost_usd,
        },
        "remaining": {
            # None = unlimited (docs_per_month == -1).
            "lawyer": max(0, lawyer_limit - counter.lawyer_requests),
            "general": max(0, general_limit - counter.chat_requests),
            "docs": None if docs_limit < 0 else max(0, docs_limit - docs_total),
            # Idea #24: остаток дневного лимита расходов на модель
            # (None = без лимита); округлён до 6 знаков, как cost_usd.
            "cost_usd": (None if tariff.get("max_cost_usd_per_day") is None
                         else round(max(0.0, tariff["max_cost_usd_per_day"]
                                        - (counter.cost_usd or 0.0)), 6)),
        },
    }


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
    # C-NEW-3: the mock provider grants paid tariffs for free — it is
    # allowed ONLY in dev. In production paid tariffs return 501 until a
    # real payment provider is connected; the free tariff is always OK.
    if data.tariff != "free" and config.ENV != "dev":
        raise HTTPException(501, "Оплата пока не подключена: платёжный "
                                 "провайдер не настроен")
    amount_kopecks = _expected_amount_kopecks(data.tariff, data.period, db)
    payment = Payment(user_id=user.id, tariff=data.tariff,
                      amount=amount_kopecks,
                      provider=PROVIDER, status="paid" if amount_kopecks == 0 else "pending",
                      period=data.period,
                      external_id=f"mock_{uuid.uuid4().hex}")
    db.add(payment)
    # Mock provider (dev only): payment is confirmed immediately.
    if config.ENV == "dev":
        payment.status = "paid"
        user.tariff = data.tariff
    elif amount_kopecks == 0:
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
    """Provider webhook: HMAC signature + idempotency by external_id (H-07).

    C-NEW-4 (fail closed): without BILLING_WEBHOOK_SECRET the webhook
    always refuses. The webhook never trusts user_id / tariff / amount
    from the body: it finds the pending order created by subscribe() via
    external_id and verifies the tariff and amount against the tariff
    price list before granting anything.
    """
    raw = await request.body()
    secret = config.billing_webhook_secret()
    if not secret:
        # Fail closed: an unsigned webhook must never grant a tariff.
        raise HTTPException(503, "Вебхук биллинга не настроен: "
                                 "BILLING_WEBHOOK_SECRET не задан")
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
    # The order must already exist (created by subscribe); the webhook
    # only confirms it — it never creates an order from the request body.
    payment = db.query(Payment).filter_by(external_id=external_id).first()
    if not payment:
        raise HTTPException(404, "Заказ не найден")
    # Idempotency: a repeated webhook returns 200 without double-charging.
    if payment.status == "paid":
        return {"ok": True, "duplicate": True, "payment_id": payment.id,
                "status": payment.status}
    tariff = payload.get("tariff")
    status = payload.get("status", "paid")
    try:
        amount_kopecks = int(payload.get("amount_kopecks", 0))
    except (TypeError, ValueError):
        raise HTTPException(400, "Некорректные данные платежа")
    if tariff != payment.tariff or status not in ("paid", "failed", "refunded"):
        raise HTTPException(400, "Некорректные данные платежа")
    if amount_kopecks < 0:
        raise HTTPException(400, "Некорректные данные платежа")
    # The user comes from the order, never from the request body.
    # M-A7: the int() conversion is guarded — a malformed signed
    # payload gets a 400, not a 500 (which would trigger futile
    # provider retries).
    if payload.get("user_id") is not None:
        try:
            payload_user_id = int(payload["user_id"])
        except (TypeError, ValueError):
            raise HTTPException(400, "Некорректные данные платежа")
        if payload_user_id != payment.user_id:
            raise HTTPException(400, "user_id не совпадает с заказом")
    if status == "paid":
        expected = _expected_amount_kopecks(payment.tariff, payment.period, db)
        if amount_kopecks != expected:
            raise HTTPException(400, "Сумма не совпадает с ценой тарифа")
        payment.amount = amount_kopecks
        payment.status = "paid"
        user = db.get(User, payment.user_id)
        if user:
            user.tariff = payment.tariff
    else:
        payment.status = status
    db.commit()
    audit(db, payment.user_id, "billing_webhook", "payment", payment.id,
          after={"external_id": external_id, "tariff": payment.tariff,
                 "amount_kopecks": payment.amount, "status": payment.status})
    return {"ok": True, "duplicate": False, "payment_id": payment.id,
            "status": payment.status}
