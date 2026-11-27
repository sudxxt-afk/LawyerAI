"""Settings (user + admin), prompts, tariffs (plan 13)."""
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import audit, get_current_user, require_admin
from ..models import PromptVersion, Setting, User
from ..tariffs import TARIFFS

router = APIRouter(tags=["settings"])

DEFAULT_USER_SETTINGS = {
    "profile": {"name": "", "user_type": "individual", "company": "",
                "inn": "", "phone": "", "region": "", "timezone": "Europe/Moscow"},
    "chats": {"lawyer_style": "simple", "search_depth": "deep",
              "show_sources": True, "auto_title": True, "save_history": True},
    "documents": {"default_format": "docx", "numbering": "auto",
                  "trash_days": 30},
    "notifications": {"email_receipts": True, "email_tariff_end": True,
                      "email_news": False, "push_all": True},
    "security": {"two_factor": False},
    "appearance": {"theme": "light", "chat_font_size": "normal"},
}

DEFAULT_ADMIN_SETTINGS = {
    "models": {"lawyer_model": "deepseek/deepseek-chat-v3.1",
               "cheap_model": "deepseek/deepseek-chat-v3.1",
               "lawyer_temperature": 0.25, "general_temperature": 0.7},
    "search": {"whitelist": ["pravo.gov.ru", "vsrf.ru", "sudact.ru",
                             "consultant.ru", "base.garant.ru"],
               "web_search_enabled": True, "max_sources": 5,
               # P3 sources (open sections only, paywall never bypassed):
               "consultant_enabled": True, "garant_enabled": True},
    "tariffs": {k: {"price": v["price"], "lawyer_per_day": v["lawyer_per_day"],
                    "docs_per_month": v["docs_per_month"]}
                for k, v in TARIFFS.items()},
    "system": {"maintenance": False, "registration_open": True},
}


def _get_setting(db: Session, key: str, default: dict) -> dict:
    row = db.query(Setting).get(key)
    if row:
        try:
            return json.loads(row.value_json or "{}")
        except ValueError:
            return default
    return default


def _set_setting(db: Session, key: str, value: dict, user_id: int):
    row = db.query(Setting).get(key)
    payload = json.dumps(value, ensure_ascii=False)
    if row:
        row.value_json = payload
        row.updated_by = user_id
        row.updated_at = datetime.utcnow()
    else:
        db.add(Setting(key=key, value_json=payload, updated_by=user_id))
    db.commit()


@router.get("/settings")
def get_settings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    data = _get_setting(db, f"user:{user.id}", DEFAULT_USER_SETTINGS)
    return {**DEFAULT_USER_SETTINGS, **data,
            "profile": {**DEFAULT_USER_SETTINGS["profile"],
                        **data.get("profile", {}),
                        "name": user.name, "email": user.email,
                        "company": user.company, "inn": user.inn,
                        "phone": user.phone, "region": user.region}}


@router.put("/settings")
def put_settings(body: dict, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    current = _get_setting(db, f"user:{user.id}", DEFAULT_USER_SETTINGS)
    merged = {**current, **body}
    profile = body.get("profile", {})
    for field in ("name", "company", "inn", "phone", "region"):
        if field in profile:
            setattr(user, field, profile[field])
    if "user_type" in profile:
        user.user_type = profile["user_type"]
    db.commit()
    _set_setting(db, f"user:{user.id}", merged, user.id)
    return merged


@router.get("/settings/admin")
def get_admin_settings(admin: User = Depends(require_admin),
                       db: Session = Depends(get_db)):
    return _get_setting(db, "admin", DEFAULT_ADMIN_SETTINGS)


@router.put("/settings/admin")
def put_admin_settings(body: dict, admin: User = Depends(require_admin),
                       db: Session = Depends(get_db)):
    current = _get_setting(db, "admin", DEFAULT_ADMIN_SETTINGS)
    merged = {**current, **body}
    _set_setting(db, "admin", merged, admin.id)
    audit(db, admin.id, "update_admin_settings", "settings", "admin",
          before=current, after=merged)
    return merged


@router.get("/tariffs")
def list_tariffs():
    return [{**t, "price_kopecks": t["price"] * 100} for t in TARIFFS.values()]


class PromptIn(BaseModel):
    kind: str
    text: str


@router.get("/prompts")
def list_prompts(admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    rows = db.query(PromptVersion).order_by(PromptVersion.kind,
                                            PromptVersion.version.desc()).all()
    return [{"id": p.id, "kind": p.kind, "text": p.text, "version": p.version,
             "active": p.active,
             "created_at": p.created_at.isoformat() if p.created_at else None}
            for p in rows]


@router.post("/prompts")
def create_prompt(data: PromptIn, admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)):
    if data.kind not in ("lawyer", "general", "review", "title", "clause"):
        raise HTTPException(400, "Неизвестный тип промпта")
    last = db.query(PromptVersion).filter_by(kind=data.kind).order_by(
        PromptVersion.version.desc()).first()
    version = (last.version + 1) if last else 1
    db.query(PromptVersion).filter_by(kind=data.kind).update({"active": False})
    p = PromptVersion(kind=data.kind, text=data.text, version=version,
                      active=True, created_by=admin.id)
    db.add(p)
    db.commit()
    db.refresh(p)
    audit(db, admin.id, "create_prompt", "prompt", p.id,
          after={"kind": data.kind, "version": version})
    return {"id": p.id, "kind": p.kind, "version": p.version, "active": True}
