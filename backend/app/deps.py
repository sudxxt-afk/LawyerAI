"""Shared dependencies: current user, admin/support guards, usage limits,
audit (C-04, C-08, H-08)."""
import json
from datetime import date

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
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
    user = db.query(User).get(int(payload["sub"]))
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


def get_owned_chat(db: Session, chat_id: int, user: User):
    from .models import Chat

    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        # 404, not 403 — do not reveal that someone else's resource exists
        raise HTTPException(404, "Диалог не найден")
    return chat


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
    counter = db.query(UsageCounter).filter_by(user_id=user_id, date=today).first()
    if not counter:
        counter = UsageCounter(user_id=user_id, date=today)
        db.add(counter)
        db.commit()
        db.refresh(counter)
    return counter


def check_limit(db: Session, user: User, kind: str):
    """Raise 402 if the tariff limit for kind (lawyer|general|docs) is hit.
    Called BEFORE the model call (C-08)."""
    tariff = get_tariff(user.tariff)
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
