"""Auth endpoints (API contract) with C-01/C-05 hardening.

- Lockout: 5 failed logins (same IP+email) -> block 15 min
  (Redis-backed via rate_store, in-memory fallback; IDEAS.md #28).
- Password policy: 8..72 bytes, common passwords rejected.
- Reset codes: sha256 hash in DB, TTL 10 min, max 5 attempts, one active.
- 2FA: TOTP (pyotp) + one-time backup codes (hashed).
- Refresh rotation: each refresh issues a new pair and revokes the old one.
- Cookie: HttpOnly SameSite=Lax access-token cookie + token in body.
- Password change / DELETE session -> revoke ALL user sessions.
"""
from datetime import datetime, timedelta, timezone

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel
from pydantic import field_validator
from sqlalchemy.orm import Session

from .. import auth as auth_mod
from .. import config
from ..db import get_db
from ..deps import (COOKIE_NAME, _token_from_request, audit, bearer,
                    get_current_user)
from ..models import PasswordReset, Session as DbSession, User
from ..rate_store import get_rate_store

router = APIRouter(tags=["auth"])

# --- login lockout (IDEAS.md #28): counters live in the shared rate
# store (Redis when configured, in-memory fallback). One store key per
# (ip, email); the store derives the fails counter and the blocked flag.
LOCKOUT_AFTER = 5
LOCKOUT_SECONDS = 900  # 15 min


def _client_ip(request: Request) -> str:
    # H-NEW-2: X-Forwarded-For is honoured only from a trusted proxy
    # (config.TRUSTED_PROXY_IPS); otherwise the direct peer is used.
    return config.client_ip(request)


def _lockout_key(ip: str, email: str) -> str:
    return f"{ip}|{email.lower()}"


def _is_blocked(ip: str, email: str) -> bool:
    return get_rate_store().is_blocked(_lockout_key(ip, email))


def _record_fail(ip: str, email: str):
    store = get_rate_store()
    key = _lockout_key(ip, email)
    fails = store.record_fail(key, LOCKOUT_SECONDS)
    if fails >= LOCKOUT_AFTER:
        store.set_blocked(key, LOCKOUT_SECONDS)


def _clear_fails(ip: str, email: str):
    get_rate_store().clear(_lockout_key(ip, email))


def _email_str(v: str) -> str:
    # Plain str (not EmailStr): the seeded admin uses .local, which
    # email-validator rejects as a reserved name.
    if not isinstance(v, str) or "@" not in v or "." not in v.split("@")[-1]:
        raise ValueError("Некорректный email")
    return v.strip().lower()


class RegisterIn(BaseModel):
    email: str
    password: str
    name: str = ""
    consent: bool = False
    # Sent by web and mobile; was silently dropped before (the field
    # did not exist in the schema). Saved on the User row.
    user_type: str = "individual"

    _check_email = field_validator("email", mode="before")(_email_str)
    _check_user_type = field_validator("user_type", mode="before")(
        auth_mod.validate_user_type)


class LoginIn(BaseModel):
    email: str
    password: str
    totp_code: str = ""

    _check_email = field_validator("email", mode="before")(_email_str)


class ForgotIn(BaseModel):
    email: str

    _check_email = field_validator("email", mode="before")(_email_str)


class ResetIn(BaseModel):
    email: str
    code: str
    new_password: str

    _check_email = field_validator("email", mode="before")(_email_str)


class ChangePasswordIn(BaseModel):
    old_password: str
    new_password: str


class StepUpIn(BaseModel):
    """Step-up proof for sensitive actions (M-S3): the current password
    OR a valid TOTP code. Either one suffices; at least one is required."""
    password: str = ""
    totp_code: str = ""


def _require_step_up(user: User, data: "StepUpIn | None"):
    """Raise 401 unless the request carries a valid step-up proof."""
    data = data or StepUpIn()
    if auth_mod.verify_step_up(user, data.password, data.totp_code):
        return
    raise HTTPException(
        401, "Требуется подтверждение: текущий пароль или код 2FA")


class TotpEnableIn(BaseModel):
    code: str


def _user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name,
            "user_type": u.user_type, "company": u.company, "inn": u.inn,
            "phone": u.phone, "region": u.region, "tariff": u.tariff,
            "role": u.role, "is_admin": u.role == "admin",
            "totp_enabled": u.totp_enabled,
            "created_at": u.created_at.isoformat() if u.created_at else None}


