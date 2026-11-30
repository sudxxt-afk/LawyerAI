"""Encrypted database backups (IDEAS.md #27 — second half of backlog #7).

Only admins use this (see routers/backups.py). A backup is a consistent
snapshot of the configured database, encrypted with a passphrase the admin
types on every create/restore — the passphrase is NEVER stored, so a stolen
backup file alone is useless.

Format: ``LAWBK1`` magic + 16-byte random salt + Fernet token. The Fernet
key is PBKDF2-HMAC-SHA256 (390 000 iterations, OWASP 2023) over the
passphrase; Fernet itself adds its own IV, timestamp and HMAC, so a
tampered file fails decryption instead of restoring garbage.

SQLite (the default deployment) is snapshotted with the sqlite3 backup API,
so the file is consistent even while the server is running — never a raw
``shutil.copy`` of a live database. Postgres is dumped with ``pg_dump``
(plain format); restore of a Postgres backup is intentionally NOT automated
here — it needs a DBA decision (``psql`` against the right database), and
the endpoint says so honestly with 501 instead of pretending.

Backups live in ``BACKUP_DIR`` (default ``backend/data/backups`` — inside
the ``lawyerai_data`` Docker volume, so ``docker compose down`` keeps
them; only ``down -v`` wipes them).
"""
import base64
import hashlib
import os
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC = b"LAWBK1"
SALT_LEN = 16
KDF_ITERATIONS = 390_000  # OWASP 2023 for PBKDF2-HMAC-SHA256
MIN_PASSPHRASE_LEN = 12
MAX_PASSPHRASE_LEN = 512


class BackupError(Exception):
    """Base class: something about the backup failed."""


class BackupUnavailable(BackupError):
    """This deployment cannot produce a backup (missing tool, wrong DB)."""


def validate_passphrase(passphrase) -> str:
    """Passphrase rules, shared by the module and the API schema."""
    if (not isinstance(passphrase, str)
            or len(passphrase) < MIN_PASSPHRASE_LEN
            or len(passphrase) > MAX_PASSPHRASE_LEN):
        raise ValueError(
            "Парольная фраза бэкапа — от 12 до 512 символов")
    return passphrase


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                     iterations=KDF_ITERATIONS)
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


def encrypt_backup(data: bytes, passphrase: str) -> bytes:
    """Encrypt raw database bytes; returns MAGIC + salt + Fernet token."""
    validate_passphrase(passphrase)
    salt = os.urandom(SALT_LEN)
    token = Fernet(_derive_key(passphrase, salt)).encrypt(data)
    return MAGIC + salt + token


def decrypt_backup(blob: bytes, passphrase: str) -> bytes:
    """Inverse of encrypt_backup; wrong passphrase/corruption → ValueError."""
    validate_passphrase(passphrase)
    if (len(blob) < len(MAGIC) + SALT_LEN + 1
            or not blob.startswith(MAGIC)):
        raise ValueError("Файл не является бэкапом LawyerAI")
    salt = blob[len(MAGIC):len(MAGIC) + SALT_LEN]
    token = blob[len(MAGIC) + SALT_LEN:]
    try:
        return Fernet(_derive_key(passphrase, salt)).decrypt(token)
    except InvalidToken:
        raise ValueError(
            "Неверная парольная фраза или повреждённый файл бэкапа"
        ) from None


def backup_dir() -> Path:
    """Where backup files live; read per call so tests can override it."""
    raw = os.environ.get("BACKUP_DIR", "")
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parent.parent / "data" / "backups"


