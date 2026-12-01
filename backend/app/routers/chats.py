"""Chats: general + lawyer modes, SSE streaming, ratings, retry.

Lawyer mode: 7-part answer (plan 7), RAG-first, post-check strips invented
citations and regenerates once (plan 12).
"""
import json
import logging
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import llm
from ..chat_export import build_chat_pdf
from ..chat_fts import (SEARCH_SNIPPETS_PER_CHAT, search_chats_fts,
                        search_chats_scan)
from ..contracts import GENERATED_DIR
from ..db import get_db
from ..deps import bump_counter, check_limit, get_current_user
from ..models import Chat, ChatAttachment, Message, User
from ..prompt_guard import check_prompt_injection
from ..rag import (KnowledgeBase, check_answer_structure,
                   check_citations, get_kb, strip_invented_citations)
from ..suggestions import follow_up_suggestions
from .attachments import build_attachment_context

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chats"])


class ChatCreate(BaseModel):
    mode: str = "general"
    title: str = ""
    # IDEAS.md #30: create the chat already inside a case (own case
    # only — a foreign case_id is 404, same as the bind endpoint).
    case_id: int | None = None


class ChatPatch(BaseModel):
    title: str = None
    pinned: bool = None


class MessageIn(BaseModel):
    # M-S1: no input-size cap meant one message could be megabytes and
    # stall a worker (RAG tokenize + HyDE + full LLM call) while the
    # daily request-count limit never bounded token cost.
    content: str = Field(..., max_length=20000)
    depth: str = None  # deep|quick; None = user's search_depth setting
    region: str = ""
    stream: bool = True
    # M-A6: idempotency key, scoped per chat. A retry with the same key
    # replays the saved assistant reply instead of posting a second
    # copy of the user message (e.g. after a lost response).
    client_msg_id: str | None = Field(default=None, max_length=64)
    # Chat attachments: ids uploaded to this chat and still pending.
    # Validated in send_message (this chat, not yet sent); at most 5.
    attachment_ids: list[int] = Field(default_factory=list, max_length=5)


class RateIn(BaseModel):
    # H10: a raw dict let reason: null / 123 / {} reach
    # body["reason"][:500] and 500 with TypeError. Pydantic coerces
    # null to None (cleared reason) and non-string scalars to str;
    # objects/arrays are 422, never 500.
    rating: int | None = None
    reason: str | None = None


def _chat_out(c: Chat) -> dict:
    return {"id": c.id, "mode": c.mode, "title": c.title, "pinned": c.pinned,
            "case_id": c.case_id,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "updated_at": c.updated_at.isoformat() if c.updated_at else None}


def _msg_out(m: Message, attachments: list | None = None) -> dict:
    try:
        sources = json.loads(m.sources_json or "[]")
    except ValueError:
        sources = []
    try:
        suggestions = json.loads(m.suggestions_json or "[]")
    except ValueError:
        suggestions = []
    if not isinstance(suggestions, list):
        suggestions = []
    return {"id": m.id, "role": m.role, "content": m.content,
            "sources": sources, "model": m.model, "tokens": m.tokens,
            "rating": m.rating, "suggestions": suggestions,
            "attachments": attachments or [],
            "created_at": m.created_at.isoformat() if m.created_at else None}


def _sources_for(chunks) -> list:
    out = []
    for ch in chunks:
        out.append({"act": ch.get("act"), "article": ch.get("article"),
                    "part": ch.get("part", ""), "edition_date": ch.get("edition_date", ""),
                    "url": ch.get("source_url", ""),
                    "title": f"{ch.get('act')} — ст. {ch.get('article')}"})
    return out


