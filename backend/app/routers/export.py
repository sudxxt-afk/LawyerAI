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
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition":
                                      "attachment; filename=lawyerai-export.zip"})


@router.delete("/account")
def delete_account(user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    user.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
    user.is_active = False
    user.email = f"deleted_{user.id}@deleted.local"
    db.commit()
    return {"ok": True}
