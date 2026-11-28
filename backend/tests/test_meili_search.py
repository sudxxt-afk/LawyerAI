"""Unit tests for the Meilisearch search layer (app/meili_search.py).

Hybrid (2026-11-28): Meilisearch serves ONLY the template catalogue.
The knowledge base, /lawyer/search and the lawyer chat are RAG-only,
so this file tests template search, suggest over template titles and
the health report — nothing about KB chunks.

Everything here runs against a MOCKED Meilisearch client — no live
node is needed. The tests pin the contract the rest of the app relies
on:

- template search returns light dicts (slug/title/category/
  description/score) and honours the category filter;
- an EMPTY Meilisearch result is an honest empty result for the
  template slugs helper (``[]``), while unavailability/disabled
  yields ``None`` so the caller falls back to the DB filter;
- suggest is prefix search over template titles, deduplicated.

The search layer is async (``meilisearch-python-sdk`` AsyncClient);
sync tests drive it with ``asyncio.run`` — no pytest-asyncio plugin
is needed. One test at the end runs against a LIVE node when one is
up (see ``TestLiveMeili``); it skips otherwise.
"""
import asyncio

import pytest

from app import meili_search
from app.meili_search import (
    MeilisearchSearch,
    get_meili_client,
    meili_enabled,
    meili_template_slugs_sync,
)


# --- Fake Meilisearch client ---------------------------------------------

class FakeHealth:
    def __init__(self, status="available"):
        self.status = status


class FakeResults:
    """Stands in for SDK SearchResults: only .hits matters here."""

    def __init__(self, hits):
        self.hits = hits


class FakeStats:
    def __init__(self, count, is_indexing=False):
        self.number_of_documents = count
        self.is_indexing = is_indexing


class FakeIndex:
    """One Meili index: records search calls, returns canned hits."""

    def __init__(self, search_response=None, search_side_effect=None,
                 stats=None):
        self.calls = []
        self._response = search_response
        self._side_effect = search_side_effect
        self._stats = stats if stats is not None else FakeStats(0)

    async def search(self, query, **kwargs):
        self.calls.append((query, kwargs))
        if isinstance(self._side_effect, Exception):
            raise self._side_effect
        if callable(self._side_effect):
            return self._side_effect(query, kwargs)
        return FakeResults(self._response or [])

    async def get_stats(self):
        if isinstance(self._stats, Exception):
            raise self._stats
        return self._stats


class FakeClient:
    """Stands in for AsyncClient: health() + index(uid)."""

    def __init__(self, health="available", indexes=None):
        self._health = health
        self.indexes = indexes or {}
        self.closed = False

    async def health(self):
        if isinstance(self._health, Exception):
            raise self._health
        return FakeHealth(self._health)

    def index(self, uid):
        return self.indexes.setdefault(uid, FakeIndex())

    async def aclose(self):
        self.closed = True


def make_client(health="available", tpl_hits=None,
                tpl_side_effect=None, tpl_count=500):
    """A mock Meili client with the templates index only."""
    return FakeClient(
        health=health,
        indexes={
            "lawyerai_templates": FakeIndex(
                search_response=tpl_hits,
                search_side_effect=tpl_side_effect,
                stats=FakeStats(tpl_count)),
        })


def run(coro):
    return asyncio.run(coro)


# --- MeilisearchSearch: availability -------------------------------------

def test_available_when_health_ok():
    meili = MeilisearchSearch(client=make_client())
    assert run(meili._ensure_available()) is True
    assert meili.available is True


def test_unavailable_when_health_not_available():
    meili = MeilisearchSearch(client=make_client(health="unavailable"))
    assert run(meili._ensure_available()) is False


def test_unavailable_when_health_raises():
    meili = MeilisearchSearch(client=make_client(health=RuntimeError("down")))
    assert run(meili._ensure_available()) is False


def test_availability_checked_once(monkeypatch):
    client = make_client()
    calls = {"n": 0}
    orig_health = client.health

    async def counting_health():
        calls["n"] += 1
        return await orig_health()

    monkeypatch.setattr(client, "health", counting_health)
    meili = MeilisearchSearch(client=client)
    run(meili._ensure_available())
    run(meili._ensure_available())
    assert calls["n"] == 1


# --- search_templates ----------------------------------------------------

