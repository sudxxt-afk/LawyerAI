"""Elasticsearch search for LawyerAI, with a transparent RAG fallback.

The live search backend is Elasticsearch when it is enabled AND
reachable; otherwise every caller silently uses the local TF-IDF
``KnowledgeBase`` (``rag.py``) with identical result shapes, so the API
responses never change shape and the lawyer chat post-check
(``check_citations`` against ``kb``) keeps working on the same dicts.

Config is read from ``app.config`` first (the parallel config worker
adds the ``ELASTICSEARCH_*`` names there); when a name is not in
``app.config`` yet, ``os.environ`` with the same defaults is used.
Nothing here writes config — this module only reads it.

An empty Elasticsearch result is an HONEST empty result: the fallback
to RAG happens only on error / unavailability, never on zero hits.
Without ``elasticsearch-py`` installed the module still imports and
every search degrades to RAG (``available=False``).
"""
import logging
import os
import re

logger = logging.getLogger(__name__)

try:
    from elasticsearch import Elasticsearch
except ImportError:  # elasticsearch-py not installed: degrade to RAG
    Elasticsearch = None  # type: ignore[assignment]

try:
    from . import config as _app_config
except Exception:  # pragma: no cover - config import must never break search
    _app_config = None  # type: ignore[assignment]

try:
    from .es_mappings import kb_index, templates_index
except ImportError:  # pragma: no cover - stub file ships with this module
    def kb_index(prefix="lawyerai"):
        return f"{prefix}_kb"

    def templates_index(prefix="lawyerai"):
        return f"{prefix}_templates"


# Chunk dict keys, exactly as KnowledgeBase.search() in rag.py returns
# them (text is capped at 1200 chars there too).
_CHUNK_FIELDS = ("id", "act", "article", "part", "edition_date", "text",
                 "source_url", "tags", "verified_at")
_TEXT_CAP = 1200

_es_client = None
_es_client_tried = False


def _setting(name, default):
    """Read one ELASTICSEARCH_* setting: app.config first, env fallback."""
    if _app_config is not None:
        value = getattr(_app_config, name, None)
        if value is not None and value != "":
            return value
    return os.environ.get(name, default)


def es_enabled():
    """True only when ES is explicitly enabled AND a URL is configured."""
    enabled = str(_setting("ELASTICSEARCH_ENABLED", "false")).strip().lower()
    if enabled != "true":
        return False
    return bool(str(_setting("ELASTICSEARCH_URL", "")).strip())


def get_es_client():
    """Lazy singleton Elasticsearch client, or None when unusable.

    Never raises: disabled / missing library / bad config / unreachable
    host at construction time all yield None (reachability itself is
    only proven by ping, see ElasticsearchSearch.available).
    """
    global _es_client, _es_client_tried
    if _es_client_tried:
        return _es_client
    _es_client_tried = True
    if not es_enabled() or Elasticsearch is None:
        return None
    try:
        kwargs = {"request_timeout": 5, "max_retries": 1}
        api_key = str(_setting("ELASTICSEARCH_API_KEY", "") or "").strip()
        if api_key:
            kwargs["api_key"] = api_key
        else:
            username = str(_setting("ELASTICSEARCH_USERNAME", "") or "")
            password = str(_setting("ELASTICSEARCH_PASSWORD", "") or "")
            if username:
                kwargs["basic_auth"] = (username, password)
        _es_client = Elasticsearch(
            str(_setting("ELASTICSEARCH_URL", "")).strip(), **kwargs)
    except Exception:
        logger.warning("elasticsearch: client construction failed",
                       exc_info=True)
        _es_client = None
    return _es_client


def _response_dict(resp):
    """elasticsearch-py 8/9 returns an ObjectApiResponse; unwrap to dict."""
    if hasattr(resp, "body"):
        return resp.body
    return resp