def _issue_tokens(db: Session, user: User, request: Request):
    """Create a new token pair + session row; enforce max 5 sessions."""
    access, access_jti = auth_mod.create_access_token(user.id)
    refresh, refresh_jti = auth_mod.create_refresh_token(user.id)
    active = db.query(DbSession).filter_by(user_id=user.id, revoked=False).order_by(
        DbSession.created_at).all()
    while len(active) >= auth_mod.MAX_SESSIONS_PER_USER:
        oldest = active.pop(0)
        oldest.revoked = True
    db.add(DbSession(user_id=user.id, token_jti=access_jti,
                     refresh_jti=refresh_jti,
                     device=request.headers.get("user-agent", "")[:255],
                     ip=auth_mod.truncate_ip(_client_ip(request))))
    db.commit()
    return {"access_token": access, "refresh_token": refresh,
            "token_type": "bearer"}


def _set_cookie(response: Response, access_token: str):
    response.set_cookie(COOKIE_NAME, access_token, httponly=True,
                        secure=config.COOKIE_SECURE, samesite="lax",
                        max_age=auth_mod.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
                        path="/api")


def _revoke_all_sessions(db: Session, user_id: int):
    db.query(DbSession).filter_by(user_id=user_id).update({"revoked": True})
    db.commit()


@router.post("/auth/register")
def register(data: RegisterIn, request: Request, response: Response,
             db: Session = Depends(get_db)):
    # 152-ФЗ: registration requires explicit consent to personal-data
    # processing — the checkbox is mandatory, not decorative.
    if not data.consent:
        raise HTTPException(
            400, "Требуется согласие на обработку персональных данных")
    # Admin switch: registration can be closed without a redeploy.
    from .settings import get_admin_settings_dict
    if not get_admin_settings_dict(db).get("system", {}).get(
            "registration_open", True):
        raise HTTPException(403, "Регистрация временно закрыта")
    err = auth_mod.validate_password_policy(data.password)
    if err:
        raise HTTPException(400, err)
    if db.query(User).filter_by(email=data.email.lower()).first():
        # Email-existence leak (review LOW): the response must not
        # confirm that the email is taken, and the attempt is rate
        # limited like any other registration (main.py no longer exempts
        # duplicates). Full indistinguishability would need a
        # confirmation-email flow; the neutral message + 3/hour/IP limit
        # is the fix within this codebase.
        raise HTTPException(
            400, "Не удалось создать аккаунт с этим email. Проверьте "
                 "введённые данные или войдите в существующий аккаунт.")
    user = User(email=data.email.lower(),
                password_hash=auth_mod.hash_password(data.password),
                name=data.name, user_type=data.user_type,
                consent_given=bool(data.consent))
    db.add(user)
    db.commit()
    db.refresh(user)
    audit(db, user.id, "register", "user", user.id)
    tokens = _issue_tokens(db, user, request)
    _set_cookie(response, tokens["access_token"])
    return {"user": _user_out(user), **tokens}


@router.post("/auth/login")
def login(data: LoginIn, request: Request, response: Response,
          db: Session = Depends(get_db)):
    ip = _client_ip(request)
    if _is_blocked(ip, data.email):
        raise HTTPException(429, "Слишком много неудачных попыток. "
                                 "Повторите через 15 минут.")
    user = db.query(User).filter_by(email=data.email.lower()).first()
    if not user or not auth_mod.verify_password(data.password, user.password_hash):
        _record_fail(ip, data.email)
        raise HTTPException(401, "Неверный email или пароль")
    # M-A2: the blocked-account check runs BEFORE the rehash commit, so
    # a blocked account never gets a password-hash rewrite on login.
    if not user.is_active:
        raise HTTPException(403, "Аккаунт заблокирован")
    # Legacy bcrypt hashes are transparently upgraded to argon2id on
    # the first successful login (no user action, no API change).
    if auth_mod.needs_rehash(user.password_hash):
        user.password_hash = auth_mod.hash_password(data.password)
        db.commit()
    if user.totp_enabled:
        code = (data.totp_code or "").strip()
        ok = False
        secret = auth_mod.decrypt_totp_secret(user.totp_secret or "")
        if code and secret:
            ok = pyotp.TOTP(secret).verify(code, valid_window=1)
        if not ok and code:
            # one-time backup code? (salted slow hash, M-S7 scheme)
            import json as _json
            hashes = _json.loads(user.backup_codes_json or "[]")
            matched = next((h for h in hashes
                            if auth_mod.verify_backup_code(code, h)), None)
            if matched is not None:
                hashes.remove(matched)
                user.backup_codes_json = _json.dumps(hashes)
                db.commit()
                ok = True
        if not ok:
            # M-S2: a wrong TOTP/backup code counts toward lockout like
            # a wrong password — otherwise the 6-digit code is
            # brute-forceable forever. An empty code is just the initial
            # challenge ("enter your code"), not a failed guess.
            if code:
                _record_fail(ip, data.email)
            raise HTTPException(401, {"detail": "totp_required",
                                      "message": "Введите код из приложения-аутентификатора"})
        # H5: a legacy plaintext secret that just verified is
        # re-encrypted on this successful use.
        if secret and not auth_mod.is_totp_secret_encrypted(
                user.totp_secret or ""):
            user.totp_secret = auth_mod.encrypt_totp_secret(secret)
            db.commit()
    _clear_fails(ip, data.email)
    tokens = _issue_tokens(db, user, request)
    _set_cookie(response, tokens["access_token"])
    return {"user": _user_out(user), **tokens}