def _web_search(query: str, kb, db, depth: str, allow_web: bool = True,
                blocked_reason: str = ""):
    """Real parallel web search for the lawyer chat.

    RAG and web search are NOT run here — the caller runs RAG in parallel
    with this function. Returns (web_chunks, web_link_sources, meta):
    - web_chunks: full article texts (act/article) for the LLM context;
    - web_link_sources: DuckDuckGo link results (real URLs) for the
      sources panel;
    - meta: {enabled, used, provider, results_count, reason, engines}.
    When web search is disabled in settings or every leg fails, the meta
    says so honestly and the caller answers from RAG only — mock web
    sources are NEVER invented. allow_web=False is the tariff gate:
    free tariffs have no deep search, so the web leg is skipped.
    blocked_reason explains the skip to the user (tariff text); empty
    means web simply wasn't requested (quick mode) — no note is added.
    """
    from ..search import (WebSearchProvider, get_search_settings)

    # Settings are read on a FRESH session: the request's db session must
    # never be used from the worker thread (SQLAlchemy sessions are not
    # thread-safe).
    from ..db import SessionLocal
    _settings_db = SessionLocal()
    try:
        settings = get_search_settings(_settings_db)
    finally:
        _settings_db.close()
    provider_name = settings.get("provider", "duckduckgo")
    meta = {"enabled": bool(settings.get("web_search_enabled", True)),
            "used": False, "provider": provider_name,
            "results_count": 0, "reason": "", "engines": {}}
    if not allow_web:
        meta["enabled"] = False
        meta["reason"] = blocked_reason
        return [], [], meta
    if not meta["enabled"]:
        meta["reason"] = "disabled"
        return [], [], meta
    try:
        provider = WebSearchProvider(
            settings=settings,
            ddg=None, articles=None)
        results, meta = provider.search_with_meta(
            query, limit=int(settings.get("max_sources", 5) or 5))
    except Exception as exc:  # noqa: BLE001 — web search must never break chat
        meta["reason"] = f"error: {exc}"
        return [], [], meta
    meta["enabled"] = True
    if not results:
        engines = meta.get("engines", {})
        problems = [f"{name}: {info.get('status')}"
                    for name, info in engines.items()
                    if info.get("status") not in ("ok", "empty", "not_run")]
        meta["reason"] = ("недоступен (" + ", ".join(problems) + ")"
                          if problems else "не дал результатов")
        return [], [], meta
    meta["used"] = True
    meta["results_count"] = len(results)
    web_chunks, web_links = [], []
    for r in results:
        if r.get("act") and r.get("snippet"):
            web_chunks.append({
                "act": r.get("act"), "article": r.get("article"),
                "part": r.get("part", ""), "edition_date": r.get("date", ""),
                "text": r.get("snippet", ""), "source_url": r.get("url", ""),
                "tags": []})
        else:
            web_links.append({
                "act": "", "article": "", "part": "",
                "edition_date": r.get("date", ""),
                "url": r.get("url", ""),
                "title": r.get("title", "") or r.get("url", ""),
                "snippet": r.get("snippet", ""),
                "source": r.get("source", ""),
                "priority": r.get("priority", 9),
                "aggregator": bool(r.get("aggregator")),
                "needs_primary_verification": bool(
                    r.get("needs_primary_verification")),
            })
    return web_chunks, web_links, meta


def _web_unavailable_note(meta: dict) -> str:
    """Honest one-liner appended to the answer when web search was wanted
    but produced nothing. Never invents sources; says RAG-only instead."""
    if meta.get("used"):
        return ""
    if not meta.get("reason"):
        # Web search wasn't requested (quick mode) — nothing to explain.
        return ""
    if meta.get("reason") == "disabled":
        return ("\n\nПримечание: веб-поиск выключен в настройках, ответ "
                "построен только по локальной базе знаний.")
    reason = meta.get("reason") or "недоступен"
    return (f"\n\nПримечание: веб-поиск {reason}, ответ построен только "
            "по локальной базе знаний.")


def _auto_title(db, user: User, first_message: str, user_settings: dict,
                fallback: str) -> tuple:
    """Chat title for a new dialog.

    When the user's auto_title setting is on AND a real model is
    available, the cheap model writes a short title; any failure (or
    mock mode) falls back to truncating the first message. The title
    call never fails the whole request.

    Returns (title, usage, cost_usd): the title call is a real
    cheap-model call, so its tokens/cost are counted in the request's
    totals (M-S9) — it is not a separate request against the daily
    limit, but it is real spend.
    """
    truncated = first_message.strip()[:60] or fallback
    if not user_settings.get("chats", {}).get("auto_title", True):
        return truncated, {}, 0.0
    if llm.is_mock_mode():
        return truncated, {}, 0.0
    try:
        from ..costs import cost_of

        _lawyer, cheap_model, _lt, _gt = llm.resolve_models(db)
        text, usage = llm.chat_complete(
            [{"role": "system",
              "content": "Придумай короткий заголовок диалога (до 6 слов) "
                         "по первому сообщению пользователя. Только заголовок, "
                         "без кавычек и точки."},
             {"role": "user", "content": first_message[:500]}],
            model=cheap_model, temperature=0.3, max_tokens=40,
            task="title", user=user)
        title = " ".join(text.strip().split())[:60]
        cost = cost_of(cheap_model, usage.get("prompt_tokens", 0),
                       usage.get("completion_tokens", 0))
        return title or truncated, usage, cost
    except Exception:
        return truncated, {}, 0.0


def _append_attachment_block(answer: str, attachment_context: str) -> str:
    """Mock-mode only: append the files' own text under a labelled
    heading, capped — the user sees the file was actually read. The
    real mode already had the files in the LLM context, so it must
    NOT get this block (it would duplicate the file text)."""
    shown = attachment_context[:3000]
    out = answer.rstrip() + "\n\nПрикреплённые файлы:\n" + shown
    if len(attachment_context) > 3000:
        out += "…"
    return out