def backup_filename(db_kind_: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"lawyerai-backup-{stamp}-{db_kind_}.lawbk"


def db_kind(database_url: str) -> str:
    scheme = urlparse(database_url).scheme.lower()
    if scheme.startswith("sqlite"):
        return "sqlite"
    if scheme.startswith("postgres"):
        return "postgresql"
    return "unsupported"


def sqlite_path(database_url: str) -> Path:
    """File path of a sqlite DATABASE_URL.

    SQLAlchemy's own rule after ``sqlite:///``: a path starting with ``//``
    is absolute (``sqlite:////tmp/x.db`` → ``/tmp/x.db``); a single
    leading ``/`` is just the separator of a RELATIVE path
    (``sqlite:///data/x.db`` and ``sqlite:///./data/x.db`` both mean the
    relative ``data/x.db``, resolved against the process working
    directory — exactly how SQLAlchemy opens it). ``:memory:`` has no
    file and cannot be backed up.
    """
    parsed = urlparse(database_url)
    if not parsed.scheme.lower().startswith("sqlite"):
        raise BackupUnavailable(
            f"Бэкапы SQLite невозможны для баз {parsed.scheme}")
    raw = unquote(parsed.netloc + parsed.path)
    if raw.startswith("//"):
        raw = raw[1:]  # absolute path
    elif raw.startswith("/"):
        raw = raw[1:]  # relative path, leading slash is a separator
    if raw in ("", ":memory:"):
        raise BackupUnavailable(
            "Бэкап базы в памяти (:memory:) невозможен")
    return Path(raw)


def snapshot_sqlite(db_path) -> bytes:
    """Consistent snapshot of a live SQLite file via the backup API."""
    path = Path(db_path)
    if not path.exists():
        raise BackupUnavailable(f"Файл базы данных не найден: {path}")
    with tempfile.TemporaryDirectory() as tmp:
        dump = Path(tmp) / "snapshot.db"
        src = sqlite3.connect(path.resolve().as_uri() + "?mode=ro",
                              uri=True)
        try:
            dst = sqlite3.connect(str(dump))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        return dump.read_bytes()


def restore_sqlite(db_path, data: bytes) -> None:
    """Restore a snapshot into the live SQLite file (backup API).

    The bytes must be a SQLite file that passes ``integrity_check`` —
    anything else is refused before a single page is written.
    """
    if not data.startswith(b"SQLite format 3\x00"):
        raise ValueError("Бэкап не является файлом SQLite")
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "restore.db"
        src_path.write_bytes(data)
        src = sqlite3.connect(str(src_path))
        try:
            try:
                row = src.execute("PRAGMA integrity_check").fetchone()
            except sqlite3.Error:
                raise ValueError(
                    "Бэкап не прошёл проверку целостности "
                    "(файл не является базой SQLite)") from None
            if not row or row[0] != "ok":
                raise ValueError(
                    "Бэкап не прошёл проверку целостности (integrity_check)")
            dst = sqlite3.connect(str(Path(db_path)))
            try:
                src.backup(dst)
            except sqlite3.Error as exc:
                raise ValueError(
                    f"Восстановление бэкапа не удалось: {exc}") from None
            finally:
                dst.close()
        finally:
            src.close()


def dump_postgres(database_url: str) -> bytes:
    """Plain-format pg_dump of a Postgres DATABASE_URL.

    The password travels via the PGPASSWORD environment variable, never
    on the command line (it would be visible in ``ps``). Nothing from
    the URL is ever echoed into an error message.
    """
    if shutil.which("pg_dump") is None:
        raise BackupUnavailable(
            "pg_dump не установлен — бэкап Postgres недоступен "
            "в этом окружении")
    parsed = urlparse(database_url)
    env = dict(os.environ)
    if parsed.password:
        env["PGPASSWORD"] = unquote(parsed.password)
    cmd = ["pg_dump", "--format=plain", "--no-owner", "--no-privileges"]
    if parsed.hostname:
        cmd += ["--host", parsed.hostname]
    if parsed.port:
        cmd += ["--port", str(parsed.port)]
    if parsed.username:
        cmd += ["--username", unquote(parsed.username)]
    cmd.append(unquote(parsed.path.lstrip("/")))
    proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=600)
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise BackupUnavailable(
            "pg_dump завершился с ошибкой: "
            + (tail[-1] if tail else f"код {proc.returncode}"))
    return proc.stdout


def create_backup_data(database_url: str, passphrase: str):
    """Snapshot + encrypt; returns ``(encrypted_blob, db_kind)``."""
    validate_passphrase(passphrase)
    kind = db_kind(database_url)
    if kind == "sqlite":
        raw = snapshot_sqlite(sqlite_path(database_url))
    elif kind == "postgresql":
        raw = dump_postgres(database_url)
    else:
        scheme = database_url.split("://", 1)[0]
        raise BackupUnavailable(
            f"Бэкапы не поддерживаются для баз {scheme}")
    return encrypt_backup(raw, passphrase), kind


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
