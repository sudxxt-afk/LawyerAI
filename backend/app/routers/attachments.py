"""Chat attachments: upload a file, send it with a message, and have
the answer built from the file's content.

Flow: POST /chats/{id}/attachments (multipart) creates a PENDING
attachment (message_id NULL). The client sends the ids with the next
message (MessageIn.attachment_ids); send_message validates them
(this chat, still pending), passes their extracted text as context to
the answer builders, and links them to the user message in the same
commit as the answer — so a failed (503) answer never consumes the
files. Download/delete are owner-checked; the file on disk is a UUID
name, the original filename lives only in the DB.
"""
import os

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Chat, ChatAttachment, User
from ..tariffs import get_tariff
from ..uploads import safe_upload_path, validate_upload
from .review import extract_text

router = APIRouter(tags=["attachments"])

MAX_ATTACHMENTS_PER_MESSAGE = 5
MAX_ATTACHMENT_TEXT_CHARS = 20_000  # stored per file, truncated
ATTACHMENT_CONTEXT_CHARS = 12_000  # total context passed to an answer


def _get_chat(db: Session, chat_id: int, user: User) -> Chat:
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    return chat


def _att_out(a: ChatAttachment) -> dict:
    return {"id": a.id, "filename": a.filename, "mime": a.mime,
            "size_bytes": a.size_bytes,
            "text_chars": len(a.text or ""),
            "message_id": a.message_id,
            "created_at": a.created_at.isoformat() if a.created_at else None}


def build_attachment_context(rows: list) -> str:
    """Text context for the answer builders from validated rows.

    Format per file: ``Файл «name»:\n<extracted text>``. The total is
    capped so a huge file cannot blow up the prompt; the cap is applied
    per file first (storage) and across files here.
    """
    parts = []
    total = 0
    for a in rows:
        text = (a.text or "").strip()
        if not text:
            continue
        chunk = f"Файл «{a.filename}»:\n{text}"
        if total + len(chunk) > ATTACHMENT_CONTEXT_CHARS:
            remaining = ATTACHMENT_CONTEXT_CHARS - total
            if remaining > 200:
                parts.append(chunk[:remaining] + "…")
            break
        parts.append(chunk)
        total += len(chunk)
    return "\n\n".join(parts)


@router.post("/chats/{chat_id}/attachments")
async def upload_attachment(chat_id: int, file: UploadFile = File(...),
                            user: User = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    _get_chat(db, chat_id, user)
    tariff = get_tariff(user.tariff, db)
    max_bytes = int(tariff.get("max_file_mb", 5) or 5) * 1024 * 1024
    data = await file.read()
    ext = validate_upload(file.filename or "", data, max_bytes)
    text = extract_text(file.filename or "", data, ext)
    path = safe_upload_path(ext)
    with open(path, "wb") as fh:
        fh.write(data)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    att = ChatAttachment(
        chat_id=chat_id, user_id=user.id, message_id=None,
        filename=(file.filename or "file")[:255],
        mime=file.content_type or "", size_bytes=len(data),
        path=path, text=text[:MAX_ATTACHMENT_TEXT_CHARS])
    db.add(att)
    db.commit()
    db.refresh(att)
    return _att_out(att)


@router.get("/chats/{chat_id}/attachments")
def list_attachments(chat_id: int,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    _get_chat(db, chat_id, user)
    rows = (db.query(ChatAttachment).filter_by(chat_id=chat_id)
            .order_by(ChatAttachment.created_at).all())
    return [_att_out(a) for a in rows]


@router.get("/chats/{chat_id}/attachments/{att_id}/download")
def download_attachment(chat_id: int, att_id: int,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    _get_chat(db, chat_id, user)
    att = (db.query(ChatAttachment)
           .filter_by(id=att_id, chat_id=chat_id).first())
    if not att or not att.path or not os.path.exists(att.path):
        raise HTTPException(404, "Вложение не найдено")
    return FileResponse(att.path, filename=att.filename,
                        media_type=att.mime or "application/octet-stream")


@router.delete("/chats/{chat_id}/attachments/{att_id}")
def delete_attachment(chat_id: int, att_id: int,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    _get_chat(db, chat_id, user)
    att = (db.query(ChatAttachment)
           .filter_by(id=att_id, chat_id=chat_id).first())
    if not att:
        raise HTTPException(404, "Вложение не найдено")
    if att.message_id is not None:
        # Linked files are part of the message history, like the
        # message itself they cannot be deleted separately.
        raise HTTPException(400, "Отправленное вложение удалить нельзя: "
                                 "оно часть истории сообщений")
    path = att.path
    db.delete(att)
    db.commit()
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass
    return {"ok": True}
