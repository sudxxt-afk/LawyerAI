"""Admin: stats, users, quality queue, audit log (plan 16)."""

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import audit, require_admin, require_support
from ..models import AuditLog, Chat, Document, Message, Payment, User

router = APIRouter(tags=["admin"])


@router.post("/admin/kb/reload")
def kb_reload(admin: User = Depends(require_admin),
              db: Session = Depends(get_db)):
    """Reload the knowledge base from data/knowledge/*.json (used after
    adding or editing KB files on disk, without a restart)."""
    from ..rag import get_kb

    kb = get_kb()
    before = len(kb.chunks)
    kb.reload()
    audit(db, admin.id, "kb_reload", "knowledge", "kb",
          before={"chunks": before}, after={"chunks": len(kb.chunks)})
    return {"ok": True, "chunks_before": before,
            "chunks_after": len(kb.chunks)}


@router.get("/admin/stats")
def stats(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    total_users = db.query(func.count(User.id)).scalar()
    total_chats = db.query(func.count(Chat.id)).scalar()
    total_docs = db.query(func.count(Document.id)).scalar()
    total_messages = db.query(func.count(Message.id)).scalar()
    revenue = db.query(func.coalesce(func.sum(Payment.amount), 0)).filter(
        Payment.status == "paid").scalar()
    rated = db.query(Message).filter(Message.rating.isnot(None)).all()
    down = sum(1 for m in rated if m.rating == -1)
    with_sources = db.query(func.count(Message.id)).filter(
        Message.sources_json != "[]").scalar()
    return {
        "users": total_users, "chats": total_chats, "documents": total_docs,
        "messages": total_messages, "revenue_rub": revenue,
        "messages_with_sources": with_sources,
        "rated_messages": len(rated), "downvotes": down,
        "downvote_share": round(down / len(rated), 3) if rated else 0,
    }


@router.get("/admin/users")
def users(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(User).order_by(User.created_at.desc()).all()
    return [{"id": u.id, "email": u.email, "name": u.name, "role": u.role,
             "tariff": u.tariff, "is_active": u.is_active,
             "created_at": u.created_at.isoformat() if u.created_at else None}
            for u in rows]


@router.get("/admin/quality")
def quality(admin: User = Depends(require_support), db: Session = Depends(get_db)):
    """Downvoted answers queue for quality review (plan 12/16).

    Support sees metadata only — never Message.content (H-08).
    """
    rows = db.query(Message).filter(Message.rating == -1).order_by(
        Message.created_at.desc()).limit(100).all()
    out = []
    for m in rows:
        item = {"id": m.id, "chat_id": m.chat_id,
                "reason": m.rating_reason, "model": m.model,
                "created_at": m.created_at.isoformat() if m.created_at else None}
        if admin.role == "admin":
            item["content"] = (m.content or "")[:500]
        out.append(item)
    return out


@router.get("/admin/audit")
def audit_log(admin: User = Depends(require_admin), db: Session = Depends(get_db),
              limit: int = 100):
    # M-T4: clamp the limit — limit=-1 means "no limit" in
    # SQLAlchemy/SQLite and would dump the whole audit table in one
    # call; the cap is 500 rows.
    limit = max(1, min(limit, 500))
    rows = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit).all()
    return [{"id": a.id, "actor_id": a.actor_id, "action": a.action,
             "entity": a.entity, "entity_id": a.entity_id,
             "created_at": a.created_at.isoformat() if a.created_at else None}
            for a in rows]
