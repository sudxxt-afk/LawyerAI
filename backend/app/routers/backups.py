"""Admin DB backups (IDEAS.md #27): create / list / download / restore / delete.

Only admins (deps.require_admin): a backup contains every user, chat and
document, so it never leaves the admin boundary. Every action is audit-logged.

Honest limits, stated in the responses and API.md:
- Restore works for SQLite only (the default deployment). A Postgres
  backup can be created (pg_dump) but restores manually via psql — the
  endpoint answers 501 instead of pretending.
- Restore replaces the whole database with the snapshot state, so the
  backups table itself reverts to the snapshot: the restored backup's own
  row disappears from the list afterwards. The file on disk stays.
- The passphrase is typed on every create/restore and is never stored.
  Lose it and the backup is unreadable — by design.
"""
import hashlib

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import backups as backups_mod
from ..config import DATABASE_URL
from ..db import engine, get_db
from ..deps import audit, require_admin
from ..models import Backup, User

router = APIRouter(tags=["backups"])


class BackupPassphrase(BaseModel):
    passphrase: str = Field(min_length=12, max_length=256)


def _out(row: Backup) -> dict:
    return {"id": row.id, "filename": row.filename, "db_kind": row.db_kind,
            "size_bytes": row.size_bytes, "sha256": row.sha256,
            "created_at": row.created_at.isoformat() if row.created_at else ""}


def _safe_path(row: Backup):
    """Backup filename from the DB row; never let it escape BACKUP_DIR."""
    name = row.filename or ""
    if not name or "/" in name or "\\" in name or name.startswith("."):
        raise HTTPException(404, "Файл бэкапа не найден на диске")
    path = backups_mod.backup_dir() / name
    if not path.exists():
        raise HTTPException(404, "Файл бэкапа не найден на диске")
    return path


@router.post("/admin/backups")
def create_backup(body: BackupPassphrase,
                  admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)):
    try:
        blob, kind = backups_mod.create_backup_data(DATABASE_URL,
                                                    body.passphrase)
    except backups_mod.BackupUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    directory = backups_mod.backup_dir()
    directory.mkdir(parents=True, exist_ok=True)
    filename = backups_mod.backup_filename(kind)
    (directory / filename).write_bytes(blob)
    row = Backup(filename=filename, db_kind=kind, size_bytes=len(blob),
                 sha256=hashlib.sha256(blob).hexdigest(),
                 created_by=admin.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, admin.id, "backup_create", "backup", row.id,
          after={"filename": filename, "db_kind": kind,
                 "size_bytes": len(blob)})
    return _out(row)


@router.get("/admin/backups")
def list_backups(admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    rows = (db.query(Backup).order_by(Backup.id.desc()).all())
    return [_out(r) for r in rows]


@router.get("/admin/backups/{backup_id}/download")
def download_backup(backup_id: int,
                    admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    row = db.get(Backup, backup_id)
    if not row:
        raise HTTPException(404, "Бэкап не найден")
    path = _safe_path(row)
    audit(db, admin.id, "backup_download", "backup", row.id,
          after={"filename": row.filename})
    return FileResponse(path, media_type="application/octet-stream",
                        filename=row.filename)


@router.post("/admin/backups/{backup_id}/restore")
def restore_backup(backup_id: int, body: BackupPassphrase,
                   admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)):
    row = db.get(Backup, backup_id)
    if not row:
        raise HTTPException(404, "Бэкап не найден")
    if row.db_kind != "sqlite":
        raise HTTPException(
            501, "Восстановление бэкапа Postgres не автоматизировано: "
            "восстановите дамп вручную через psql")
    path = _safe_path(row)
    backup_id_value = row.id
    filename_value = row.filename
    try:
        data = backups_mod.decrypt_backup(path.read_bytes(),
                                          body.passphrase)
        backups_mod.restore_sqlite(
            backups_mod.sqlite_path(DATABASE_URL), data)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    # The restore replaced the database file under the pooled connections.
    db.rollback()
    engine.dispose()
    audit(db, admin.id, "backup_restore", "backup", backup_id_value,
          after={"filename": filename_value, "db_kind": "sqlite"})
    return {"restored": True, "backup_id": backup_id_value,
            "db_kind": "sqlite",
            "note": "База восстановлена из снимка. Таблица бэкапов вернулась "
                    "к состоянию на момент снимка: запись этого бэкапа может "
                    "исчезнуть из списка, файл на диске сохранён."}


@router.delete("/admin/backups/{backup_id}")
def delete_backup(backup_id: int,
                  admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)):
    row = db.get(Backup, backup_id)
    if not row:
        raise HTTPException(404, "Бэкап не найден")
    name = row.filename
    path = backups_mod.backup_dir() / name if name else None
    if path is not None and path.exists() and "/" not in name:
        path.unlink()
    db.delete(row)
    db.commit()
    audit(db, admin.id, "backup_delete", "backup", backup_id,
          after={"filename": name})
    return {"deleted": True, "backup_id": backup_id}
