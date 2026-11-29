"""Lawyer search: local RAG first, then whitelist web search (real provider).

RAG and web search run in parallel via asyncio.gather (P0). P3 sources
(consultant.ru, base.garant.ru) are honoured only when enabled in admin settings.
"""
import asyncio
import json

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import check_and_bump, get_current_user
from ..models import SearchLog, User
from ..rag import get_kb
from ..search import (WHITELIST, WebSearchProvider, get_search_settings,
                      is_p3, priority_of)
from ..tariffs import get_tariff

router = APIRouter(tags=["search"])


class SearchIn(BaseModel):
    # M-S1: cap the LLM input — an unbounded query is passed through
    # anonymize -> RAG tokenize -> HyDE draft -> a full LLM call, and
    # the request-count limit does not bound token cost.
    query: str = Field(..., max_length=2000)
    region: str = ""
    depth: str = "deep"


def _search_flags(db: Session) -> dict:
    cfg = get_search_settings(db)
    return {"consultant_enabled": cfg.get("consultant_enabled", True),
            "garant_enabled": cfg.get("garant_enabled", True),
            "web_search_enabled": cfg.get("web_search_enabled", True)}


@router.post("/lawyer/search")
async def lawyer_search(data: SearchIn, user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    # H2: a search costs a HyDE LLM call whenever embeddings + a key are
    # available, and it used to be unmetered. It counts against the
    # lawyer-chat daily limit (atomic reserve — see deps.check_and_bump)
    # and deep search is a paid-tariff feature, with the same gate as
    # the lawyer chat (routers/chats.py): a "deep" request on a tariff
    # without deep_search is downgraded to "quick".
    check_and_bump(db, user, "lawyer")
    tariff = get_tariff(user.tariff, db)
    depth = data.depth
    deep_blocked_reason = ""
    if depth == "deep" and not tariff.get("deep_search"):
        depth = "quick"
        deep_blocked_reason = ("Глубокий поиск включён на тарифе "
                               "«Стандарт» и выше")
    flags = _search_flags(db)
    settings = get_search_settings(db)
    kb = get_kb()
    top_k = 5 if depth == "deep" else 3

    async def rag_search():
        # RAG-only by design (hybrid decision 2026-11-28): the lawyer
        # search uses the same local hybrid KnowledgeBase as the lawyer
        # chat (TF-IDF + embeddings + reranker, HyDE when LLM is
        # available). Meilisearch serves the template catalogue only
        # and must never change /lawyer/search answers.
        return await asyncio.to_thread(kb.search, data.query, top_k=top_k)

    async def web_search():
        if depth != "deep":
            return [], {"enabled": False, "used": False,
                        "provider": settings.get("provider", "duckduckgo"),
                        "results_count": 0,
                        "reason": deep_blocked_reason or "quick",
                        "engines": {}}
        if not flags["web_search_enabled"]:
            return [], {"enabled": False, "used": False,
                        "provider": settings.get("provider", "duckduckgo"),
                        "results_count": 0, "reason": "disabled", "engines": {}}
        provider = WebSearchProvider(settings=settings)
        return await asyncio.to_thread(
            provider.search_with_meta, data.query, None,
            int(settings.get("max_sources", 5) or 5))

    chunks, (web_results, web_meta) = await asyncio.gather(
        rag_search(), web_search())
    search_backend = "rag"  # RAG-only: /lawyer/search never uses Meili.

    def p3_allowed(url: str) -> bool:
        if not is_p3(url):
            return True
        host = url.lower()
        if "consultant.ru" in host:
            return flags["consultant_enabled"]
        return flags["garant_enabled"]

    results = [{
        "title": f"{c.get('act')} — ст. {c.get('article')}",
        "act": c.get("act"), "article": c.get("article"),
        "snippet": c.get("text", "")[:300], "url": c.get("source_url", ""),
        "source": "База знаний", "date": c.get("edition_date", ""),
        "priority": priority_of(c.get("source_url", "")),
        "needs_primary_verification": False,
    } for c in chunks if p3_allowed(c.get("source_url", ""))]
    for r in web_results:
        if p3_allowed(r.get("url", "")) and not any(
                x["url"] == r["url"] for x in results):
            results.append(r)
    results.sort(key=lambda r: r.get("priority", 9))
    db.add(SearchLog(user_id=user.id, query=data.query,
                     domains_json=json.dumps(WHITELIST, ensure_ascii=False),
                     results_count=len(results)))
    db.commit()
    return {"results": results, "whitelist": WHITELIST,
            "provider": web_meta.get("provider", "duckduckgo"),
            "web_search": web_meta, "search_backend": search_backend,
            "depth": depth, "deep_blocked_reason": deep_blocked_reason,
            "p3": {"consultant_enabled": flags["consultant_enabled"],
                   "garant_enabled": flags["garant_enabled"]}}
