"""Export user data archive + account deletion (plan 13, 152-ФЗ)."""
import io
import json
import zipfile
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Chat, Document, Message, User

router = APIRouter(tags=["export"])


@router.post("/export")
def export_data(user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    chats = db.query(Chat).filter_by(user_id=user.id).all()
    docs = db.query(Document).filter_by(user_id=user.id).all()
    payload = {
        "profile": {"email": user.email, "name": user.name,
                    "company": user.company, "tariff": user.tariff},
        "chats": [],
        "documents": [{"id": d.id, "title": d.title,
                       "template_slug": d.template_slug,
                       "status": d.status} for d in docs],
        "exported_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
    }
    for c in chats:
        msgs = db.query(Message).filter_by(chat_id=c.id).order_by(Message.id).all()
        payload["chats"].append({
            "id": c.id, "mode": c.mode, "title": c.title,
            "messages": [{"role": m.role, "content": m.content,
                          "created_at": m.created_at.isoformat() if m.created_at else None}
                         for m in msgs],
        })
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data.json", json.dumps(payload, ensure_ascii=False, indent=2))
        # Generated files, not just metadata: the user gets the actual
        # contracts back (docx/pdf), not a list of titles.
        import os

        from ..models import DocumentVersion
        for doc in docs:
            for v in db.query(DocumentVersion).filter_by(
                    document_id=doc.id).order_by(
                    DocumentVersion.version).all():
                for path, suffix in ((v.docx_path, "docx"),
                                     (v.pdf_path, "pdf")):
                    if path and os.path.exists(path):
                        arc = (f"documents/{doc.id}-v{v.version}-"
                               f"{doc.title or 'document'}.{suffix}")
                        z.write(path, arc)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition":
                                      "attachment; filename=lawyerai-export.zip"})


@router.delete("/account")
def delete_account(user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """152-ФЗ, ст. 14: по запросу пользователя — реальное удаление всех
    его персональных данных, а не только soft-delete.

    Deletes: documents + their files (docx/pdf), chats + messages,
    reviews, payments, search logs, usage counters, user settings,
    sessions, then the User row itself. Auth tokens stop working once
    the user row is gone. This is irreversible.
    """
    from ..models import (AuditLog, Payment, Review, SearchLog, Setting,
                          UsageCounter)
    from ..models import Session as UserSession
    from .documents import _delete_document_files

    user_id = user.id
    stats = {}
    docs = db.query(Document).filter_by(user_id=user_id).all()
    for doc in docs:
        _delete_document_files(db, doc)
    stats["documents"] = len(docs)
    db.query(Document).filter_by(user_id=user_id).delete()
    chats = db.query(Chat).filter_by(user_id=user_id).all()
    stats["chats"] = len(chats)
    for chat in chats:
        db.query(Message).filter_by(chat_id=chat.id).delete()
    db.query(Chat).filter_by(user_id=user_id).delete()
    stats["reviews"] = db.query(Review).filter_by(user_id=user_id).delete()
    stats["payments"] = db.query(Payment).filter_by(user_id=user_id).delete()
    stats["search_logs"] = db.query(SearchLog).filter_by(
        user_id=user_id).delete()
    stats["usage_counters"] = db.query(UsageCounter).filter_by(
        user_id=user_id).delete()
    stats["settings"] = db.query(Setting).filter(
        Setting.key == f"user:{user_id}").delete()
    stats["sessions"] = db.query(UserSession).filter_by(
        user_id=user_id).delete()
    db.query(AuditLog).filter_by(actor_id=user_id).delete()
    from ..models import PromptVersion
    db.query(PromptVersion).filter_by(created_by=user_id).update(
        {"created_by": None})
    db.delete(user)
    db.commit()
    return {"ok": True, "deleted": stats,
            "message": "Все ваши данные удалены"}
