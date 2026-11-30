"""Encrypted DB backups (IDEAS.md #27): crypto round-trip, snapshot/restore,
admin API (create/list/download/restore/delete) and its auth boundaries.

Restore test note: it snapshots the test DB, creates a disposable user,
restores, and checks the user is gone — the DB returns exactly to the
snapshot state. ``seed()`` runs afterwards (idempotent) so later test
files see the seeded admin/demo users again.
"""
import hashlib
import sqlite3

import pytest

from app import backups as backups_mod
from app.backups import (BackupUnavailable, create_backup_data,
                         decrypt_backup, encrypt_backup, restore_sqlite,
                         snapshot_sqlite, sqlite_path, validate_passphrase)

PASSPHRASE = "correct horse battery staple"


# --- pure crypto ---------------------------------------------------------

def test_encrypt_decrypt_roundtrip():
    blob = encrypt_backup(b"SQLite format 3\x00payload", PASSPHRASE)
    assert blob.startswith(b"LAWBK1")
    assert decrypt_backup(blob, PASSPHRASE) == b"SQLite format 3\x00payload"


def test_decrypt_wrong_passphrase():
    blob = encrypt_backup(b"secret", PASSPHRASE)
    with pytest.raises(ValueError, match="Неверная парольная фраза"):
        decrypt_backup(blob, "wrong passphrase here")


def test_decrypt_tampered_blob():
    blob = bytearray(encrypt_backup(b"secret", PASSPHRASE))
    blob[-1] ^= 0xFF  # flip a bit inside the Fernet token
    with pytest.raises(ValueError, match="Неверная парольная фраза"):
        decrypt_backup(bytes(blob), PASSPHRASE)


def test_decrypt_not_a_backup():
    with pytest.raises(ValueError, match="не является бэкапом"):
        decrypt_backup(b"plain text, no magic", PASSPHRASE)


def test_passphrase_too_short():
    with pytest.raises(ValueError, match="12"):
        validate_passphrase("short")
    with pytest.raises(ValueError, match="12"):
        encrypt_backup(b"x", "short")


# --- sqlite path / snapshot / restore on scratch files ------------------

def test_sqlite_path_parsing():
    assert str(sqlite_path("sqlite:////tmp/x.db")) == "/tmp/x.db"
    assert str(sqlite_path("sqlite:///./data/lawyerai.db")) == "data/lawyerai.db"
    assert str(sqlite_path("sqlite:///data/lawyerai.db")) == "data/lawyerai.db"
    with pytest.raises(BackupUnavailable):
        sqlite_path("sqlite:///:memory:")
    with pytest.raises(BackupUnavailable):
        sqlite_path("mysql://user@host/db")


def test_snapshot_restore_roundtrip(tmp_path):
    db_file = tmp_path / "orig.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.execute("INSERT INTO t VALUES (1, 'one'), (2, 'two')")
    conn.commit()
    conn.close()

    snap = snapshot_sqlite(db_file)
    assert snap.startswith(b"SQLite format 3\x00")

    # Mutate the live DB, then restore and check the rows are back.
    conn = sqlite3.connect(str(db_file))
    conn.execute("DELETE FROM t WHERE id = 2")
    conn.execute("INSERT INTO t VALUES (3, 'three')")
    conn.commit()
    conn.close()

    restore_sqlite(db_file, snap)
    conn = sqlite3.connect(str(db_file))
    rows = conn.execute("SELECT id, v FROM t ORDER BY id").fetchall()
    conn.close()
    assert rows == [(1, "one"), (2, "two")]


def test_restore_rejects_non_sqlite(tmp_path):
    db_file = tmp_path / "orig.db"
    db_file.write_bytes(b"")
    with pytest.raises(ValueError, match="не является файлом SQLite"):
        restore_sqlite(db_file, b"not a database at all")


def test_restore_rejects_corrupt_sqlite(tmp_path):
    db_file = tmp_path / "orig.db"
    db_file.write_bytes(b"")
    bad = bytearray(b"SQLite format 3\x00" + b"\x00" * 100)
    with pytest.raises(ValueError, match="целостности"):
        restore_sqlite(db_file, bytes(bad))


def test_snapshot_missing_file(tmp_path):
    with pytest.raises(BackupUnavailable, match="не найден"):
        snapshot_sqlite(tmp_path / "nope.db")


def test_create_backup_data_sqlite(tmp_path):
    db_file = tmp_path / "live.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.execute("INSERT INTO t VALUES ('x')")
    conn.commit()
    conn.close()
    blob, kind = create_backup_data(f"sqlite:///{db_file}", PASSPHRASE)
    assert kind == "sqlite"
    raw = decrypt_backup(blob, PASSPHRASE)
    assert raw.startswith(b"SQLite format 3\x00")


