"""Shared dependencies: current user, admin/support guards, usage limits,
audit (C-04, C-08, H-08)."""
import json
import time
from datetime import date

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from . import auth as auth_mod
from .db import get_db
from .models import AuditLog, UsageCounter, User
from .tariffs import get_tariff, limit_exceeded_response

bearer = HTTPBearer(auto_error=False)
COOKIE_NAME = "lawyerai_token"


def _token_from_request(request: Request,
                        credentials: HTTPAuthorizationCredentials):
    if credentials:
        return credentials.credentials
    if request is not None:
        token = request.cookies.get(COOKIE_NAME)
        if token:
            return token
    return None


def get_current_user(request: Request,
                     credentials: HTTPAuthorizationCredentials = Depends(bearer),
                     db: Session = Depends(get_db)) -> User:
    token = _token_from_request(request, credentials)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Требуется авторизация")
    payload = auth_mod.decode_token(token, db, expected_type="access")
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Недействительный токен")
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active or user.deleted_at:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Пользователь не найден")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Требуются права администратора")
    return user


def require_support(user: User = Depends(get_current_user)) -> User:
    """Support sees users/payments/quality metadata, never message text."""
    if user.role not in ("admin", "support"):
        raise HTTPException(status_code=403, detail="Требуются права поддержки")
    return user
def get_owned_document(db: Session, doc_id: int, user: User):
    from .models import Document

    doc = db.query(Document).filter_by(id=doc_id, user_id=user.id).first()
    if not doc:
        raise HTTPException(404, "Документ не найден")
    return doc


def audit(db: Session, actor_id, action: str, entity: str = "",
          entity_id: str = "", before=None, after=None):
    db.add(AuditLog(actor_id=actor_id, action=action, entity=entity,
                    entity_id=str(entity_id),
                    before_json=json.dumps(before or {}, ensure_ascii=False, default=str),
                    after_json=json.dumps(after or {}, ensure_ascii=False, default=str)))
    db.commit()


def _today_counter(db: Session, user_id: int) -> UsageCounter:
    today = date.today().isoformat()
    rows = db.query(UsageCounter).filter_by(user_id=user_id, date=today).order_by(
        UsageCounter.id).all()
    if len(rows) > 1:
        # Defensive dedupe (H6): DBs created before the
        # uq_usage_counters_user_date index may hold duplicate rows for
        # one day (concurrent first-of-day inserts). Merge the counts
        # into the oldest row and drop the rest, so check_limit never
        # undercounts by reading only first().
        first = rows[0]
        for extra in rows[1:]:
            first.lawyer_requests += extra.lawyer_requests or 0
            first.chat_requests += extra.chat_requests or 0
            first.docs_generated += extra.docs_generated or 0
            first.tokens += extra.tokens or 0
            first.cost_usd += extra.cost_usd or 0
            db.delete(extra)
        db.commit()
        db.refresh(first)
        return first
    if rows:
        return rows[0]
    counter = UsageCounter(user_id=user_id, date=today)
    db.add(counter)
    try:
        db.commit()
    except IntegrityError:
        # Lost the first-of-day race against a concurrent request that
        # just created the row (unique index): re-read it.
        db.rollback()
        counter = db.query(UsageCounter).filter_by(
            user_id=user_id, date=today).first()
        if counter is None:
            raise
    db.refresh(counter)
    return counter


# kind -> (counter column, tariff limit key)
_LIMIT_KINDS = {
    "lawyer": ("lawyer_requests", "lawyer_per_day"),
    "general": ("chat_requests", "general_per_day"),
    "docs": ("docs_generated", "docs_per_month"),
}