class ElasticsearchSearch:
    """Thin search client over the lawyerai_* indices.

    ``available`` is set once at construction (single ping) and cached:
    a dead node is detected here, not per query, so callers can fall
    back to RAG without paying a timeout on every request.
    """

    def __init__(self, client=None, prefix=None):
        self.prefix = (prefix or str(
            _setting("ELASTICSEARCH_INDEX_PREFIX", "lawyerai") or "lawyerai")
            .strip() or "lawyerai")
        self.client = client if client is not None else get_es_client()
        self.available = False
        if self.client is not None:
            try:
                self.available = bool(self.client.ping())
            except Exception:
                logger.warning("elasticsearch: ping failed", exc_info=True)
                self.available = False

    # -- chunks ---------------------------------------------------------
    def search_chunks(self, query, top_k=5, act=None, article=None):
        """Search the KB index; rag-compatible chunk dicts with 'score'.

        Returns [] when ES is unavailable. Raises on a query error so
        the caller (search_chunks_es_or_rag) can fall back to RAG.
        An empty hit list is returned as-is: zero hits is a real answer.
        """
        if not self.available:
            return []
        filters = []
        if act:
            # `act` is text with a keyword multi-field: a term filter
            # must target `act.keyword`, otherwise it never matches.
            filters.append({"term": {"act.keyword": act}})
        if article is not None and str(article) != "":
            filters.append({"term": {"article": str(article)}})
        # Статья, названная в самом вопросе ("ст. 421"), — тот же буст,
        # что и в локальном RAG (_apply_boosts): без него BM25 часто
        # ставит соседние статьи выше названной. Это только буст
        # (minimum_should_match не задан): ничего не фильтруется.
        should = []
        for num in dict.fromkeys(
                re.findall(r"ст\.?\s*(\d+(?:\.\d+)?)", query or "")):
            should.append({"term": {"article": {"value": num, "boost": 8}}})
        bool_query: dict = {
            "must": [{"multi_match": {
                "query": query,
                "fields": ["act^2", "text^3", "tags"]}}],
            "filter": filters}
        if should:
            bool_query["should"] = should
        # elasticsearch-py 9 removed the `body=` parameter: query parts
        # go as explicit kwargs (also valid on 8.x).
        resp = _response_dict(self.client.search(
            index=kb_index(self.prefix),
            size=max(1, int(top_k)),
            query={"bool": bool_query},
            highlight={"fields": {"text": {"fragment_size": 300,
                                            "number_of_fragments": 1}}}))
        out = []
        for hit in resp.get("hits", {}).get("hits", []):
            src = dict(hit.get("_source") or {})
            chunk = {k: src.get(k, "" if k != "tags" else [])
                     for k in _CHUNK_FIELDS}
            chunk["tags"] = src.get("tags") or []
            chunk["score"] = round(float(hit.get("_score") or 0), 3)
            if len(chunk.get("text", "")) > _TEXT_CAP:
                chunk["text"] = chunk["text"][:_TEXT_CAP]
            out.append(chunk)
        return out

    # -- templates ------------------------------------------------------
    def search_templates(self, query, top_k=10, category=None):
        """Search the templates index; light dicts for the catalogue.

        Returns [] when ES is unavailable; raises on a query error.
        """
        if not self.available:
            return []
        filters = []
        if category:
            filters.append({"term": {"category": category}})
        resp = _response_dict(self.client.search(
            index=templates_index(self.prefix),
            size=max(1, int(top_k)),
            query={"bool": {
                "must": [{"multi_match": {
                    "query": query,
                    "fields": ["title^3", "description^2", "text"]}}],
                "filter": filters}}))
        out = []
        for hit in resp.get("hits", {}).get("hits", []):
            src = dict(hit.get("_source") or {})
            out.append({
                "slug": src.get("slug", ""),
                "title": src.get("title", ""),
                "category": src.get("category", ""),
                "description": src.get("description", ""),
                "score": round(float(hit.get("_score") or 0), 3),
            })
        return out

    # -- suggest --------------------------------------------------------
    def suggest(self, query, size=5):
        """Autocomplete from the edge-ngram `*.suggest` sub-fields.

        The mapping has no completion fields: `title.suggest`
        (templates) and `text.suggest` (KB) are edge-ngram text fields,
        so a plain match query on them acts as prefix completion.
        Returns distinct template titles, then "act — ст. article"
        strings for KB hits. Never raises: any ES error yields [].
        """
        if not self.available or not (query or "").strip():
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

        try:
            resp = _response_dict(self.client.search(
                index=templates_index(self.prefix), size=size,
                query={"match": {"title.suggest": query}}))
            for hit in resp.get("hits", {}).get("hits", []):
                _add((hit.get("_source") or {}).get("title", ""))
        except Exception:
            logger.debug("elasticsearch: suggest failed on templates",
                         exc_info=True)
        if len(out) < size:
            try:
                resp = _response_dict(self.client.search(
                    index=kb_index(self.prefix), size=size,
                    query={"match": {"text.suggest": query}}))
                for hit in resp.get("hits", {}).get("hits", []):
                    src = hit.get("_source") or {}
                    act = (src.get("act") or "").strip()
                    article = str(src.get("article") or "").strip()
                    if act and article:
                        _add(f"{act} — ст. {article}")
                    elif act:
                        _add(act)
            except Exception:
                logger.debug("elasticsearch: suggest failed on kb",
                             exc_info=True)
        return out[:size]

    # -- health ---------------------------------------------------------
    def health(self):
        """{enabled, available, indices: {kb: count|None, templates: ...}}."""
        out = {"enabled": es_enabled(), "available": self.available,
               "indices": {"kb": None, "templates": None}}
        if not self.available:
            return out
        for key, index in (("kb", kb_index(self.prefix)),
                           ("templates", templates_index(self.prefix))):
            try:
                out["indices"][key] = int(_response_dict(
                    self.client.count(index=index)).get("count"))
            except Exception:
                logger.debug("elasticsearch: count failed on %s",
                             index, exc_info=True)
                out["indices"][key] = None
        return out


def search_chunks_es_or_rag(query, top_k, kb, act=None, article=None):
    """Try Elasticsearch, fall back to the local KnowledgeBase on error.

    Returns (chunks, source) with source "elasticsearch" or "rag".
    Fallback triggers: ES disabled, library missing, node unreachable
    (ping failed), or any query exception. An EMPTY Elasticsearch
    result is NOT a failure — it is returned as-is with source
    "elasticsearch", because zero hits is a legitimate answer.
    """
    if not es_enabled():
        return kb.search(query, top_k=top_k), "rag"
    try:
        es = ElasticsearchSearch()
    except Exception:
        logger.warning("elasticsearch: init failed, falling back to RAG",
                       exc_info=True)
        return kb.search(query, top_k=top_k), "rag"
    if not es.available:
        return kb.search(query, top_k=top_k), "rag"
    try:
        chunks = es.search_chunks(query, top_k=top_k,
                                  act=act, article=article)
    except Exception:
        logger.warning("elasticsearch: search failed, falling back to RAG",
                       exc_info=True)
        return kb.search(query, top_k=top_k), "rag"
    return chunks, "elasticsearch"
