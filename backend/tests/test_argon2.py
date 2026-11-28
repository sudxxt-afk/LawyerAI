"""Argon2id password hashing (IDEAS.md #5) + legacy bcrypt migration.

New passwords are hashed with argon2id (OWASP params); old bcrypt
$2b$/$2a$ hashes still verify and are upgraded to argon2id on the
next successful login.
"""
import uuid

import bcrypt
from argon2 import PasswordHasher

from app.auth import (hash_password, needs_rehash, verify_and_upgrade,
                      verify_password)


def _legacy_bcrypt_hash(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"),
                         bcrypt.gensalt()).decode("utf-8")


def test_hash_is_argon2id_with_owasp_params():
    h = hash_password("StrongPass123")
    assert h.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    # same password, different salt -> different hash
    assert hash_password("StrongPass123") != h


def test_verify_argon2_correct_and_wrong():
    h = hash_password("StrongPass123")
    assert verify_password("StrongPass123", h) is True
    assert verify_password("WrongPass123", h) is False


def test_legacy_bcrypt_verifies_and_needs_rehash():
    legacy = _legacy_bcrypt_hash("StrongPass123")
    assert legacy.startswith("$2b$")
    assert verify_password("StrongPass123", legacy) is True
    assert verify_password("WrongPass123", legacy) is False
    assert needs_rehash(legacy) is True


def test_verify_and_upgrade_legacy_returns_argon2():
    legacy = _legacy_bcrypt_hash("StrongPass123")
    ok, new_hash = verify_and_upgrade("StrongPass123", legacy)
    assert ok is True
    assert new_hash is not None
    assert new_hash.startswith("$argon2id$")
    assert verify_password("StrongPass123", new_hash) is True


def test_verify_and_upgrade_argon2_no_upgrade_needed():
    h = hash_password("StrongPass123")
    assert needs_rehash(h) is False
    ok, new_hash = verify_and_upgrade("StrongPass123", h)
    assert (ok, new_hash) == (True, None)


def test_verify_and_upgrade_wrong_password():
    h = hash_password("StrongPass123")
    assert verify_and_upgrade("WrongPass123", h) == (False, None)
    legacy = _legacy_bcrypt_hash("StrongPass123")
    assert verify_and_upgrade("WrongPass123", legacy) == (False, None)


def test_outdated_argon2_params_need_rehash():
    weak = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1,
                          hash_len=32, salt_len=16).hash("StrongPass123")
    assert weak.startswith("$argon2id$")
    assert needs_rehash(weak) is True
    ok, new_hash = verify_and_upgrade("StrongPass123", weak)
    assert ok is True
    assert new_hash.startswith("$argon2id$v=19$m=19456,t=2,p=1$")


def test_corrupted_hash_never_verifies():
    for bad in ("", "not-a-hash", "$argon2id$v=19$m=19456,t=2,p=1$bad",
                "$2b$12$short", None):
        assert verify_password("StrongPass123", bad) is False
        assert verify_and_upgrade("StrongPass123", bad) == (False, None)


def test_login_migrates_bcrypt_hash_to_argon2(client):
    """A user with a legacy bcrypt hash gets an argon2id hash stored
    after one successful login; the next login still works."""
    from app.db import SessionLocal
    from app.models import User

    email = f"legacy-{uuid.uuid4().hex[:8]}@example.com"
    db = SessionLocal()
    try:
        db.add(User(email=email,
                    password_hash=_legacy_bcrypt_hash("StrongPass123"),
                    name="Legacy User", user_type="individual",
                    consent_given=True))
        db.commit()
    finally:
        db.close()

    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    assert r.status_code == 200, r.text

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email).first()
        assert user.password_hash.startswith("$argon2id$")
        assert verify_password("StrongPass123", user.password_hash) is True
    finally:
        db.close()

    # second login with the migrated hash still works
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    assert r.status_code == 200, r.text


def test_login_with_wrong_password_does_not_migrate(client):
    from app.db import SessionLocal
    from app.models import User

    email = f"legacy-{uuid.uuid4().hex[:8]}@example.com"
    db = SessionLocal()
    try:
        db.add(User(email=email,
                    password_hash=_legacy_bcrypt_hash("StrongPass123"),
                    name="Legacy User", user_type="individual",
                    consent_given=True))
        db.commit()
    finally:
        db.close()

    r = client.post("/api/auth/login",
                    json={"email": email, "password": "WrongPass123"})
    assert r.status_code == 401

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email).first()
        assert user.password_hash.startswith("$2b$")
    finally:
        db.close()