def check_and_bump(db: Session, user: User, kind: str):
    """Atomically reserve one unit of `kind` or raise 402 (H6).

    A single ``UPDATE ... SET col = col + 1 WHERE count < limit``: the
    rowcount decides, so N concurrent requests can never all pass the
    check and all succeed — exactly `limit` of them reserve a unit.
    For "docs" the limit is monthly, so the WHERE clause compares the
    month-wide SUM across the user's counter rows. A negative limit
    (-1) means unlimited and returns immediately. On SQLite lock
    contention the statement is retried a few times.
    """
    tariff = get_tariff(user.tariff, db)
    column_name, limit_key = _LIMIT_KINDS[kind]
    limit = tariff[limit_key]
    if limit is not None and limit < 0:
        return
    column = getattr(UsageCounter, column_name)
    counter = _today_counter(db, user.id)
    for attempt in range(5):
        try:
            if kind == "docs":
                month = date.today().isoformat()[:7]
                month_total = db.query(
                    func.coalesce(func.sum(UsageCounter.docs_generated), 0)
                ).filter(UsageCounter.user_id == user.id,
                         UsageCounter.date.like(month + "%")
                         ).scalar_subquery()
                done = db.query(UsageCounter).filter(
                    UsageCounter.id == counter.id,
                    month_total < limit).update(
                    {column: column + 1}, synchronize_session=False)
            else:
                done = db.query(UsageCounter).filter(
                    UsageCounter.id == counter.id,
                    column < limit).update(
                    {column: column + 1}, synchronize_session=False)
            db.commit()
            if done == 1:
                return
            raise HTTPException(
                status_code=402,
                detail=limit_exceeded_response(tariff, kind))
        except OperationalError:
            # SQLite: concurrent writers serialize with "database is
            # locked" — back off and retry the atomic statement.
            db.rollback()
            time.sleep(0.05 * (attempt + 1))
            counter = _today_counter(db, user.id)
            continue
    raise HTTPException(503, "Сервис перегружен, попробуйте ещё раз")


def check_limit(db: Session, user: User, kind: str):
    """Raise 402 if the tariff limit for kind (lawyer|general|docs) is hit.
    Called BEFORE the model call (C-08).

    Idea #24: besides the request-count limit, enforce the daily MODEL
    COST cap (tariff max_cost_usd_per_day) for the chat kinds. The
    count limit never bounded token cost: 10 max-length messages with
    deep search cost many times more than 10 short ones, and a stolen
    token could burn real OpenRouter money up to the count limit.
    UsageCounter.cost_usd is already accumulated by bump_counter after
    every successful model call, so this is a read of existing data.
    The cap is a safety valve, not exact accounting: like the count
    check here, concurrent requests can pass together and overshoot
    slightly (the atomic check_and_bump variant cannot be used — a
    failed LLM call must not consume the limit). Mock mode spends 0.0,
    so the cap never binds there. Docs generation is template-based
    (no model call), so kind "docs" is NOT cost-checked.
    """
    tariff = get_tariff(user.tariff, db)
    counter = _today_counter(db, user.id)
    if kind == "lawyer" and counter.lawyer_requests >= tariff["lawyer_per_day"]:
        raise HTTPException(status_code=402, detail=limit_exceeded_response(tariff, "lawyer"))
    if kind == "general" and counter.chat_requests >= tariff["general_per_day"]:
        raise HTTPException(status_code=402, detail=limit_exceeded_response(tariff, "general"))
    if kind == "docs":
        month = date.today().isoformat()[:7]
        docs = db.query(UsageCounter).filter(
            UsageCounter.user_id == user.id,
            UsageCounter.date.like(month + "%")).all()
        total = sum(d.docs_generated for d in docs)
        limit = tariff["docs_per_month"]
        if limit >= 0 and total >= limit:
            raise HTTPException(status_code=402, detail=limit_exceeded_response(tariff, "docs"))
        return
    if kind in ("lawyer", "general"):
        # Idea #24: daily model-cost cap. None = unlimited; a negative
        # value is treated as unlimited too (same convention as -1 for
        # docs_per_month). Checked AFTER the count limits so the 402
        # body names the limit the user actually hit first.
        cap = tariff.get("max_cost_usd_per_day")
        if cap is not None and cap >= 0:
            spent = counter.cost_usd or 0.0
            if spent >= cap:
                raise HTTPException(
                    status_code=402,
                    detail=limit_exceeded_response(tariff, "cost"))


def bump_counter(db: Session, user_id: int, kind: str, tokens: int = 0,
                 cost_usd: float = 0.0, model: str = ""):
    """Atomic increment AFTER a successful model call (C-08).

    Uses a single UPDATE ... SET col = col + 1 so concurrent requests
    cannot lose counts.
    """
    counter = _today_counter(db, user_id)
    column = {"lawyer": UsageCounter.lawyer_requests,
              "general": UsageCounter.chat_requests,
              "docs": UsageCounter.docs_generated}.get(kind)
    if column is None:
        return
    db.query(UsageCounter).filter_by(id=counter.id).update(
        {column: column + 1,
         UsageCounter.tokens: UsageCounter.tokens + tokens,
         UsageCounter.cost_usd: UsageCounter.cost_usd + cost_usd})
    db.commit()