def _lawyer_answer(query: str, kb, user: User, depth: str, db=None,
                   attachment_context: str = ""):
    """Build lawyer answer: RAG + web search in parallel -> LLM or mock
    -> post-check (retry once).

    ``attachment_context`` is the extracted text of the files sent with
    this message (see routers/attachments.py): in real mode it goes
    into the LLM context as its own labelled block; in mock mode it is
    appended verbatim under «Прикреплённые файлы» — the file's own
    text, never presented as law.

    Returns (answer, sources, usage, cost_usd, web_search_meta,
    retrieval). Usage comes from the real OpenRouter response when
    available (P0-2) and INCLUDES the HyDE draft call (M-S9); cost is
    the answer call at the lawyer-model price plus the HyDE call at
    the cheap-model price. ``retrieval`` is kb.last_retrieval:
    {"mode", "degraded", "embeddings", "reranker", "hyde"} (M-C4).
    RAG and web search run concurrently with a shared ~20 s deadline;
    a slow or dead web leg never blocks the answer.

    Settings that actually apply here (no more showcase settings):
    - user lawyer_style ("simple"/"detailed") — quote length in mock
      answers, verbosity hint for the real model;
    - tariff deep_search — "deep" (top_k 5 + web search) only on tariffs
      that include it; otherwise the request is downgraded to "quick"
      (top_k 3, no web);
    - admin prompts/models — the active PromptVersion and admin model
      settings override the built-in prompt and config models.

    When an OpenRouter key IS configured, an LLM failure raises 503 —
    it must never silently become a mock answer labelled with a real
    model name. Mock answers happen only with no key at all.
    """
    import logging

    from ..costs import cost_of
    from ..tariffs import get_tariff

    logger = logging.getLogger("lawyerai.chats")
    user_settings = {}
    if db is not None:
        try:
            from .settings import get_user_settings_dict
            user_settings = get_user_settings_dict(db, user.id)
        except Exception:
            logger.warning("lawyer_answer: failed to read user settings",
                           exc_info=True)
    style = user_settings.get("chats", {}).get("lawyer_style") or "simple"
    if style not in ("simple", "detailed"):
        style = "simple"
    # Tariff gate for deep search (P1-6): deep = top_k 5 + web search,
    # otherwise top_k 3 without web. A "deep" request on a tariff without
    # deep_search is downgraded to "quick".
    deep_allowed = bool(get_tariff(getattr(user, "tariff", "free"), db)
                        .get("deep_search"))
    web_blocked_reason = ""
    if depth == "deep" and not deep_allowed:
        depth = "quick"
        web_blocked_reason = ("недоступен на вашем тарифе — глубокий "
                              "поиск включён на тарифе «Стандарт» и выше")
    allow_web = depth == "deep"
    top_k = 5 if depth == "deep" else 3
    # RAG and web search in parallel (ThreadPoolExecutor, shared deadline).
    # M-C6: the pool is NOT used as a context manager and a timed-out
    # RAG leg is NEVER re-run synchronously: the old code fell back to
    # a bare kb.search() in the request thread, so a first-encode that
    # already took 20 s ran a second unbounded ~2-minute pass. Now a
    # timeout fails fast — the answer is built without local sources,
    # flagged degraded (M-C4), and the background encode keeps warming
    # the cache for the next request instead of blocking this one.
    from concurrent.futures import ThreadPoolExecutor
    web_meta = {"enabled": False, "used": False,
                "provider": "duckduckgo", "results_count": 0,
                "reason": "disabled", "engines": {}}
    web_chunks, web_links = [], []
    retrieval = {"mode": "unknown", "degraded": True,
                 "embeddings": False, "reranker": False, "hyde": False}
    rag_failed = False
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        # Chat retrieval is RAG-only by design: Meilisearch serves
        # template/document search, the lawyer chat uses the local
        # hybrid KnowledgeBase (TF-IDF + embeddings + reranker), which
        # scores higher on the legal benchmark (recall@5 0.969 vs
        # plain ES BM25 0.612).
        rag_future = pool.submit(kb.search, query, top_k=top_k)
        web_future = pool.submit(_web_search, query, kb, db, depth,
                                 allow_web=allow_web,
                                 blocked_reason=web_blocked_reason)
        try:
            chunks = rag_future.result(timeout=20)
            retrieval = dict(getattr(kb, "last_retrieval", retrieval))
        except Exception as exc:
            logger.warning("lawyer_answer: RAG search failed/timed out "
                           "after 20 s, answering without local sources: "
                           "%s", exc)
            chunks = []
            rag_failed = True
            retrieval = {"mode": "unavailable", "degraded": True,
                         "embeddings": False, "reranker": False,
                         "hyde": False}
        try:
            web_chunks, web_links, web_meta = web_future.result(timeout=20)
        except Exception as exc:  # noqa: BLE001 — web leg died: RAG-only
            web_meta = {"enabled": True, "used": False,
                        "provider": "duckduckgo", "results_count": 0,
                        "reason": f"unavailable (timeout: {exc})",
                        "engines": {}}
    finally:
        # Do not wait for a still-running first encode: it finishes in
        # the background and warms the cache; the request is done.
        pool.shutdown(wait=False, cancel_futures=True)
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
    seen_urls = {s.get("url") for s in sources}
    for link in web_links:
        if link.get("url") and link["url"] not in seen_urls:
            sources.append(link)
            seen_urls.add(link["url"])
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    lawyer_model, _cheap, lawyer_temp, _gtemp = llm.resolve_models(db)
    system_prompt = llm.get_system_prompt("lawyer", db)
    if style == "simple":
        system_prompt += "\nОтвечай кратко и простым языком."
    elif style == "detailed":
        system_prompt += ("\nОтвечай максимально подробно, с разбором "
                          "всех нюансов.")
    if llm.is_mock_mode():
        answer = llm.mock_lawyer_answer(query, chunks, style=style)
    else:
        context = "\n".join(
            f"[{i + 1}] {c.get('act')} ст. {c.get('article')} "
            f"(ред. {c.get('edition_date', '')}): {c.get('text', '')}"
            for i, c in enumerate(chunks))
        user_content = f"Контекст из базы знаний:\n{context}\n\nВопрос: {query}"
        if attachment_context:
            user_content = (
                f"Контекст из базы знаний:\n{context}\n\n"
                f"Прикреплённые файлы:\n{attachment_context}\n\n"
                f"Вопрос: {query}")
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]
        try:
            answer, usage = llm.chat_complete(
                messages, model=lawyer_model, temperature=lawyer_temp,
                max_tokens=3000, task="lawyer_answer", user=user)
        except llm._MockMode:
            # Unreachable with a key configured, but keep the guard:
            # a missing key mid-request must not crash the endpoint.
            answer = llm.mock_lawyer_answer(query, chunks, style=style)
        except Exception as exc:
            # P0-1: with a key configured, an LLM outage is a 503 —
            # never a silent mock answer wearing a real model name.
            logger.warning("lawyer_answer: OpenRouter call failed: %s",
                           exc, exc_info=True)
            raise HTTPException(
                503, "Сервис ИИ временно недоступен, попробуйте позже")
    # post-check: strip invented citations, regenerate once
    invented = check_citations(answer, check_kb)
    if invented:
        answer = strip_invented_citations(answer, check_kb)
        if llm.is_mock_mode():
            answer = llm.mock_lawyer_answer(query, chunks, style=style)
            if check_citations(answer, check_kb):
                answer = strip_invented_citations(answer, check_kb)
    # structure post-check (idea #26): the answer must keep all 7 sections
    # as headers; in real mode retry once with a repair instruction.
    missing = check_answer_structure(answer)
    if missing and not llm.is_mock_mode():
        repair = (
            "Перепиши тот же ответ, сохранив смысл и все нормы, но строго "
            "в 7 разделах, каждый — с номера и названия: 1. Короткий вывод, "
            "2. Что говорит закон, 3. Что говорят суды, 4. Что делать, "
            "5. Риски и нюансы, 6. Источники, 7. Следующий шаг. "
            f"Недостающие разделы: {', '.join(missing)}."
        )
        try:
            repaired, usage2 = llm.chat_complete(
                messages + [{"role": "user", "content": repair}],
                model=lawyer_model, temperature=lawyer_temp,
                max_tokens=3000, task="lawyer_answer", user=user)
            if check_citations(repaired, check_kb):
                repaired = strip_invented_citations(repaired, check_kb)
            answer = repaired
            usage = {"prompt_tokens": usage["prompt_tokens"] + usage2["prompt_tokens"],
                     "completion_tokens": usage["completion_tokens"] + usage2["completion_tokens"],
                     "total_tokens": usage["total_tokens"] + usage2["total_tokens"]}
        except Exception:
            pass  # keep the first answer
    if attachment_context and llm.is_mock_mode():
        answer = _append_attachment_block(answer, attachment_context)
    note = _web_unavailable_note(web_meta)
    if note:
        answer = answer.rstrip() + note
    if rag_failed:
        # M-C4/M-C6: say so in the answer itself — a degraded answer
        # must not look like a complete one.
        answer = answer.rstrip() + (
            "\n\nПримечание: поиск по базе знаний временно недоступен, "
            "ответ построен без локальных источников.")
    if not usage.get("total_tokens"):
        usage = {"prompt_tokens": len(query.split()) * 2,
                 "completion_tokens": len(answer.split()),
                 "total_tokens": len(query.split()) * 2 + len(answer.split())}
    cost = cost_of(lawyer_model, usage["prompt_tokens"],
                   usage["completion_tokens"])
    # M-S9: the HyDE draft is a real cheap-model call (when it ran) —
    # add its tokens and its own cost instead of hiding it behind the
    # single answer bump.
    hyde = getattr(kb, "last_hyde_usage", None) or {}
    if hyde:
        usage = {k: usage.get(k, 0) + hyde.get(k, 0)
                 for k in ("prompt_tokens", "completion_tokens",
                           "total_tokens")}
        cost = round(cost + hyde.get("cost_usd", 0.0), 6)
    return answer, sources, usage, cost, web_meta, retrieval


