"""Cases (folders): group chats and documents by matter (IDEAS.md #30).

A case is a named, optionally colour-labelled folder owned by one
user. Chats and documents carry a nullable ``case_id``: binding moves
an object into a case, unbinding (or deleting the case) only clears
the link — the chat/document itself is never deleted with the case.
Every endpoint is owner-only: a foreign case or object is 404, never
403, same as the chat/document endpoints. Mutations are audit-logged.
"""
import os
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..case_export import GENERATED_DIR, build_case_pdf
from ..db import get_db
from ..deps import audit, get_current_user
from ..models import (Case, Chat, ChatAttachment, Document, Message, User)

router = APIRouter(tags=["cases"])

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class CaseCreate(BaseModel):
    title: str = ""
    color: str = ""


class CasePatch(BaseModel):
    title: str | None = None
    color: str | None = None


def _case_out(c: Case, db: Session = None) -> dict:
    out = {"id": c.id, "title": c.title, "color": c.color,
           "created_at": c.created_at.isoformat() if c.created_at else None,
           "updated_at": c.updated_at.isoformat() if c.updated_at else None}
    if db is not None:
        out["chats_count"] = db.query(Chat).filter_by(case_id=c.id).count()
        out["documents_count"] = db.query(Document).filter_by(
            case_id=c.id).count()
    return out


def get_owned_case(db: Session, case_id: int, user: User) -> Case:
    """The user's own case, or 404 (foreign cases look the same as
    missing ones — the id is never confirmed to exist)."""
    case = db.query(Case).filter_by(id=case_id, user_id=user.id).first()
    if not case:
        raise HTTPException(404, "Дело не найдено")
    return case


def _check_color(color: str):
    if color and not _COLOR_RE.match(color):
        raise HTTPException(422, "Цвет — hex-код вида #RRGGBB")