def test_search_templates_returns_light_dicts():
    client = make_client(tpl_hits=[
        {"slug": "dogovor-arendy", "title": "Договор аренды",
         "category": "недвижимость", "description": "Аренда квартиры",
         "_rankingScore": 0.9123},
        {"slug": "isk", "title": "Исковое заявление", "category": "суд",
         "description": "Иск в суд", "_rankingScore": 0.5},
    ])
    meili = MeilisearchSearch(client=client)
    out = run(meili.search_templates("аренда", top_k=10))
    assert out == [
        {"slug": "dogovor-arendy", "title": "Договор аренды",
         "category": "недвижимость", "description": "Аренда квартиры",
         "score": 0.912},
        {"slug": "isk", "title": "Исковое заявление", "category": "суд",
         "description": "Иск в суд", "score": 0.5},
    ]
    _, kwargs = client.indexes["lawyerai_templates"].calls[0]
    assert kwargs["limit"] == 10


def test_search_templates_category_filter_is_filter_string():
    client = make_client()
    meili = MeilisearchSearch(client=client)
    run(meili.search_templates("договор", category="недвижимость"))
    _, kwargs = client.indexes["lawyerai_templates"].calls[0]
    assert kwargs["filter"] == ['category = "недвижимость"']


def test_search_templates_unavailable_returns_empty():
    client = make_client(health="unavailable")
    meili = MeilisearchSearch(client=client)
    assert run(meili.search_templates("договор")) == []


# --- suggest -------------------------------------------------------------

def test_suggest_dedupes_case_insensitively():
    client = make_client(
        tpl_hits=[{"title": "Договор аренды"}, {"title": "договор аренды"},
                  {"title": "Договор купли-продажи"}])
    meili = MeilisearchSearch(client=client)
    out = run(meili.suggest("договор", size=5))
    assert out == ["Договор аренды", "Договор купли-продажи"]


def test_suggest_searches_title_only():
    client = make_client()
    meili = MeilisearchSearch(client=client)
    run(meili.suggest("договор", size=5))
    _, tpl_kwargs = client.indexes["lawyerai_templates"].calls[0]
    assert tpl_kwargs["attributes_to_search_on"] == ["title"]


def test_suggest_never_raises_when_node_errors():
    client = make_client(tpl_side_effect=RuntimeError("down"))
    meili = MeilisearchSearch(client=client)
    assert run(meili.suggest("договор")) == []


def test_suggest_empty_query_returns_empty_without_calling():
    client = make_client()
    meili = MeilisearchSearch(client=client)
    assert run(meili.suggest("   ")) == []
    assert run(meili.suggest("")) == []
    assert client.indexes["lawyerai_templates"].calls == []


def test_suggest_unavailable_returns_empty():
    client = make_client(health="unavailable")
    meili = MeilisearchSearch(client=client)
    assert run(meili.suggest("договор")) == []


# --- health --------------------------------------------------------------

def test_health_reports_counts():
    client = make_client(tpl_count=500)
    meili = MeilisearchSearch(client=client)
    assert run(meili.health()) == {
        "enabled": meili_search.meili_enabled(),
        "available": True,
        "indices": {"templates": 500},
    }


def test_health_unavailable_reports_none_counts():
    client = make_client(health="unavailable")
    meili = MeilisearchSearch(client=client)
    health = run(meili.health())
    assert health["available"] is False
    assert health["indices"] == {"templates": None}


def test_health_stats_error_reports_none_for_that_index():
    client = make_client()
    client.indexes["lawyerai_templates"]._stats = RuntimeError("no index")
    meili = MeilisearchSearch(client=client)
    assert run(meili.health())["indices"] == {"templates": None}


# --- get_meili_client ----------------------------------------------------

def test_get_meili_client_none_when_disabled(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: False)
    assert get_meili_client() is None


def test_get_meili_client_none_when_library_missing(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: True)
    monkeypatch.setattr(meili_search, "AsyncClient", None)
    assert get_meili_client() is None


def test_get_meili_client_builds_fresh_client_per_call(monkeypatch):
    # No singleton: httpx binds the AsyncClient to its event loop,
    # and reuse across asyncio.run() calls raises "Event loop is
    # closed" (verified live). Each call builds a new client.
    from app import config

    monkeypatch.setattr(config, "MEILISEARCH_ENABLED", True)
    monkeypatch.setattr(config, "MEILISEARCH_URL", "http://127.0.0.1:7700")
    monkeypatch.setattr(config, "MEILISEARCH_API_KEY", "")
    first = get_meili_client()
    second = get_meili_client()
    assert first is not None and second is not None
    assert first is not second
    run(first.aclose())
    run(second.aclose())


# --- meili_enabled -------------------------------------------------------

def test_meili_enabled_needs_flag_and_url(monkeypatch):
    from app import config

    monkeypatch.setattr(config, "MEILISEARCH_ENABLED", True)
    monkeypatch.setattr(config, "MEILISEARCH_URL", "http://127.0.0.1:7700")
    assert meili_search.meili_enabled() is True
    monkeypatch.setattr(config, "MEILISEARCH_URL", "")
    assert meili_search.meili_enabled() is False
    monkeypatch.setattr(config, "MEILISEARCH_URL", "http://127.0.0.1:7700")
    monkeypatch.setattr(config, "MEILISEARCH_ENABLED", False)
    assert meili_search.meili_enabled() is False