def _general_answer(query: str, history: list, user: User = None, db=None,
                    attachment_context: str = ""):
    import logging

    from ..costs import cost_of

    logger = logging.getLogger("lawyerai.chats")
    _lawyer_model, cheap_model, _ltemp, general_temp = llm.resolve_models(db)
    system_prompt = llm.get_system_prompt("general", db)
    if llm.is_mock_mode():
        answer = llm.mock_general_answer(query)
        if attachment_context:
            answer = _append_attachment_block(answer, attachment_context)
        return answer, "demo", {"prompt_tokens": 0,
                                "completion_tokens": len(answer.split()),
                                "total_tokens": len(answer.split())}, 0.0
    messages = [{"role": "system", "content": system_prompt}]
    for m in history[-10:]:
        messages.append({"role": m.role, "content": m.content})
    user_content = query
    if attachment_context:
        user_content = query + "\n\nПрикреплённые файлы:\n" + attachment_context
    messages.append({"role": "user", "content": user_content})
    try:
        answer, usage = llm.chat_complete(
            messages, model=cheap_model, temperature=general_temp,
            max_tokens=2000, task="general", user=user)
        cost = cost_of(cheap_model, usage["prompt_tokens"],
                       usage["completion_tokens"])
        return answer, cheap_model, usage, cost
    except llm._MockMode:
        answer = llm.mock_general_answer(query)
        if attachment_context:
            answer = _append_attachment_block(answer, attachment_context)
        return answer, "demo", {"prompt_tokens": 0,
                                "completion_tokens": len(answer.split()),
                                "total_tokens": len(answer.split())}, 0.0
    except Exception as exc:
        # P0-1: with a key configured, an LLM outage is a 503 — never a
        # silent mock answer wearing a real model name.
        logger.warning("general_answer: OpenRouter call failed: %s",
                       exc, exc_info=True)
        raise HTTPException(503, "Сервис ИИ временно недоступен, "
                                 "попробуйте позже")


