"""Auth: argon2id + JWT with rotation and revocation (C-01, C-05, H-05).

- No default secret: start fails without JWT_SECRET >= 32 chars.
- Access 15 min, refresh 7 days WITH rotation (each refresh issues a new
  pair and revokes the old one).
- decode_token checks type + jti + revoked flag in the sessions table.
- Password policy: 8..72 bytes; top common passwords rejected.
- Passwords are hashed with argon2id (OWASP params, see _HASHER);
  legacy bcrypt $2b$/$2a$ hashes still verify and are re-hashed to
  argon2id on the next successful login (see needs_rehash /
  verify_and_upgrade and the login endpoint).
"""
import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import (InvalidHashError, VerificationError,
                               VerifyMismatchError)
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


# Argon2id hasher (OWASP recommendations, 2026): time_cost=2,
# memory_cost=19456 (19 MiB), parallelism=1, hash_len=32, salt_len=16.
# Used directly via argon2-cffi, without passlib.
_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1,
                         hash_len=32, salt_len=16)

_BCRYPT_PREFIXES = ("$2b$", "$2a$")


def hash_password(password: str) -> str:
    """argon2id hash ($argon2id$v=19$m=19456,t=2,p=1$...)."""
    return _HASHER.hash(password)


def _is_bcrypt_hash(hashed: str) -> bool:
    return hashed.startswith(_BCRYPT_PREFIXES)


def _verify_argon2(plain: str, hashed: str) -> bool:
    try:
        return _HASHER.verify(hashed, plain)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    except Exception:
        return False


def _verify_bcrypt(plain: str, hashed: str) -> bool:
    # Legacy hashes only: bcrypt is used directly, not via passlib
    # (passlib is unmaintained and breaks on bcrypt >= 4.1).
    # A bcrypt hash is exactly 60 chars: $2b$CC$ + 53 base64 chars.
    # Anything else is rejected BEFORE checkpw: bcrypt 4.x panics
    # (PanicException, a BaseException) on malformed input instead of
    # returning False, and a corrupted DB value must never crash login.
    if not re.fullmatch(r"\$2[ab]\$\d{2}\$[./A-Za-z0-9]{53}", hashed):
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def verify_password(plain: str, hashed: str) -> bool:
    """Check a password against an argon2id hash or a legacy bcrypt
    ($2b$/$2a$) hash. Unknown or corrupted hashes never verify."""
    if not isinstance(plain, str) or not isinstance(hashed, str) or not hashed:
        return False
    if hashed.startswith("$argon2"):
        return _verify_argon2(plain, hashed)
    if _is_bcrypt_hash(hashed):
        return _verify_bcrypt(plain, hashed)
    return False


def needs_rehash(hashed: str) -> bool:
    """True when a stored hash should be replaced with a fresh argon2id
    hash: any bcrypt hash, an argon2id hash with outdated parameters,
    or an unknown/corrupted value (verify would fail for it anyway,
    so migration only ever runs after a successful check)."""
    if not isinstance(hashed, str) or not hashed:
        return True
    if _is_bcrypt_hash(hashed):
        return True
    if hashed.startswith("$argon2"):
        try:
            return _HASHER.check_needs_rehash(hashed)
        except Exception:
            return True
    return True


def verify_and_upgrade(plain: str, hashed: str) -> tuple:
    """Verify the password; if it matches but the stored hash is
    outdated (see needs_rehash), also return a fresh argon2id hash.

    Returns (ok, new_hash_or_None): new_hash is None when the
    password is wrong or no upgrade is needed.
    """
    if not verify_password(plain, hashed):
        return False, None
    if needs_rehash(hashed):
        return True, hash_password(plain)
    return True, None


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