def _handle_refresh_reuse(token: str, db: Session):
    """Refresh-token reuse detection (M-S8).

    A refresh token that fails the revocation check in decode_token is
    either garbage — or a token that was already rotated. If it was
    rotated (a revoked session row exists for its jti) AND the user
    still has a live session (the attacker's rotated session), the token
    was stolen: revoke the whole family and write an audit row. If no
    live session remains (e.g. the user logged out), it is just a dead
    token — plain 401, no alarm.
    """
    payload = auth_mod.decode_token_payload(token, expected_type="refresh")
    if not payload:
        return
    old = db.query(DbSession).filter_by(
        refresh_jti=payload.get("jti")).first()
    if not old or not old.revoked:
        return
    live = db.query(DbSession).filter_by(
        user_id=old.user_id, revoked=False).first()
    if not live:
        return
    _revoke_all_sessions(db, old.user_id)
    audit(db, old.user_id, "refresh_token_reuse", "session",
          payload.get("jti"),
          after={"reason": "revoked refresh token presented again; "
                          "all sessions revoked"})


@router.post("/auth/refresh")
def refresh(body: dict, request: Request, response: Response,
            db: Session = Depends(get_db)):
    payload = auth_mod.decode_token(body.get("refresh_token", ""), db,
                                    expected_type="refresh")
    if not payload:
        _handle_refresh_reuse(body.get("refresh_token", ""), db)
        raise HTTPException(401, "Недействительный refresh-токен")
    user = db.get(User, int(payload["sub"]))
    # M-A2: a blocked/deleted account must not keep refreshing until
    # its 7-day token expires.
    if not user or not user.is_active or user.deleted_at:
        raise HTTPException(401, "Пользователь не найден")
    # rotation: revoke the old session row, issue a fresh pair
    old = db.query(DbSession).filter_by(refresh_jti=payload.get("jti")).first()
    if old:
        old.revoked = True
        db.commit()
    tokens = _issue_tokens(db, user, request)
    _set_cookie(response, tokens["access_token"])
    return {"access_token": tokens["access_token"],
            "refresh_token": tokens["refresh_token"], "token_type": "bearer"}


