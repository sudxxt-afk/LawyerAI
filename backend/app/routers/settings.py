"""Settings (user + admin), prompts, tariffs (plan 13)."""
import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import auth as auth_mod
from ..db import get_db
from ..deps import audit, get_current_user, require_admin
from ..models import PromptVersion, Setting, User
from ..search import SEARCH_DEFAULTS, WHITELIST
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
    "search": {**SEARCH_DEFAULTS, "whitelist": list(WHITELIST)},
    "tariffs": {k: {"price": v["price"], "lawyer_per_day": v["lawyer_per_day"],
                    "docs_per_month": v["docs_per_month"]}
                for k, v in TARIFFS.items()},
    "system": {"maintenance": False, "registration_open": True},
}


def _get_setting(db: Session, key: str, default: dict) -> dict:
    row = db.get(Setting, key)
    if row:
        try:
            return json.loads(row.value_json or "{}")
        except ValueError:
            return default
    return default


def _set_setting(db: Session, key: str, value: dict, user_id: int):
    row = db.get(Setting, key)
    payload = json.dumps(value, ensure_ascii=False)
    if row:
        row.value_json = payload
        row.updated_by = user_id
        row.updated_at = datetime.now(timezone.utc)
    else:
        db.add(Setting(key=key, value_json=payload, updated_by=user_id))
    db.commit()


def _merge_defaults(defaults: dict, stored: dict) -> dict:
    """Deep-merge stored settings over defaults (one level of sections)."""
    merged = {**defaults, **(stored or {})}
    for section, default in defaults.items():
        if isinstance(default, dict):
            merged[section] = {**default, **(stored or {}).get(section, {})}
    return merged


def _deep_merge(base: dict, overlay: dict) -> dict:
    """Recursive deep merge: nested dicts merge key-wise, anything else
    is replaced. PUT must deep-merge like GET does (M-A3) — the old
    shallow ``{**current, **body}`` replaced a whole section, so PUT
    and GET disagreed about the effective settings."""
    out = dict(base or {})
    for key, value in (overlay or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def get_user_settings_dict(db: Session, user_id: int) -> dict:
    """Merged user settings (defaults + stored). Read by chats/documents
    so the settings the user saves actually drive behaviour."""
    return _merge_defaults(
        DEFAULT_USER_SETTINGS,
        _get_setting(db, f"user:{user_id}", DEFAULT_USER_SETTINGS))


def get_admin_settings_dict(db: Session) -> dict:
    """Merged admin settings (defaults + stored). Read by llm (models),
    main (maintenance) and auth (registration_open)."""
    return _merge_defaults(
        DEFAULT_ADMIN_SETTINGS,
        _get_setting(db, "admin", DEFAULT_ADMIN_SETTINGS))


def _user_settings_response(db: Session, user: User) -> dict:
    """The GET /settings shape: defaults + stored + live user fields."""
    data = _get_setting(db, f"user:{user.id}", DEFAULT_USER_SETTINGS)
    return {**DEFAULT_USER_SETTINGS, **data,
            "profile": {**DEFAULT_USER_SETTINGS["profile"],
                        **data.get("profile", {}),
                        "name": user.name, "email": user.email,
                        "company": user.company, "inn": user.inn,
                        "phone": user.phone, "region": user.region}}


@router.get("/settings")
def get_settings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _user_settings_response(db, user)


@router.put("/settings")
def put_settings(body: dict[str, dict[str, Any]],
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Save user settings.

    M-A3: the body is validated by Pydantic — every section must be a
    dict, so ``{"profile": "name"}`` is 422, not a 500 — and merged
    DEEP, so a partial section update never wipes the section's other
    keys. The response is the same shape GET returns, so GET and PUT
    agree about the effective settings.
    """
    current = _get_setting(db, f"user:{user.id}", DEFAULT_USER_SETTINGS)
    merged = _deep_merge(current, body)
    profile = body.get("profile", {})
    for field in ("name", "company", "inn", "phone", "region"):
        if field in profile and profile[field] is not None \
                and not isinstance(profile[field], str):
            raise HTTPException(422, f"profile.{field} должен быть строкой")
    for field in ("name", "company", "inn", "phone", "region"):
        if field in profile:
            setattr(user, field, profile[field])
    if "user_type" in profile:
        try:
            user.user_type = auth_mod.validate_user_type(
                profile["user_type"])
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    db.commit()
    _set_setting(db, f"user:{user.id}", merged, user.id)
    return _user_settings_response(db, user)


@router.get("/settings/admin")
def get_admin_settings(admin: User = Depends(require_admin),
                       db: Session = Depends(get_db)):
    return _get_setting(db, "admin", DEFAULT_ADMIN_SETTINGS)


@router.put("/settings/admin")
def put_admin_settings(body: dict[str, dict[str, Any]],
                       admin: User = Depends(require_admin),
                       db: Session = Depends(get_db)):
    # Tariff overrides apply immediately to limits and prices, so a
    # bad value stored here would silently break billing: validate the
    # block up front (422), the same rules get_effective_tariffs()
    # enforces defensively when reading.
    from ..tariffs import _TARIFF_OVERRIDE_FIELDS

    tariffs_block = (body or {}).get("tariffs")
    if tariffs_block is not None:
        if not isinstance(tariffs_block, dict):
            raise HTTPException(422, "tariffs должен быть объектом")
        for tariff_id, patch in tariffs_block.items():
            if tariff_id not in TARIFFS:
                raise HTTPException(422, f"Неизвестный тариф: {tariff_id}")
            if not isinstance(patch, dict):
                raise HTTPException(422, f"tariffs.{tariff_id} должен быть объектом")
            for key, value in patch.items():
                if key not in _TARIFF_OVERRIDE_FIELDS:
                    raise HTTPException(422, f"tariffs.{tariff_id}.{key} не редактируется")
                if isinstance(value, bool) or not isinstance(value, int):
                    raise HTTPException(422, f"tariffs.{tariff_id}.{key} должен быть целым числом")
                if value < _TARIFF_OVERRIDE_FIELDS[key]:
                    raise HTTPException(422, f"tariffs.{tariff_id}.{key} не может быть меньше {_TARIFF_OVERRIDE_FIELDS[key]}")
    current = _get_setting(db, "admin", DEFAULT_ADMIN_SETTINGS)
    merged = _deep_merge(current, body)
    _set_setting(db, "admin", merged, admin.id)
    audit(db, admin.id, "update_admin_settings", "settings", "admin",
          before=current, after=merged)
    # Maintenance flag is cached in main.py — drop the cache so the new
    # value takes effect on the next request, not after the TTL.
    try:
        from ..main import reset_maintenance_cache
        reset_maintenance_cache()
    except Exception:
        pass
    return merged


@router.get("/tariffs")
def list_tariffs(db: Session = Depends(get_db)):
    """Public tariff list — the EFFECTIVE tariffs (admin overrides
    applied), so the Pricing page shows the prices the admin set and
    the prices subscribe() actually charges."""
    from ..tariffs import get_effective_tariffs

    tariffs = get_effective_tariffs(db)
    return [{**t, "price_kopecks": t["price"] * 100}
            for t in tariffs.values()]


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