# --- meili_template_slugs_sync -------------------------------------------

def test_template_slugs_sync_returns_slugs(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: True)
    monkeypatch.setattr(
        meili_search, "get_meili_client",
        lambda: make_client(tpl_hits=[
            {"slug": "a", "_rankingScore": 0.9},
            {"slug": "b", "_rankingScore": 0.8}]))
    assert meili_template_slugs_sync("договор") == ["a", "b"]


def test_template_slugs_sync_none_when_disabled(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: False)
    assert meili_template_slugs_sync("договор") is None


def test_template_slugs_sync_none_when_unavailable(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: True)
    monkeypatch.setattr(meili_search, "get_meili_client",
                        lambda: make_client(health="unavailable"))
    assert meili_template_slugs_sync("договор") is None


def test_template_slugs_sync_empty_list_is_honest(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: True)
    monkeypatch.setattr(meili_search, "get_meili_client",
                        lambda: make_client(tpl_hits=[]))
    assert meili_template_slugs_sync("абракадабра") == []


# --- /lawyer/search response still carries search_backend --------------

def test_search_endpoint_reports_rag_backend_when_meili_disabled(
        client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/lawyer/search",
                    json={"query": "увольнение ст 81"}, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["search_backend"] == "rag"
    assert body["results"]


# --- lawyer chat is RAG-only (architectural decision) -------------------
#
# Meilisearch serves template/document search only; the lawyer chat
# retrieves from the local hybrid KnowledgeBase, which scores higher
# on the legal benchmark (recall@5 0.969 vs plain ES BM25 0.612).
# Guard: the chat router must not reference the Meili helper at all,
# so enabling Meili can never silently change chat answers.

def test_chat_router_does_not_use_meilisearch():
    import pathlib
    src = pathlib.Path(__file__).resolve().parent.parent.joinpath(
        "app", "routers", "chats.py").read_text(encoding="utf-8")
    assert "meili_search" not in src
    assert "search_chunks_meili_or_rag" not in src


# --- /lawyer/search is RAG-only (hybrid decision) -----------------------
#
# Same rule as the lawyer chat: /lawyer/search retrieves from the local
# hybrid KnowledgeBase. Meilisearch serves the template catalogue only.
# Guard: the search router must not reference the Meili helper at all,
# so enabling Meili can never silently change /lawyer/search answers.

def test_search_router_does_not_use_meilisearch():
    import pathlib
    src = pathlib.Path(__file__).resolve().parent.parent.joinpath(
        "app", "routers", "search.py").read_text(encoding="utf-8")
    assert "meili_search" not in src
    assert "search_chunks_meili_or_rag" not in src
    assert "MeilisearchSearch" not in src


# --- live node -----------------------------------------------------------
#
# Runs only when a Meilisearch node is up on 127.0.0.1:7700 with the
# test master key and the templates index is loaded (--full). The
# migration run starts the binary itself before pytest; in CI it skips.

class TestLiveMeili:
    @staticmethod
    def _node_up():
        import socket
        try:
            with socket.create_connection(("127.0.0.1", 7700), timeout=1):
                return True
        except OSError:
            return False

    @pytest.fixture(autouse=True)
    def _live_only(self, monkeypatch):
        if not self._node_up():
            pytest.skip("no live Meilisearch node on 127.0.0.1:7700")
        # Templates index must be loaded (--full); otherwise the live
        # tests fail on index_not_found instead of testing search.
        import urllib.request
        req = urllib.request.Request(
            "http://127.0.0.1:7700/indexes/lawyerai_templates",
            headers={"Authorization": "Bearer test-master-key-1234567890"})
        try:
            urllib.request.urlopen(req, timeout=2)
        except Exception:
            pytest.skip("lawyerai_templates not indexed — run --full first")
        from app import config

        monkeypatch.setattr(config, "MEILISEARCH_ENABLED", True)
        monkeypatch.setattr(config, "MEILISEARCH_URL",
                            "http://127.0.0.1:7700")
        monkeypatch.setattr(config, "MEILISEARCH_API_KEY",
                            "test-master-key-1234567890")
        monkeypatch.setattr(config, "MEILISEARCH_INDEX_PREFIX", "lawyerai")

    def test_live_templates_top1(self):
        meili = MeilisearchSearch()
        out = run(meili.search_templates("договор аренды квартиры",
                                         top_k=5))
        assert out, "live templates index is empty — run --full first"
        assert out[0]["slug"] == "dogovor-arendy-kvartiry-yurlico"