@router.get("/chats")
def list_chats(mode: str = None, q: str = None, case_id: int = None,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = db.query(Chat).filter_by(user_id=user.id)
    if mode in ("general", "lawyer"):
        query = query.filter_by(mode=mode)
    if q:
        query = query.filter(Chat.title.contains(q))
    if case_id is not None:
        # IDEAS.md #30: filter by case — a foreign case is 404, not
        # an empty list (the id must never be confirmed to exist).
        from .cases import get_owned_case
        get_owned_case(db, case_id, user)
        query = query.filter_by(case_id=case_id)
    rows = query.order_by(Chat.pinned.desc(), Chat.updated_at.desc()).all()
    return [_chat_out(c) for c in rows]


# --- Idea #22/#23: полнотекстовый поиск по истории диалогов -----------
# GET /chats?q= ищет только по названиям; здесь — по названиям И по
# тексту сообщений (вопросы пользователя и ответы юриста) с фрагментами.
# Путь #23: FTS5-индекс `messages_fts` (см. app/chat_fts.py) — ищет по
# всей истории, без лимита. Когда FTS5 недоступен или выключен
# (LAWYERAI_DISABLE_FTS5=1) — тот же ответ даёт casefold-скан #22 по
# 2000 последним сообщениям.
@router.get("/chats/search")
def search_chats(q: str = Query(..., min_length=1, max_length=200),
                 mode: str = None,
                 limit: int = Query(20, ge=1, le=50),
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    needle = (q or "").strip()
    if len(needle) < 2:
        raise HTTPException(422, "Запрос для поиска — от 2 символов")
    mode_filter = mode if mode in ("general", "lawyer") else None
    chat_q = db.query(Chat).filter_by(user_id=user.id)
    if mode_filter:
        chat_q = chat_q.filter_by(mode=mode_filter)
    chats = chat_q.order_by(Chat.updated_at.desc()).all()
    if not chats:
        return []
    chat_ids = [c.id for c in chats]
    by_id = {c.id: c for c in chats}

    hits = search_chats_fts(db, chat_ids, needle)
    if hits is None:
        hits = search_chats_scan(db, chat_ids, needle)

    folded = needle.casefold()
    for c in chats:
        title = c.title or ""
        if folded in title.casefold():
            h = hits.setdefault(c.id, {"matches": [], "count": 0,
                                       "last": c.updated_at})
            h["count"] += 1
            h["matches"].insert(0, {"message_id": None, "role": "title",
                                    "snippet": title})
            h["matches"] = h["matches"][:SEARCH_SNIPPETS_PER_CHAT]
            if c.updated_at and (h["last"] is None
                                 or c.updated_at > h["last"]):
                h["last"] = c.updated_at

    results = []
    for chat_id, h in hits.items():
        c = by_id.get(chat_id)
        if c is None:
            continue
        out = _chat_out(c)
        out["match_count"] = h["count"]
        out["matches"] = h["matches"]
        results.append((h["last"] or c.updated_at, out))
    results.sort(key=lambda t: (t[0].replace(tzinfo=None)
                                if t[0] is not None else datetime.min),
                 reverse=True)
    return [out for _, out in results[:limit]]


@router.post("/chats")
def create_chat(data: ChatCreate, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    mode = data.mode if data.mode in ("general", "lawyer") else "general"
    if data.case_id is not None:
        from .cases import get_owned_case
        get_owned_case(db, data.case_id, user)
    chat = Chat(user_id=user.id, mode=mode,
                title=data.title or "Новый диалог",
                case_id=data.case_id)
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
    # Attachment files on disk are not covered by the ORM cascade:
    # remove them after the rows are gone, best-effort.
    paths = [a.path for a in db.query(ChatAttachment)
             .filter_by(chat_id=chat.id).all()]
    db.delete(chat)
    db.commit()
    for p in paths:
        try:
            if p and os.path.exists(p):
                os.remove(p)
        except OSError:
            pass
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


@router.get("/chats/{chat_id}/export-pdf")
def export_chat_pdf(chat_id: int, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Export the whole consultation to PDF (IDEAS.md #18).

    All messages, in chronological order, with the assistant's
    sources. Owner only: a foreign chat is 404, same as the other
    chat endpoints. The file is generated on the fly into
    GENERATED_DIR and served with an ASCII-only filename (Cyrillic
    in Content-Disposition breaks latin-1).
    """
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    messages = (db.query(Message).filter_by(chat_id=chat_id)
                .order_by(Message.id).all())
    attachments = db.query(ChatAttachment).filter_by(chat_id=chat_id).all()
    path = os.path.join(GENERATED_DIR, f"chat_{chat.id}.pdf")
    build_chat_pdf(chat, messages, path, attachments=attachments)
    safe_name = (f"chat_{chat.id}_"
                 f"{datetime.now(timezone.utc).strftime('%Y%m%d')}.pdf")
    return FileResponse(path, media_type="application/pdf",
                        filename=safe_name,
                        headers={"Content-Disposition":
                                 f'attachment; filename="{safe_name}"',
                                 "X-Content-Type-Options": "nosniff"})


def _sse_event(event_id: int, payload: dict) -> str:
    """One SSE event: `id:` carries the per-stream sequential event
    number (0-based), `data:` the JSON payload."""
    return (f"id: {event_id}\n"
            f"data: {json.dumps(payload, ensure_ascii=False)}\n\n")


def _live_chunks(content: str) -> list:
    """(event_id, delta) pairs of the live SSE stream for `content`.

    The live stream splits on single spaces and appends one trailing
    space per word, so the deltas join to ``content + " "``. The resume
    endpoint replays exactly these chunks (M-A4) — both paths share
    this helper, so they cannot drift apart again.
    """
    return [(i, word + " ") for i, word in enumerate(content.split(" "))]


@router.get("/chats/{chat_id}/messages")
def list_messages(chat_id: int, limit: int = 20, before_id: int = None,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """Paginated chat history (IDEAS.md #10).

    First page = the `limit` latest messages, chronological order.
    Pass `next_before_id` from the previous page as `before_id` to walk
    older messages; every message is returned exactly once.

    - `limit` is clamped to [1, 100] (out-of-range values are clamped,
      never rejected).
    - `before_id` must be the id of a message in THIS chat, otherwise
      404. A foreign chat is 404, as with the other chat endpoints.
    """
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    limit = max(1, min(100, limit))
    query = db.query(Message).filter_by(chat_id=chat_id)
    if before_id is not None:
        cursor = query.filter_by(id=before_id).first()
        if not cursor:
            raise HTTPException(404, "Сообщение не найдено")
        query = query.filter(Message.id < before_id)
    rows = query.order_by(Message.id.desc()).limit(limit + 1).all()
    has_more = len(rows) > limit
    page = rows[:limit][::-1]  # chronological order within the page
    # Attachments ride with their user message (one batch query, not
    # one per message): {id, filename, size_bytes} for the UI chips.
    att_rows = (db.query(ChatAttachment).filter(
        ChatAttachment.message_id.in_([m.id for m in page])).all()
        if page else [])
    by_msg: dict[int, list] = {}
    for a in att_rows:
        by_msg.setdefault(a.message_id, []).append(
            {"id": a.id, "filename": a.filename,
             "size_bytes": a.size_bytes})
    return {"messages": [_msg_out(m, by_msg.get(m.id, [])) for m in page],
            "has_more": has_more,
            "next_before_id": page[0].id if has_more else None}


@router.get("/chats/{chat_id}/messages/{mid}/stream")
def resume_message_stream(chat_id: int, mid: int,
                          offset: int = Query(0, ge=0),
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    """Resume an interrupted SSE stream (IDEAS.md #10).

    Re-streams the already saved assistant message `mid` from `offset`
    characters into its content, with the same word `delta` chunks and
    the same `id:` event numbers as the live stream (M-A4): the first
    emitted delta is the live chunk containing `offset`, sliced at the
    offset, carrying its ORIGINAL event id — ids never restart at 0
    and chunks are never re-split mid-word. `offset` counts CHARACTERS
    (Python str code points), not tokens or words; `offset >=
    len(content)` yields only the `done` event (whose id is the number
    of live chunks). A non-assistant message or a foreign chat is 404.
    Negative offset is 422.
    """
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    msg = db.query(Message).filter_by(id=mid, chat_id=chat_id).first()
    if not msg or msg.role != "assistant":
        raise HTTPException(404, "Сообщение не найдено")
    content = msg.content or ""
    chunks = _live_chunks(content)

    def gen():
        # Char offset of each live chunk start.
        starts, pos = [], 0
        for _eid, delta in chunks:
            starts.append(pos)
            pos += len(delta)
        if offset < len(content):
            for eid, delta in chunks:
                start = starts[eid]
                if start + len(delta) <= offset:
                    continue  # fully before the resume point
                if offset > start:
                    delta = delta[offset - start:]
                yield _sse_event(eid, {"delta": delta})
        yield _sse_event(len(chunks), {"done": True, "message": _msg_out(msg)})

    return StreamingResponse(gen(), media_type="text/event-stream",
                            headers={"X-Accel-Buffering": "no",
                                     "Cache-Control": "no-cache"})


@router.post("/chats/{chat_id}/messages")
def send_message(chat_id: int, data: MessageIn,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Send a message and get the answer (streamed SSE by default).

    M-A6: the user message is persisted ONLY after the LLM call
    succeeds, together with the assistant reply in one commit — a 503
    leaves no orphan user message behind, and a client retry posts no
    second copy (a retry with the same ``client_msg_id`` replays the
    saved reply instead). The history passed to the general model no
    longer contains the just-sent message twice.
    """
    chat = db.query(Chat).filter_by(id=chat_id, user_id=user.id).first()
    if not chat:
        raise HTTPException(404, "Диалог не найден")
    if not data.content.strip():
        raise HTTPException(400, "Пустое сообщение")
    # IDEAS.md #29: prompt-injection guard — a message that tries to
    # override the system prompt never reaches the model (either mode).
    # Checked before check_limit: a blocked attempt does not consume
    # the daily request quota. Only the message text is scanned, never
    # attachment content (a pasted document may quote such phrases).
    guard = check_prompt_injection(data.content)
    if guard["blocked"]:
        logger.warning(
            "prompt-guard: blocked message from user %s (%s)",
            user.id, ", ".join(guard["matches"]))
        raise HTTPException(
            422,
            "Сообщение похоже на попытку изменить инструкции ассистента. "
            "Задайте вопрос иначе — просто опишите вашу ситуацию.")
    kind = "lawyer" if chat.mode == "lawyer" else "general"
    check_limit(db, user, kind)

    # Idempotency replay: the same key in this chat already has a
    # saved reply — return it instead of answering twice. The reply
    # is returned as plain JSON (its stream, if any, is long gone).
    if data.client_msg_id:
        existing = db.query(Message).filter_by(
            chat_id=chat.id, role="user",
            client_msg_id=data.client_msg_id).first()
        if existing is not None:
            reply = db.query(Message).filter(
                Message.chat_id == chat.id,
                Message.role == "assistant",
                Message.id > existing.id).order_by(Message.id).first()
            if reply is not None:
                return _msg_out(reply)

    # Depth: explicit request value wins, else the user's search_depth
    # setting, else "deep" (downgraded to "quick" for tariffs without
    # deep_search inside _lawyer_answer).
    user_settings = {}
    try:
        from .settings import get_user_settings_dict
        user_settings = get_user_settings_dict(db, user.id)
    except Exception:
        pass
    depth = data.depth
    if depth not in ("deep", "quick"):
        depth = user_settings.get("chats", {}).get("search_depth") or "deep"
    if depth not in ("deep", "quick"):
        depth = "deep"
    title_usage, title_cost = {}, 0.0
    if chat.title == "Новый диалог":
        chat.title, title_usage, title_cost = _auto_title(
            db, user, data.content, user_settings, chat.title)
    # Attachments: only pending files of THIS chat. A wrong id (foreign
    # chat, already sent, unknown) is 400, not a silent skip. The
    # context is built BEFORE the answer call; the files are linked to
    # the user message only AFTER the answer succeeds, in the same
    # commit — a 503 never consumes them.
    attachments = []
    if data.attachment_ids:
        ids = list(dict.fromkeys(data.attachment_ids))
        attachments = (db.query(ChatAttachment)
                       .filter(ChatAttachment.chat_id == chat.id,
                               ChatAttachment.id.in_(ids),
                               ChatAttachment.message_id.is_(None)).all())
        if len(attachments) != len(ids):
            raise HTTPException(400, "Вложение не найдено или уже отправлено")
    attachment_ctx = build_attachment_context(attachments)
    history = db.query(Message).filter_by(chat_id=chat.id).order_by(Message.id).all()

    kb = get_kb()
    web_search = None
    retrieval = None
    if chat.mode == "lawyer":
        answer, sources, usage, cost, web_search, retrieval = _lawyer_answer(
            data.content, kb, user, depth, db=db,
            attachment_context=attachment_ctx)
        model = llm.resolve_models(db)[0]
    else:
        answer, model, usage, cost = _general_answer(data.content, history,
                                                     user, db=db,
                                                     attachment_context=attachment_ctx)
        sources = []

    if llm.is_mock_mode():
        # No model was actually called: never show a model name or
        # a token count for a demo answer.
        model = "demo"
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        cost = 0.0
    else:
        # M-S9: the auto-title call is real spend — add it to the
        # request's totals (mock mode has no title call at all).
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            usage[key] = usage.get(key, 0) + title_usage.get(key, 0)
        cost = round(cost + title_cost, 6)

    # Idea #33: follow-up suggestions, derived from the answer's own
    # cited sources — no extra model call, same in mock and real mode.
    suggestions = follow_up_suggestions(sources, kind)
    user_msg = Message(chat_id=chat.id, role="user", content=data.content,
                       client_msg_id=data.client_msg_id or "")
    assistant = Message(chat_id=chat.id, role="assistant", content=answer,
                        sources_json=json.dumps(sources, ensure_ascii=False),
                        suggestions_json=json.dumps(suggestions,
                                                    ensure_ascii=False),
                        model=model, tokens=usage.get("total_tokens", len(answer.split())))
    db.add(user_msg)
    db.flush()  # user_msg.id is needed to link the attachments below
    for a in attachments:
        a.message_id = user_msg.id
    db.add(assistant)
    chat.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(assistant)
    # increment only after a successful answer (C-08)
    bump_counter(db, user.id, kind, tokens=assistant.tokens, cost_usd=cost,
                 model=model)

    if data.stream:
        def gen():
            # SSE: stream the answer in word chunks, then a done event.
            # Chunks/ids come from _live_chunks so the resume endpoint
            # can replay exactly these events (M-A4).
            chunks = _live_chunks(answer)
            for eid, delta in chunks:
                yield _sse_event(eid, {"delta": delta})
            done_msg = _msg_out(assistant)
            if web_search is not None:
                done_msg["web_search"] = web_search
            if retrieval is not None:
                done_msg["retrieval"] = retrieval
            yield _sse_event(len(chunks),
                             {"done": True, "message": done_msg})
        return StreamingResponse(gen(), media_type="text/event-stream",
                                headers={"X-Accel-Buffering": "no",
                                         "Cache-Control": "no-cache"})
    out = _msg_out(assistant)
    if web_search is not None:
        out["web_search"] = web_search
    if retrieval is not None:
        out["retrieval"] = retrieval
    return out


@router.post("/chats/{chat_id}/messages/{mid}/rate")
def rate_message(chat_id: int, mid: int, body: RateIn,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    msg = db.query(Message).join(Chat).filter(
        Message.id == mid, Message.chat_id == chat_id,
        Chat.user_id == user.id).first()
    if not msg:
        raise HTTPException(404, "Сообщение не найдено")
    rating = body.rating
    if rating not in (1, -1, None):
        raise HTTPException(400, "rating должен быть 1, -1 или null")
    msg.rating = rating
    msg.rating_reason = (body.reason or "")[:500]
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
    web_search = None
    retrieval = None
    # Retry answers the same question with the same files: rebuild the
    # context from the attachments linked to the original user message.
    prev_atts = (db.query(ChatAttachment)
                 .filter_by(message_id=prev.id).all())
    attachment_ctx = build_attachment_context(prev_atts)
    if msg.chat.mode == "lawyer":
        answer, sources, usage, cost, web_search, retrieval = _lawyer_answer(
            prev.content, kb, user, "deep", db=db,
            attachment_context=attachment_ctx)
    else:
        answer, _, usage, cost = _general_answer(prev.content, [], user,
                                                 db=db,
                                                 attachment_context=attachment_ctx)
        sources = []
    if llm.is_mock_mode():
        msg.model = "demo"
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        cost = 0.0
    msg.content = answer
    msg.sources_json = json.dumps(sources, ensure_ascii=False)
    # Idea #33: a retried answer gets fresh suggestions for its sources.
    msg.suggestions_json = json.dumps(
        follow_up_suggestions(sources, kind), ensure_ascii=False)
    msg.tokens = usage.get("total_tokens", len(answer.split()))
    db.commit()
    bump_counter(db, user.id, kind, tokens=msg.tokens, cost_usd=cost)
    out = _msg_out(msg)
    if web_search is not None:
        out["web_search"] = web_search
    if retrieval is not None:
        out["retrieval"] = retrieval
    return out