@router.post("/auth/logout")
def logout(request: Request, response: Response,
           credentials: HTTPAuthorizationCredentials = Depends(bearer),
           user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # The token is taken the same way get_current_user reads it: Bearer
    # header first, lawyerai_token cookie second. Before this fix only
    # the cookie was read, so a Bearer client (mobile app) logged out
    # without revoking anything — its refresh token stayed alive 7 days.
    # The session row holds both the access jti and the refresh jti, so
    # revoking it kills the refresh token too.
    token = _token_from_request(request, credentials)
    if token:
        payload = auth_mod.decode_token(token, db, expected_type="access")
        if payload:
            db.query(DbSession).filter_by(token_jti=payload.get("jti")).update(
                {"revoked": True})
            db.commit()
    response.delete_cookie(COOKIE_NAME, path="/api")
    return {"ok": True}


@router.get("/auth/me")
def me(user: User = Depends(get_current_user)):
    return _user_out(user)


@router.post("/auth/change-password")
def change_password(data: ChangePasswordIn, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if not auth_mod.verify_password(data.old_password, user.password_hash):
        raise HTTPException(401, "Неверный текущий пароль")
    err = auth_mod.validate_password_policy(data.new_password)
    if err:
        raise HTTPException(400, err)
    user.password_hash = auth_mod.hash_password(data.new_password)
    db.commit()
    _revoke_all_sessions(db, user.id)
    audit(db, user.id, "change_password", "user", user.id)
    return {"ok": True, "message": "Пароль изменён, все сессии завершены"}


@router.post("/auth/forgot")
def forgot(data: ForgotIn, db: Session = Depends(get_db)):
    # Identical response whether the email exists or not (C-05, M-05).
    # C-NEW-1: the reset code is NEVER returned in the response — it is
    # sent to the user's email only. Until SMTP is configured, password
    # reset is honestly unavailable (503) instead of a fake "sent".
    from .. import mail

    if not mail.smtp_configured():
        raise HTTPException(
            503, "Восстановление пароля временно недоступно: почтовый "
                 "сервер не настроен. Обратитесь к администратору сервиса.")
    user = db.query(User).filter_by(email=data.email.lower()).first()
    if user:
        db.query(PasswordReset).filter_by(email=data.email.lower(), used=False).update(
            {"used": True})
        code = auth_mod.generate_reset_code()
        db.add(PasswordReset(
            email=data.email.lower(),
            code_hash=auth_mod.hash_reset_code(code),
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=10)))
        db.commit()
        if not mail.send_reset_code(data.email.lower(), code):
            raise HTTPException(
                503, "Не удалось отправить письмо с кодом, попробуйте позже")
    return {"ok": True, "message": "Если такой email есть, код отправлен"}


@router.post("/auth/reset")
def reset(data: ResetIn, db: Session = Depends(get_db)):
    err = auth_mod.validate_password_policy(data.new_password)
    if err:
        raise HTTPException(400, err)
    row = db.query(PasswordReset).filter_by(
        email=data.email.lower(), used=False).order_by(
        PasswordReset.created_at.desc()).first()
    if not row or row.expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
        raise HTTPException(400, "Неверный или истёкший код")
    if row.attempts >= 5:
        row.used = True
        db.commit()
        raise HTTPException(400, "Превышено число попыток, запросите новый код")
    if not auth_mod.verify_reset_code(data.code, row.code_hash):
        row.attempts += 1
        db.commit()
        raise HTTPException(400, "Неверный код")
    user = db.query(User).filter_by(email=data.email.lower()).first()
    if not user:
        raise HTTPException(400, "Неверный код")
    row.used = True
    user.password_hash = auth_mod.hash_password(data.new_password)
    db.commit()
    _revoke_all_sessions(db, user.id)
    return {"ok": True}


# --- 2FA (TOTP) ---
@router.post("/auth/2fa/setup")
def setup_2fa(data: StepUpIn | None = None,
              user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    # M-S3: setup needs step-up auth — a stolen session alone must not
    # let an attacker plant their own authenticator (setup returns the
    # secret, so setup+enable would lock the victim out). A password
    # is required here (2FA is not enabled yet, so no TOTP exists).
    _require_step_up(user, data)
    if user.totp_enabled:
        raise HTTPException(400, "2FA уже включена")
    secret = pyotp.random_base32()
    # H5: the secret is stored encrypted, never verbatim.
    user.totp_secret = auth_mod.encrypt_totp_secret(secret)
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="LawyerAI")
    return {"secret": secret, "otpauth_url": uri}


@router.post("/auth/2fa/enable")
def enable_2fa(data: TotpEnableIn, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    if not user.totp_secret:
        raise HTTPException(400, "Сначала выполните настройку 2FA")
    # M-S3: the code itself is the step-up proof (possession of the
    # authenticator) — no extra password is needed here.
    secret = auth_mod.decrypt_totp_secret(user.totp_secret)
    if not secret or not pyotp.TOTP(secret).verify(data.code.strip(), valid_window=1):
        raise HTTPException(400, "Неверный код")
    user.totp_enabled = True
    # H5: a legacy plaintext secret that just verified is re-encrypted.
    user.totp_secret = auth_mod.encrypt_totp_secret(secret)
    import json as _json
    codes = auth_mod.generate_backup_codes()
    user.backup_codes_json = _json.dumps(
        [auth_mod.hash_backup_code(c) for c in codes])
    db.commit()
    _revoke_all_sessions(db, user.id)
    return {"ok": True, "backup_codes": codes,
            "message": "Сохраните резервные коды: каждый работает один раз"}


@router.post("/auth/2fa/disable")
def disable_2fa(data: TotpEnableIn, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    if not user.totp_enabled:
        raise HTTPException(400, "2FA не включена")
    # M-S3: the code itself is the step-up proof (possession of the
    # authenticator) — a stolen session alone cannot switch 2FA off.
    secret = auth_mod.decrypt_totp_secret(user.totp_secret or "")
    if not secret or not pyotp.TOTP(secret).verify(data.code.strip(), valid_window=1):
        raise HTTPException(400, "Неверный код")
    user.totp_enabled = False
    user.totp_secret = ""
    user.backup_codes_json = "[]"
    db.commit()
    _revoke_all_sessions(db, user.id)
    return {"ok": True}


@router.get("/auth/sessions")
def sessions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(DbSession).filter_by(user_id=user.id, revoked=False).all()
    return [{"id": s.id, "device": s.device, "ip": s.ip,
             "created_at": s.created_at.isoformat() if s.created_at else None}
            for s in rows]


@router.delete("/auth/sessions/{session_id}")
def revoke_session(session_id: int, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    s = db.query(DbSession).filter_by(id=session_id, user_id=user.id).first()
    if not s:
        raise HTTPException(404, "Сессия не найдена")
    # Per security policy: deleting a session revokes ALL user sessions.
    _revoke_all_sessions(db, user.id)
    audit(db, user.id, "revoke_sessions", "session", session_id)
    return {"ok": True}
