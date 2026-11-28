"""Auth: bcrypt + JWT with rotation and revocation (C-01, C-05, H-05).

- No default secret: start fails without JWT_SECRET >= 32 chars.
- Access 15 min, refresh 7 days WITH rotation (each refresh issues a new
  pair and revokes the old one).
- decode_token checks type + jti + revoked flag in the sessions table.
- Password policy: 8..72 bytes; top common passwords rejected.
"""
import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt
import bcrypt

from . import config

SECRET_KEY = config.jwt_secret()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 15
REFRESH_TOKEN_EXPIRE_DAYS = 7
MAX_SESSIONS_PER_USER = 5

COMMON_PASSWORDS = {
    "password", "12345678", "qwerty123", "123456789", "11111111", "123123123",
    "admin123", "password1", "1234567890", "qwertyuiop", "letmein123",
    "welcome1", "monkey123", "dragon123", "football1", "iloveyou1",
    "sunshine1", "princess1", "master123", "superman1", "qazwsx123",
    "пароль123", "12345678a", "aaaaaaaa", "00000000", "1q2w3e4r",
}

# User types accepted at registration and in profile settings.
# Union of what the clients send: web (individual/ip/company/lawyer),
# mobile (individual/company/lawyer, plus ip/self-employed) and the QA
# suite (lawyer/individual). Anything else is rejected, never stored.
USER_TYPES = frozenset({"individual", "ip", "self-employed", "company",
                        "lawyer"})


def validate_user_type(value) -> str:
    """Normalize a user_type value; return it or raise ValueError.

    Used by RegisterIn (pydantic -> 422) and by the profile endpoint
    (caught there -> 400). Unknown values are never stored.
    """
    normalized = str(value or "").strip().lower()
    if normalized not in USER_TYPES:
        raise ValueError(
            "Неизвестный тип пользователя: допустимые значения — "
            + ", ".join(sorted(USER_TYPES)))
    return normalized


def hash_password(password: str) -> str:
    """bcrypt $2b$ hash (same format passlib produced, so existing
    password_hash values keep verifying)."""
    return bcrypt.hashpw(password.encode("utf-8"),
                         bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def validate_password_policy(password: str):
    """Return error string or None. 8..72 bytes, not a common password."""
    if not isinstance(password, str) or len(password) < 8:
        return "Пароль должен быть не короче 8 символов"
    if len(password.encode("utf-8")) > 72:
        return "Пароль должен быть не длиннее 72 байт"
    if password.lower() in COMMON_PASSWORDS:
        return "Пароль слишком простой, выберите другой"
    return None


def _make_token(data: dict, expires: timedelta) -> tuple:
    jti = str(uuid.uuid4())
    payload = dict(data)
    payload["exp"] = datetime.now(timezone.utc) + expires
    payload["jti"] = jti
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM), jti


def create_access_token(user_id: int):
    return _make_token({"sub": str(user_id), "type": "access"},
                       timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))


def create_refresh_token(user_id: int):
    return _make_token({"sub": str(user_id), "type": "refresh"},
                       timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS))


def decode_token(token: str, db, expected_type: str = "access"):
    """Decode + verify type + check jti against sessions (revoked?)."""
    from .models import Session as DbSession

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None
    if payload.get("type") != expected_type:
        return None
    jti = payload.get("jti")
    if not jti:
        return None
    column = DbSession.token_jti if expected_type == "access" else DbSession.refresh_jti
    session = db.query(DbSession).filter(column == jti).first()
    if not session or session.revoked:
        return None
    return payload


def hash_reset_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def generate_reset_code() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(6))


def hash_backup_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def generate_backup_codes(n: int = 10) -> list:
    return ["".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
                    for _ in range(8)) for _ in range(n)]


def truncate_ip(ip: str) -> str:
    """Store only a truncated IP (/24 for IPv4) — never the raw address."""
    if not ip:
        return ""
    if "." in ip and ":" not in ip:
        parts = ip.split(".")
        if len(parts) == 4:
            return ".".join(parts[:3]) + ".0"
    if ":" in ip:  # IPv6: keep first 4 groups
        parts = ip.split(":")
        return ":".join(parts[:4]) + "::"
    return ip
