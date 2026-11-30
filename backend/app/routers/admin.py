"""Admin: stats, users, quality queue, audit log (plan 16)."""
from datetime import date, datetime, time, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import audit, require_admin, require_support
from ..models import AuditLog, Chat, Document, Message, Payment, Review, User
from ..source_health import get_cached_health, refresh_health

router = APIRouter(tags=["admin"])


@router.get("/admin/source-health")
def source_health(admin: User = Depends(require_admin)):
    """Health of the whitelisted legal sources (idea #25).

    Served from the in-memory cache (TTL ~15 min); the first call after
    a cold cache runs a live check. Admin only.
    """
    return get_cached_health()


@router.post("/admin/source-health/refresh")
def source_health_refresh(admin: User = Depends(require_admin),
                          db: Session = Depends(get_db)):
    """Force a fresh probe of every whitelisted source. Admin only."""
    result = refresh_health()
    audit(db, admin.id, "source_health_refresh", "source_health", "",
          after={"failed": result["failed"],
                 "p0_failed": result["summary"]["p0_failed"]})
    return result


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
    # The two fields the admin UI cards read: chats created since local
    # midnight (same server-local day boundary as the daily usage
    # counters in deps.py) and the contract-review count.
    today_start = datetime.combine(date.today(), time.min)
    chats_today = db.query(func.count(Chat.id)).filter(
        Chat.created_at >= today_start).scalar()
    total_reviews = db.query(func.count(Review.id)).scalar()
    return {
        "users": total_users, "chats": total_chats, "documents": total_docs,
        "messages": total_messages, "revenue_rub": revenue,
        "messages_with_sources": with_sources,
        "rated_messages": len(rated), "downvotes": down,
        "downvote_share": round(down / len(rated), 3) if rated else 0,
        "chats_today": chats_today, "reviews": total_reviews,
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
    The queue IS downvotes by definition, so rating is always -1.
    Admins also get the answer text (content) and the user question
    it answers (latest user message before it in the same chat).
    Items already acted on (reviewed/dismissed) leave the queue.
    """
    rows = db.query(Message).filter(
        Message.rating == -1,
        (Message.quality_status == "") | (Message.quality_status.is_(None))
    ).order_by(Message.created_at.desc()).limit(100).all()
    out = []
    for m in rows:
        item = {"id": m.id, "chat_id": m.chat_id, "rating": -1,
                "reason": m.rating_reason, "model": m.model,
                "quality_status": m.quality_status or "",
                "created_at": m.created_at.isoformat() if m.created_at else None}
        if admin.role == "admin":
            item["content"] = (m.content or "")[:500]
            q = db.query(Message).filter(
                Message.chat_id == m.chat_id, Message.role == "user",
                Message.id < m.id).order_by(Message.id.desc()).first()
            item["question"] = (q.content or "")[:500] if q else None
        out.append(item)
    return out


class QualityActionIn(BaseModel):
    action: str  # reviewed|dismissed
    note: str = ""


@router.post("/admin/quality/{message_id}/action")
def quality_action(message_id: int, data: QualityActionIn,
                   admin: User = Depends(require_support),
                   db: Session = Depends(get_db)):
    """Moderation action on a queued answer (stub-sweep): mark it as
    reviewed or dismissed with an optional note. The item leaves the
    queue; the action is audit-logged. Support and admins both act —
    the queue is theirs to work."""
    if data.action not in ("reviewed", "dismissed"):
        raise HTTPException(400, "action должен быть reviewed или dismissed")
    msg = db.query(Message).filter_by(id=message_id).first()
    if not msg or msg.rating != -1:
        raise HTTPException(404, "Ответ не найден в очереди качества")
    msg.quality_status = data.action
    msg.quality_note = (data.note or "")[:500]
    msg.quality_reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    audit(db, admin.id, "quality_action", "message", message_id,
          after={"action": data.action, "note": msg.quality_note})
    return {"ok": True, "id": msg.id,
            "quality_status": msg.quality_status}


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
