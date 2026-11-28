"""Meilisearch search for LawyerAI, with a transparent RAG fallback.

The live search backend is Meilisearch when it is enabled AND
reachable; otherwise every caller silently uses the local TF-IDF
``KnowledgeBase`` (``rag.py``) with identical result shapes, so the API
responses never change shape and the lawyer chat post-check
(``check_citations`` against ``kb``) keeps working on the same dicts.

Config is read from ``app.config`` first; when a name is not in
``app.config`` yet, ``os.environ`` with the same defaults is used.
Nothing here writes config — this module only reads it.

An empty Meilisearch result is an HONEST empty result: the fallback
to RAG happens only on error / unavailability, never on zero hits.
Without ``meilisearch-python-sdk`` installed the module still imports
and every search degrades to RAG (``available=False``).

AsyncClient and the event loop (verified live 2026-11-28):
``meilisearch-python-sdk``'s ``AsyncClient`` wraps an httpx
``AsyncClient``, which is bound to the event loop that first uses
it — reusing one client across ``asyncio.run()`` calls raises
``RuntimeError: Event loop is closed``. So there is deliberately NO
long-lived singleton client here (unlike the old sync search
client): :func:`get_meili_client` creates a fresh client, and each
:class:`MeilisearchSearch` instance owns one client for its own
lifetime (one instance per request / per ``asyncio.run`` call), closing
it with :meth:`MeilisearchSearch.aclose`. The cost is one localhost
TCP connection per instance, not per query — the search layer is not
a hot path. The async methods (:meth:`MeilisearchSearch.search_chunks`
etc.) accept an injected client for tests and for the FastAPI request
loop, where a single client per request is fine.

Article boost (``ст. 421``): Meilisearch has no per-term boost, so
the ES ``term article boost 8`` is compensated with the two-call
merge from MEILI_DESIGN.md §2.3 — call A filtered to the named
article(s) first, call B unfiltered, A-hits on top, deduplicated
by id, capped at ``top_k``. Nothing is force-filtered: a named
article can never be lost, but a query without a match still
returns the general ranking.
"""
import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager

logger = logging.getLogger(__name__)

try:
    from meilisearch_python_sdk import AsyncClient
except ImportError:  # meilisearch-python-sdk not installed: degrade to RAG
    AsyncClient = None  # type: ignore[assignment]

try:
    from . import config as _app_config
except Exception:  # pragma: no cover - config import must never break search
    _app_config = None  # type: ignore[assignment]

try:
    from .meili_settings import from_iso_date, kb_index, templates_index
except ImportError:  # pragma: no cover - stub file ships with this module
    def kb_index(prefix="lawyerai"):
        return f"{prefix}_kb"

    def templates_index(prefix="lawyerai"):
        return f"{prefix}_templates"

    def from_iso_date(value):
        return value or ""


# Chunk dict keys, exactly as KnowledgeBase.search() in rag.py returns
# them (text is capped at 1200 chars there too).
_CHUNK_FIELDS = ("id", "act", "article", "part", "edition_date", "text",
                 "source_url", "tags", "verified_at")
_TEXT_CAP = 1200

# Article numbers named in the question itself ("ст. 421").
_ARTICLE_RE = re.compile(r"ст\.?\s*(\d+(?:\.\d+)?)")


def _setting(name, default):
    """Read one MEILISEARCH_* setting: app.config first, env fallback."""
    if _app_config is not None:
        value = getattr(_app_config, name, None)
        if value is not None and value != "":
            return value
    return os.environ.get(name, default)


def meili_enabled():
    """True only when Meili is explicitly enabled AND a URL is configured."""
    enabled = str(_setting("MEILISEARCH_ENABLED", "false")).strip().lower()
    if enabled != "true":
        return False
    return bool(str(_setting("MEILISEARCH_URL", "")).strip())


def get_meili_client():
    """Build a fresh AsyncClient, or None when unusable.

    Deliberately NOT a singleton (see the module docstring: httpx
    binds the client to its event loop, and reuse across
    ``asyncio.run()`` calls raises ``RuntimeError: Event loop is
    closed`` — verified live). Callers must ``await client.aclose()``
    when they created it; :class:`MeilisearchSearch` does that for
    clients it creates itself and never closes an injected one.
    Never raises: disabled / missing library / bad config all yield
    None (reachability itself is only proven by health, see
    :meth:`MeilisearchSearch._ensure_available`).
    """
    if not meili_enabled() or AsyncClient is None:
        return None
    try:
        api_key = str(_setting("MEILISEARCH_API_KEY", "") or "").strip()
        return AsyncClient(
            str(_setting("MEILISEARCH_URL", "")).strip(),
            api_key=api_key or None)
    except Exception:
        logger.warning("meilisearch: client construction failed",
                       exc_info=True)
        return None