def test_dump_postgres_without_pg_dump(monkeypatch):
    monkeypatch.setattr(backups_mod.shutil, "which", lambda *a, **k: None)
    with pytest.raises(BackupUnavailable, match="pg_dump не установлен"):
        backups_mod.dump_postgres(
            "postgresql://user:pass@localhost:5432/lawyerai")


# --- admin API -----------------------------------------------------------

def _create(client, admin_headers, monkeypatch, tmp_path, passphrase=PASSPHRASE):
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    r = client.post("/api/admin/backups", json={"passphrase": passphrase},
                    headers=admin_headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_create_list_download_admin(client, admin_headers, monkeypatch, tmp_path):
    body = _create(client, admin_headers, monkeypatch, tmp_path)
    assert body["db_kind"] == "sqlite"
    assert body["filename"].endswith(".lawbk")
    assert body["size_bytes"] > 100
    assert len(body["sha256"]) == 64
    assert (tmp_path / body["filename"]).exists()

    r = client.get("/api/admin/backups", headers=admin_headers)
    assert r.status_code == 200
    assert body["id"] in [b["id"] for b in r.json()]

    r = client.get(f"/api/admin/backups/{body['id']}/download",
                   headers=admin_headers)
    assert r.status_code == 200
    assert hashlib.sha256(r.content).hexdigest() == body["sha256"]
    raw = decrypt_backup(r.content, PASSPHRASE)
    assert raw.startswith(b"SQLite format 3\x00")
    # The snapshot really holds the seeded admin user.
    conn = sqlite3.connect(":memory:")
    conn.deserialize(raw)
    row = conn.execute(
        "SELECT email FROM users WHERE email='admin@lawyerai.ru'").fetchone()
    conn.close()
    assert row is not None


def test_create_short_passphrase_422(client, admin_headers, monkeypatch, tmp_path):
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    r = client.post("/api/admin/backups", json={"passphrase": "short"},
                    headers=admin_headers)
    assert r.status_code == 422


def test_backups_forbidden_for_user(client, user_headers, monkeypatch, tmp_path):
    headers, _email = user_headers
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    assert client.get("/api/admin/backups", headers=headers).status_code == 403
    assert client.post("/api/admin/backups",
                       json={"passphrase": PASSPHRASE},
                       headers=headers).status_code == 403


def test_backups_unauthorized_without_token(client, monkeypatch, tmp_path):
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    assert client.get("/api/admin/backups").status_code == 401
    assert client.post("/api/admin/backups",
                       json={"passphrase": PASSPHRASE}).status_code == 401


def test_restore_wrong_passphrase_400(client, admin_headers, monkeypatch, tmp_path):
    body = _create(client, admin_headers, monkeypatch, tmp_path)
    r = client.post(f"/api/admin/backups/{body['id']}/restore",
                    json={"passphrase": "wrong passphrase here"},
                    headers=admin_headers)
    assert r.status_code == 400


def test_restore_roundtrip_via_api(client, admin_headers, monkeypatch, tmp_path):
    body = _create(client, admin_headers, monkeypatch, tmp_path)

    # Disposable user, created AFTER the snapshot.
    import uuid
    email = f"disposable-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "name": "Disposable", "consent": True})
    assert r.status_code == 200, r.text
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    assert r.status_code == 200, r.text

    r = client.post(f"/api/admin/backups/{body['id']}/restore",
                    json={"passphrase": PASSPHRASE}, headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["restored"] is True

    # The disposable user is gone; the seeded admin still logs in.
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    assert r.status_code in (401, 404)
    from app.seed import seed
    seed()
    r = client.post("/api/auth/login",
                    json={"email": "admin@lawyerai.ru",
                          "password": "TestAdminPassword123"})
    assert r.status_code == 200, r.text


def test_delete_backup(client, admin_headers, monkeypatch, tmp_path):
    body = _create(client, admin_headers, monkeypatch, tmp_path)
    r = client.delete(f"/api/admin/backups/{body['id']}",
                      headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["deleted"] is True
    assert not (tmp_path / body["filename"]).exists()
    r = client.get("/api/admin/backups", headers=admin_headers)
    assert body["id"] not in [b["id"] for b in r.json()]
    r = client.get(f"/api/admin/backups/{body['id']}/download",
                   headers=admin_headers)
    assert r.status_code == 404


def test_download_missing_backup_404(client, admin_headers):
    r = client.get("/api/admin/backups/999999/download",
                   headers=admin_headers)
    assert r.status_code == 404
