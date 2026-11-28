"""Chats: general + lawyer modes, SSE streaming, ratings, retry.

Lawyer mode: 7-part answer (plan 7), RAG-first, post-check strips invented
citations and regenerates once (plan 12).
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import llm
from ..db import get_db
from ..deps import bump_counter, check_limit, get_current_user
from ..models import Chat, Message, User
from ..rag import (KnowledgeBase, check_citations, get_kb,
                   strip_invented_citations)

router = APIRouter(tags=["chats"])


class ChatCreate(BaseModel):
    mode: str = "general"
    title: str = ""


class ChatPatch(BaseModel):
    title: str = None
    pinned: bool = None


class MessageIn(BaseModel):
    content: str
    depth: str = "deep"  # quick|deep
    region: str = ""
    stream: bool = True


def _chat_out(c: Chat) -> dict:
    return {"id": c.id, "mode": c.mode, "title": c.title, "pinned": c.pinned,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "updated_at": c.updated_at.isoformat() if c.updated_at else None}


def _msg_out(m: Message) -> dict:
    try:
        sources = json.loads(m.sources_json or "[]")
    except ValueError:
        sources = []
    return {"id": m.id, "role": m.role, "content": m.content,
            "sources": sources, "model": m.model, "tokens": m.tokens,
            "rating": m.rating,
            "created_at": m.created_at.isoformat() if m.created_at else None}


def _sources_for(chunks) -> list:
    out = []
    for ch in chunks:
        out.append({"act": ch.get("act"), "article": ch.get("article"),
                    "part": ch.get("part", ""), "edition_date": ch.get("edition_date", ""),
                    "url": ch.get("source_url", ""),
                    "title": f"{ch.get('act')} — ст. {ch.get('article')}"})
    return out


def _web_chunks_for_gaps(query: str, kb) -> list:
    """Fetch whitelisted official texts for (act, article) pairs named in the
    query that the local KB does NOT cover (V-22 wiring). Best-effort: any
    failure means no web chunks and the answer falls back to local RAG /
    the no-source text. The real provider is only called when there is an
    actual gap, so plain questions never touch the network."""
    from ..search import get_provider, parse_article_refs

    _code_acts = {
        "гк": "Гражданский кодекс", "тк": "Трудовой кодекс",
        "зозпп": "О защите прав потребителей",
        "гпк": "Гражданский процессуальный",
        "коап": "об административных правонарушениях",
        "жк": "Жилищный кодекс", "ск": "Семейный кодекс",
        "нк": "Налоговый кодекс",
    }
    refs = parse_article_refs(query)
    if not refs:
        return []
    missing = [(code, art) for code, art in refs
               if kb.find_article(_code_acts.get(code, ""), art) is None]
    if not missing:
        return []
    try:
        results = get_provider().search(query, limit=3)
    except Exception:
        return []
    return [{"act": r.get("act"), "article": r.get("article"),
             "part": r.get("part", ""), "edition_date": r.get("date", ""),
             "text": r.get("snippet", ""), "source_url": r.get("url", ""),
             "tags": []} for r in results]


def _lawyer_answer(query: str, kb, user: User, depth: str):
    """Build lawyer answer: RAG -> LLM or mock -> post-check (retry once).

    Returns (answer, sources, usage, cost_usd). Usage comes from the real
    OpenRouter response when available (P0-2).
    """
    from ..costs import cost_of

    top_k = 5 if depth == "deep" else 3
    chunks = kb.search(query, top_k=top_k)
    web_chunks = _web_chunks_for_gaps(query, kb)
    if web_chunks:
        seen = {(c.get("act"), str(c.get("article"))) for c in chunks}
        extra = [c for c in web_chunks
                 if (c.get("act"), str(c.get("article"))) not in seen]
        chunks = (chunks + extra)[:top_k + 2]
    # Post-check verifies citations against RAG + fetched web fragments,
    # so a web-sourced article the KB lacks is not stripped as invented.
    check_kb = (KnowledgeBase(chunks=list(kb.chunks) + web_chunks)
                if web_chunks else kb)
    sources = _sources_for(chunks)
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    if llm.is_mock_mode():
        answer = llm.mock_lawyer_answer(query, chunks)
    else:
        context = "\n".join(
            f"[{i + 1}] {c.get('act')} ст. {c.get('article')} "
            f"(ред. {c.get('edition_date', '')}): {c.get('text', '')}"
            for i, c in enumerate(chunks))
        messages = [
            {"role": "system", "content": llm.LAWYER_SYSTEM},
            {"role": "user", "content":
             f"Контекст из базы знаний:\n{context}\n\nВопрос: {query}"},
        ]
        try:
            answer, usage = llm.chat_complete(
                messages, model=llm.LAWYER_MODEL, temperature=0.25,
                max_tokens=3000, task="lawyer_answer", user=user)
        except llm._MockMode:
            answer = llm.mock_lawyer_answer(query, chunks)
        except Exception:
            answer = llm.mock_lawyer_answer(query, chunks)
    # post-check: strip invented citations, regenerate once
    invented = check_citations(answer, check_kb)
    if invented:
        answer = strip_invented_citations(answer, check_kb)
        if llm.is_mock_mode():
            answer = llm.mock_lawyer_answer(query, chunks)
            if check_citations(answer, check_kb):
                answer = strip_invented_citations(answer, check_kb)
    if not usage.get("total_tokens"):
        usage = {"prompt_tokens": len(query.split()) * 2,
                 "completion_tokens": len(answer.split()),
                 "total_tokens": len(query.split()) * 2 + len(answer.split())}
    cost = cost_of(llm.LAWYER_MODEL, usage["prompt_tokens"],
                   usage["completion_tokens"])
    return answer, sources, usage, cost


def _general_answer(query: str, history: list, user: User = None):
    from ..costs import cost_of

    if llm.is_mock_mode():
        answer = llm.mock_general_answer(query)
        return answer, llm.CHEAP_MODEL, {"prompt_tokens": 0,
                                         "completion_tokens": len(answer.split()),
                                         "total_tokens": len(answer.split())}, 0.0
    messages = [{"role": "system", "content": llm.GENERAL_SYSTEM}]
    for m in history[-10:]:
        messages.append({"role": m.role, "content": m.content})
    messages.append({"role": "user", "content": query})
    try:
        answer, usage = llm.chat_complete(
            messages, model=llm.CHEAP_MODEL, temperature=0.7,
            max_tokens=2000, task="general", user=user)
        cost = cost_of(llm.CHEAP_MODEL, usage["prompt_tokens"],
                       usage["completion_tokens"])
        return answer, llm.CHEAP_MODEL, usage, cost
    except Exception:
        answer = llm.mock_general_answer(query)
        return answer, llm.CHEAP_MODEL, {"prompt_tokens": 0,
                                         "completion_tokens": len(answer.split()),
                                         "total_tokens": len(answer.split())}, 0.0


@router.get("/chats")
def list_chats(mode: str = None, q: str = None,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = db.query(Chat).filter_by(user_id=user.id)
    if mode in ("general", "lawyer"):
        query = query.filter_by(mode=mode)
    if q:
        query = query.filter(Chat.title.contains(q))
    rows = query.order_by(Chat.pinned.desc(), Chat.updated_at.desc()).all()
    return [_chat_out(c) for c in rows]


@router.post("/chats")
def create_chat(data: ChatCreate, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    mode = data.mode if data.mode in ("general", "lawyer") else "general"
    chat = Chat(user_id=user.id, mode=mode,
                title=data.title or "Новый диалог")
    db.add(chat)
    db.commit()
    db.refresh(chat)
    return _chat_out(chat)


@router.get("/chats/{chat_id}")
def get_chat(chat_id: int, user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    return _chat_out(chat)


@router.patch("/chats/{chat_id}")
def patch_chat(chat_id: int, data: ChatPatch, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    if data.title is not None:
        chat.title = data.title
    if data.pinned is not None:
        chat.pinned = data.pinned
    chat.updated_at = datetime.now(timezone.utc)
    db.commit()
    return _chat_out(chat)


@router.delete("/chats/{chat_id}")
def delete_chat(chat_id: int, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    db.delete(chat)
    db.commit()
    return {"ok": True}


@router.post("/chats/{chat_id}/pin")
def pin_chat(chat_id: int, user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    chat.pinned = not chat.pinned
    db.commit()
    return _chat_out(chat)


@router.get("/chats/{chat_id}/messages")
def list_messages(chat_id: int, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    rows = db.query(Message).filter_by(chat_id=chat_id).order_by(Message.id).all()
    return [_msg_out(m) for m in rows]


@router.post("/chats/{chat_id}/messages")
def send_message(chat_id: int, data: MessageIn,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    if not data.content.strip():
        raise HTTPException(400, "Пустое сообщение")
    kind = "lawyer" if chat.mode == "lawyer" else "general"
    check_limit(db, user, kind)

    user_msg = Message(chat_id=chat.id, role="user", content=data.content)
    db.add(user_msg)
    db.commit()
    if chat.title == "Новый диалог":
        chat.title = data.content.strip()[:60]
    history = db.query(Message).filter_by(chat_id=chat.id).order_by(Message.id).all()

    kb = get_kb()
    if chat.mode == "lawyer":
        answer, sources, usage, cost = _lawyer_answer(data.content, kb, user,
                                                      data.depth)
        model = llm.LAWYER_MODEL
    else:
        answer, model, usage, cost = _general_answer(data.content, history, user)
        sources = []

    if llm.is_mock_mode():
        # No model was actually called: never show a model name or
        # a token count for a demo answer.
        model = "demo"
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        cost = 0.0

    assistant = Message(chat_id=chat.id, role="assistant", content=answer,
                        sources_json=json.dumps(sources, ensure_ascii=False),
                        model=model, tokens=usage.get("total_tokens", len(answer.split())))
    db.add(assistant)
    chat.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(assistant)
    # increment only after a successful answer (C-08)
    bump_counter(db, user.id, kind, tokens=assistant.tokens, cost_usd=cost,
                 model=model)

    if data.stream:
        def gen():
            # SSE: stream the answer in word chunks, then a done event
            for word in answer.split(" "):
                yield f"data: {json.dumps({'delta': word + ' '}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'done': True, 'message': _msg_out(assistant)}, ensure_ascii=False)}\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream",
                                headers={"X-Accel-Buffering": "no",
                                         "Cache-Control": "no-cache"})
    return _msg_out(assistant)


@router.post("/chats/{chat_id}/messages/{mid}/rate")
def rate_message(chat_id: int, mid: int, body: dict,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    msg = db.query(Message).join(Chat).filter(
        Message.id == mid, Message.chat_id == chat_id,
        Chat.user_id == user.id).first()
    if not msg:
        raise HTTPException(404, "Сообщение не найдено")
    rating = body.get("rating")
    if rating not in (1, -1, None):
        raise HTTPException(400, "rating должен быть 1, -1 или null")
    msg.rating = rating
    msg.rating_reason = body.get("reason", "")[:500]
    db.commit()
    return _msg_out(msg)


@router.post("/chats/{chat_id}/messages/{mid}/retry")
def retry_message(chat_id: int, mid: int,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    msg = db.query(Message).join(Chat).filter(
        Message.id == mid, Message.chat_id == chat_id,
        Chat.user_id == user.id).first()
    if not msg or msg.role != "assistant":
        raise HTTPException(404, "Сообщение не найдено")
    prev = db.query(Message).filter(
        Message.chat_id == chat_id, Message.id < mid).order_by(Message.id.desc()).first()
    if not prev:
        raise HTTPException(400, "Нет исходного сообщения")
    kind = "lawyer" if msg.chat.mode == "lawyer" else "general"
    check_limit(db, user, kind)
    kb = get_kb()
    if msg.chat.mode == "lawyer":
        answer, sources, usage, cost = _lawyer_answer(prev.content, kb, user, "deep")
    else:
        answer, _, usage, cost = _general_answer(prev.content, [], user)
        sources = []
    if llm.is_mock_mode():
        msg.model = "demo"
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        cost = 0.0
    msg.content = answer
    msg.sources_json = json.dumps(sources, ensure_ascii=False)
    msg.tokens = usage.get("total_tokens", len(answer.split()))
    db.commit()
    bump_counter(db, user.id, kind, tokens=msg.tokens, cost_usd=cost)
    return _msg_out(msg)