def _run_sync(coro):
    """Run a coroutine from sync code, in any context.

    ``asyncio.run`` directly when no loop runs in this thread;
    otherwise offload to a fresh thread with its own loop (a running
    loop cannot be re-entered). Used by the sync wrappers so sync
    call sites (templates router, scripts) can use the async layer.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(coro)).result()


def _escape_filter_value(value):
    """Escape one value for Meilisearch `field = "value"` filter syntax."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def _hits(result):
    """Unwrap search hits from SDK SearchResults or a plain dict."""
    if hasattr(result, "hits"):
        return result.hits or []
    if isinstance(result, dict):
        return result.get("hits", []) or []
    return []


def _score_of(hit):
    """Ranking score 0..1 (show_ranking_score=True) rounded to 3."""
    try:
        return round(float(hit.get("_rankingScore") or 0), 3)
    except (TypeError, ValueError):
        return 0.0


class MeilisearchSearch:
    """Thin async search client over the lawyerai_* indices.

    ``available`` is set once per instance by a single health check
    (:meth:`_ensure_available`) and cached: a dead node is detected
    here, not per query, so callers can fall back to RAG without
    paying a timeout on every request.
    """

    def __init__(self, client=None, prefix=None):
        self.prefix = (prefix or str(
            _setting("MEILISEARCH_INDEX_PREFIX", "lawyerai") or "lawyerai")
            .strip() or "lawyerai")
        # Injected client (tests / one-per-request); None means a
        # fresh client is built (and closed) per MeilisearchSearch
        # instance — see _get_client.
        self.client = client
        self.available = False
        self._available_checked = False
        self._owned_client = None

    async def _get_client(self):
        """Client for this instance, created lazily and reused across
        calls on the same event loop.

        The client is owned by this instance when it created it
        (closed by :meth:`aclose`); an injected client is never
        closed here. One instance = one loop: a new instance per
        request / per ``asyncio.run`` keeps the httpx loop binding
        valid, while reuse inside the instance avoids paying a new
        TCP connection per query (measured live: ~250 ms per fresh
        client under load vs ~50 ms warm search on this VM).
        """
        if self.client is not None:
            return self.client
        if self._owned_client is None:
            self._owned_client = get_meili_client()
        return self._owned_client

    async def aclose(self):
        """Close the client this instance created, if any."""
        if self._owned_client is not None:
            try:
                await self._owned_client.aclose()
            except Exception:
                logger.debug("meilisearch: aclose failed", exc_info=True)
            self._owned_client = None

    @asynccontextmanager
    async def _client_ctx(self):
        """Yield this instance's client (back-compat helper)."""
        client = await self._get_client()
        yield client

    async def _ensure_available(self):
        """One health check per instance; True when the node answers."""
        if self._available_checked:
            return self.available
        self._available_checked = True
        # Enablement is the callers' policy (search_chunks_meili_or_rag
        # and meili_template_slugs check meili_enabled() first); this
        # class only asks whether a client exists and answers health.
        # With no injected client, get_meili_client() returns None
        # when Meili is disabled, so a direct MeilisearchSearch()
        # degrades to unavailable then too.
        try:
            async with self._client_ctx() as client:
                if client is None:
                    return False
                health = await client.health()
                status = getattr(health, "status", None)
                if status is None and isinstance(health, dict):
                    status = health.get("status")
                self.available = (status == "available" or health is True)
        except Exception:
            logger.warning("meilisearch: health check failed", exc_info=True)
            self.available = False
        return self.available

    # -- chunks ---------------------------------------------------------
    async def search_chunks(self, query, top_k=5, act=None, article=None):
        """Search the KB index; rag-compatible chunk dicts with 'score'.

        Returns [] when Meili is unavailable. Raises on a query error
        so the caller (search_chunks_meili_or_rag) can fall back to
        RAG. An empty hit list is returned as-is: zero hits is a
        real answer.
        """
        if not await self._ensure_available():
            return []
        if not (query or "").strip():
            return []
        base_filters = []
        if act:
            base_filters.append(f'act = "{_escape_filter_value(act)}"')
        if article is not None and str(article) != "":
            base_filters.append(
                f'article = "{_escape_filter_value(article)}"')
        numbers = list(dict.fromkeys(_ARTICLE_RE.findall(query or "")))
        async with self._client_ctx() as client:
            if client is None:
                return []
            index = client.index(kb_index(self.prefix))
            # Named article(s) in the question: two-call merge (§2.3
            # of the design). Only when no explicit article filter
            # was passed — otherwise the IN filter would contradict it.
            #
            # Fallback inside the pinned call (found live 2026-11-28):
            # with matchingStrategy "last" every word but the last is
            # mandatory, and with "frequency" the rarest term is
            # mandatory — so a long question ("по какой статье можно
            # уволить сотрудника ст. 81") returns ZERO pinned hits:
            # words like "сотрудника"/"можно" match other documents
            # but not the named article's chunks. When the full-query
            # pinned call is empty, retry it with just the numbers
            # ("81"): the filter still restricts to the named
            # article, and all its chunks come back (best chunk
            # first — e.g. tk-81-1 for ст. 81). The design's advice
            # to "consider matchingStrategy all" for long questions
            # is backwards: "all" is STRICTER than "last", not looser.
            if numbers and article in (None, ""):
                article_filter = "article IN [" + ", ".join(
                    f'"{n}"' for n in numbers) + "]"
                pinned = await self._search_kb(
                    index, query, top_k,
                    base_filters + [article_filter])
                if not pinned:
                    pinned = await self._search_kb(
                        index, " ".join(numbers), top_k,
                        base_filters + [article_filter])
                if len(pinned) >= top_k:
                    return pinned[:top_k]
                seen = {c["id"] for c in pinned}
                rest = await self._search_kb(index, query, top_k,
                                             base_filters)
                return (pinned + [c for c in rest
                                  if c["id"] not in seen])[:top_k]
            return await self._search_kb(index, query, top_k,
                                         base_filters)

    async def _search_kb(self, index, query, top_k, filters):
        """One KB search call; filters is a list of filter strings."""
        result = await index.search(
            query, limit=max(1, int(top_k)),
            filter=filters or None, show_ranking_score=True)
        out = []
        for hit in _hits(result):
            chunk = {k: hit.get(k, "" if k != "tags" else [])
                     for k in _CHUNK_FIELDS}
            chunk["tags"] = hit.get("tags") or []
            # Dates are stored ISO in the index; the RAG contract
            # uses ДД.ММ.ГГГГ — convert back on read.
            for date_field in ("edition_date", "verified_at"):
                chunk[date_field] = from_iso_date(chunk[date_field])
            chunk["score"] = _score_of(hit)
            if len(chunk.get("text", "")) > _TEXT_CAP:
                chunk["text"] = chunk["text"][:_TEXT_CAP]
            out.append(chunk)
        return out

    # -- templates ------------------------------------------------------
    async def search_templates(self, query, top_k=10, category=None):
        """Search the templates index; light dicts for the catalogue.

        Returns [] when Meili is unavailable; raises on a query error.
        """
        if not await self._ensure_available():
            return []
        if not (query or "").strip():
            return []
        filters = []
        if category:
            filters.append(
                f'category = "{_escape_filter_value(category)}"')
        async with self._client_ctx() as client:
            if client is None:
                return []
            index = client.index(templates_index(self.prefix))
            result = await index.search(
                query, limit=max(1, int(top_k)), filter=filters or None,
                show_ranking_score=True)
            out = []
            for hit in _hits(result):
                out.append({
                    "slug": hit.get("slug", ""),
                    "title": hit.get("title", ""),
                    "category": hit.get("category", ""),
                    "description": hit.get("description", ""),
                    "score": _score_of(hit),
                })
            return out

    # -- suggest --------------------------------------------------------
    async def suggest(self, query, size=5):
        """Autocomplete from prefix search on title / KB text.

        Meilisearch has no completion fields or n-grams: suggest is
        a plain search, relying on prefix search (only the last
        word of the query is a prefix). Returns distinct template
        titles, then "act — ст. article" strings for KB hits.
        Never raises: any Meili error yields [].
        """
        if not await self._ensure_available():
            return []
        if not (query or "").strip():
            return []
        size = max(1, int(size))
        seen = set()
        out = []

        def _add(text):
            text = (text or "").strip()
            key = text.lower()
            if text and key not in seen:
                seen.add(key)
                out.append(text)

        async with self._client_ctx() as client:
            if client is None:
                return []
            try:
                result = await client.index(
                    templates_index(self.prefix)).search(
                        query, limit=size,
                        attributes_to_search_on=["title"],
                        attributes_to_retrieve=["title"])
                for hit in _hits(result):
                    _add(hit.get("title", ""))
            except Exception:
                logger.debug("meilisearch: suggest failed on templates",
                             exc_info=True)
            if len(out) < size:
                try:
                    result = await client.index(
                        kb_index(self.prefix)).search(
                            query, limit=size,
                            attributes_to_search_on=["text", "act"],
                            attributes_to_retrieve=["act", "article"])
                    for hit in _hits(result):
                        act = (hit.get("act") or "").strip()
                        article = str(hit.get("article") or "").strip()
                        if act and article:
                            _add(f"{act} — ст. {article}")
                        elif act:
                            _add(act)
                except Exception:
                    logger.debug("meilisearch: suggest failed on kb",
                                 exc_info=True)
        return out[:size]

    # -- health ---------------------------------------------------------
    async def health(self):
        """{enabled, available, indices: {kb: count|None, templates: ...}}."""
        if not await self._ensure_available():
            return {"enabled": meili_enabled(), "available": False,
                    "indices": {"kb": None, "templates": None}}
        out = {"enabled": meili_enabled(), "available": self.available,
               "indices": {"kb": None, "templates": None}}
        async with self._client_ctx() as client:
            if client is None:
                return out
            for key, index in (("kb", kb_index(self.prefix)),
                               ("templates", templates_index(self.prefix))):
                try:
                    stats = await client.index(index).get_stats()
                    count = getattr(stats, "number_of_documents", None)
                    if count is None and isinstance(stats, dict):
                        count = stats.get("numberOfDocuments")
                    out["indices"][key] = int(count)
                except Exception:
                    logger.debug("meilisearch: stats failed on %s",
                                 index, exc_info=True)
                    out["indices"][key] = None
        return out