@router.get("/cases")
def list_cases(user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    rows = (db.query(Case).filter_by(user_id=user.id)
            .order_by(Case.updated_at.desc()).all())
    return [_case_out(c, db) for c in rows]


@router.post("/cases", status_code=201)
def create_case(data: CaseCreate, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _check_color(data.color)
    title = (data.title or "").strip() or "Новое дело"
    if len(title) > 255:
        raise HTTPException(422, "Название дела — до 255 символов")
    case = Case(user_id=user.id, title=title, color=data.color or "")
    db.add(case)
    db.commit()
    db.refresh(case)
    audit(db, user.id, "case.create", entity="case", entity_id=case.id,
          after={"title": case.title, "color": case.color})
    return _case_out(case, db)


@router.get("/cases/{case_id}")
def get_case(case_id: int, user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    return _case_out(get_owned_case(db, case_id, user), db)


@router.patch("/cases/{case_id}")
def patch_case(case_id: int, data: CasePatch,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    case = get_owned_case(db, case_id, user)
    if data.title is not None:
        title = data.title.strip()
        if not title:
            raise HTTPException(422, "Название дела не может быть пустым")
        if len(title) > 255:
            raise HTTPException(422, "Название дела — до 255 символов")
    if data.color is not None:
        _check_color(data.color)
    before = {"title": case.title, "color": case.color}
    if data.title is not None:
        case.title = data.title.strip()
    if data.color is not None:
        case.color = data.color
    case.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    audit(db, user.id, "case.update", entity="case", entity_id=case.id,
          before=before,
          after={"title": case.title, "color": case.color})
    return _case_out(case, db)


@router.delete("/cases/{case_id}")
def delete_case(case_id: int, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    case = get_owned_case(db, case_id, user)
    # Unbind, never delete: the chats and documents stay, only their
    # link to the case is cleared.
    db.query(Chat).filter_by(case_id=case.id).update({"case_id": None})
    db.query(Document).filter_by(case_id=case.id).update({"case_id": None})
    before = {"title": case.title, "color": case.color}
    db.delete(case)
    db.commit()
    audit(db, user.id, "case.delete", entity="case", entity_id=case.id,
          before=before)
    return {"ok": True}


def _bind_chat(db: Session, case: Case, chat_id: int, user: User) -> Chat:
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    return chat


def _bind_document(db: Session, case: Case, doc_id: int, user: User) -> Document:
    doc = db.query(Document).filter_by(id=doc_id, user_id=user.id).first()
    if not doc:
        raise HTTPException(404, "Документ не найден")
    return doc


@router.post("/cases/{case_id}/chats/{chat_id}")
def bind_chat(case_id: int, chat_id: int,
              user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    case = get_owned_case(db, case_id, user)
    chat = _bind_chat(db, case, chat_id, user)
    before = {"case_id": chat.case_id}
    chat.case_id = case.id
    chat.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    audit(db, user.id, "case.bind_chat", entity="case", entity_id=case.id,
          before=before, after={"case_id": case.id, "chat_id": chat.id})
    return {"ok": True, "chat_id": chat.id, "case_id": case.id}


@router.delete("/cases/{case_id}/chats/{chat_id}")
def unbind_chat(case_id: int, chat_id: int,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    case = get_owned_case(db, case_id, user)
    chat = _bind_chat(db, case, chat_id, user)
    if chat.case_id != case.id:
        raise HTTPException(404, "Диалог не в этом деле")
    before = {"case_id": chat.case_id}
    chat.case_id = None
    chat.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    audit(db, user.id, "case.unbind_chat", entity="case",
          entity_id=case.id, before=before,
          after={"case_id": None, "chat_id": chat.id})
    return {"ok": True, "chat_id": chat.id, "case_id": None}


@router.post("/cases/{case_id}/documents/{doc_id}")
def bind_document(case_id: int, doc_id: int,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    case = get_owned_case(db, case_id, user)
    doc = _bind_document(db, case, doc_id, user)
    before = {"case_id": doc.case_id}
    doc.case_id = case.id
    doc.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    audit(db, user.id, "case.bind_document", entity="case",
          entity_id=case.id, before=before,
          after={"case_id": case.id, "document_id": doc.id})
    return {"ok": True, "document_id": doc.id, "case_id": case.id}


@router.delete("/cases/{case_id}/documents/{doc_id}")
def unbind_document(case_id: int, doc_id: int,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    case = get_owned_case(db, case_id, user)
    doc = _bind_document(db, case, doc_id, user)
    if doc.case_id != case.id:
        raise HTTPException(404, "Документ не в этом деле")
    before = {"case_id": doc.case_id}
    doc.case_id = None
    doc.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    audit(db, user.id, "case.unbind_document", entity="case",
          entity_id=case.id, before=before,
          after={"case_id": None, "document_id": doc.id})
    return {"ok": True, "document_id": doc.id, "case_id": None}


@router.get("/cases/{case_id}/export-pdf")
def export_case_pdf(case_id: int, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Export the whole case to PDF (IDEAS.md #34).

    Every consultation in the case (chronological, with sources) plus
    the list of the case's documents — one file to hand to a lawyer,
    keep in the archive, or attach to a filing. Owner only: a foreign
    case is 404, same as the other case endpoints. The file is
    generated on the fly into GENERATED_DIR and served with an
    ASCII-only filename (Cyrillic in Content-Disposition breaks
    latin-1), same as the chat export (#18).
    """
    case = get_owned_case(db, case_id, user)
    chats = (db.query(Chat).filter_by(case_id=case.id, user_id=user.id)
             .order_by(Chat.id).all())
    documents = (db.query(Document).filter_by(case_id=case.id,
                                              user_id=user.id)
                 .order_by(Document.id).all())
    bundled = []
    for chat in chats:
        messages = (db.query(Message).filter_by(chat_id=chat.id)
                    .order_by(Message.id).all())
        attachments = db.query(ChatAttachment).filter_by(
            chat_id=chat.id).all()
        bundled.append((chat, messages, attachments))
    path = os.path.join(GENERATED_DIR, f"case_{case.id}.pdf")
    build_case_pdf(case, bundled, documents, path)
    safe_name = (f"case_{case.id}_"
                 f"{datetime.now(timezone.utc).strftime('%Y%m%d')}.pdf")
    return FileResponse(path, media_type="application/pdf",
                        filename=safe_name,
                        headers={"Content-Disposition":
                                 f'attachment; filename="{safe_name}"',
                                 "X-Content-Type-Options": "nosniff"})