async def search_chunks_meili_or_rag_async(query, top_k, kb, act=None,
                                           article=None):
    """Try Meilisearch, fall back to the local KnowledgeBase on error.

    Returns (chunks, source) with source "meilisearch" or "rag".
    Fallback triggers: Meili disabled, library missing, node
    unreachable (health failed), or any query exception. An EMPTY
    Meilisearch result is NOT a failure — it is returned as-is with
    source "meilisearch", because zero hits is a legitimate answer.
    """
    if not meili_enabled():
        return kb.search(query, top_k=top_k), "rag"
    meili = MeilisearchSearch()
    try:
        if not await meili._ensure_available():
            return kb.search(query, top_k=top_k), "rag"
        chunks = await meili.search_chunks(query, top_k=top_k,
                                           act=act, article=article)
    except Exception:
        logger.warning("meilisearch: search failed, falling back to RAG",
                       exc_info=True)
        return kb.search(query, top_k=top_k), "rag"
    finally:
        await meili.aclose()
    return chunks, "meilisearch"


def search_chunks_meili_or_rag(query, top_k, kb, act=None, article=None):
    """Sync wrapper around :func:`search_chunks_meili_or_rag_async`.

    Same contract (chunks, source); safe to call from sync code
    and from inside a running event loop (offloaded to a thread).
    """
    return _run_sync(search_chunks_meili_or_rag_async(
        query, top_k, kb, act=act, article=article))


async def meili_template_slugs_async(query, top_k=200, category=None):
    """Template slugs from Meilisearch, in relevance order.

    Returns None when Meili must not be used (disabled, unavailable,
    or any error) — the caller then keeps the old in-memory filter.
    An EMPTY list is different: Meili answered and nothing matched,
    so it is an honest empty result, not a fallback trigger.
    """
    if not query:
        return None
    try:
        if not meili_enabled():
            return None
        meili = MeilisearchSearch()
        try:
            if not await meili._ensure_available():
                return None
            hits = await meili.search_templates(query, top_k=top_k,
                                                category=category)
        finally:
            await meili.aclose()
        return [h.get("slug") for h in hits if h.get("slug")]
    except Exception:
        logger.warning("templates: meilisearch failed, using DB filter",
                       exc_info=True)
        return None


def meili_template_slugs_sync(query, top_k=200, category=None):
    """Sync wrapper around :func:`meili_template_slugs_async`."""
    return _run_sync(meili_template_slugs_async(query, top_k, category))
