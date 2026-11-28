"""Unit tests for the Meilisearch search layer (app/meili_search.py).

Everything here runs against a MOCKED Meilisearch client — no live
node is needed. The tests pin the contract the rest of the app relies
on:

- Meili chunk dicts are rag-compatible (same keys as
  ``KnowledgeBase.search`` in rag.py, text capped at 1200 chars,
  dates back in ДД.ММ.ГГГГ);
- act/article filters go into the query as Meilisearch filter strings;
- an article named in the question ("ст. 421") is compensated with
  the two-call merge from MEILI_DESIGN.md §2.3 (pinned call first,
  then the general call, deduplicated);
- an EMPTY Meilisearch result is an honest empty result, never a
  reason to fall back to RAG; fallback happens only on error /
  unavailability (see ``search_chunks_meili_or_rag``).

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
    search_chunks_meili_or_rag,
)

LONG_TEXT = "x" * 1500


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


def make_client(health="available", kb_hits=None, tpl_hits=None,
                kb_side_effect=None, tpl_side_effect=None,
                kb_count=512, tpl_count=500):
    """A mock Meili client with KB + templates indexes."""
    return FakeClient(
        health=health,
        indexes={
            "lawyerai_kb": FakeIndex(
                search_response=kb_hits, search_side_effect=kb_side_effect,
                stats=FakeStats(kb_count)),
            "lawyerai_templates": FakeIndex(
                search_response=tpl_hits,
                search_side_effect=tpl_side_effect,
                stats=FakeStats(tpl_count)),
        })


def kb_chunk(**overrides):
    chunk = {
        "id": "gk-1",
        "act": "ГК РФ",
        "article": "123",
        "part": "1",
        "edition_date": "2024-09-01",
        "text": "Текст статьи о договоре.",
        "source_url": "https://example.com/gk/123",
        "tags": ["договор"],
        "verified_at": "2026-11-28",
    }
    chunk.update(overrides)
    return chunk


class FakeKB:
    """Stand-in for KnowledgeBase: records calls, returns a sentinel."""

    def __init__(self, result=None):
        self.result = result if result is not None else [kb_chunk()]
        self.calls = []

    def search(self, query, top_k=5):
        self.calls.append((query, top_k))
        return self.result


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


# --- search_chunks -------------------------------------------------------

def test_search_chunks_returns_rag_compatible_dicts():
    client = make_client(kb_hits=[
        dict(kb_chunk(text=LONG_TEXT), _rankingScore=0.9876),
        dict(kb_chunk(id="tk-2", act="ТК РФ", article="81", tags=[]),
             _rankingScore=0.5),
    ])
    meili = MeilisearchSearch(client=client)
    out = run(meili.search_chunks("увольнение", top_k=5))
    assert len(out) == 2
    # Same keys as KnowledgeBase.search() returns, plus score.
    expected_keys = {"id", "act", "article", "part", "edition_date",
                     "text", "source_url", "tags", "verified_at", "score"}
    for chunk in out:
        assert set(chunk.keys()) == expected_keys
    # Text is capped at 1200 chars, like rag.py does.
    assert len(out[0]["text"]) == 1200
    assert out[0]["text"] == LONG_TEXT[:1200]
    # Ranking score is rounded to 3 decimals.
    assert out[0]["score"] == 0.988
    assert out[1]["score"] == 0.5
    # Dates come back in ДД.ММ.ГГГГ (stored ISO in the index).
    assert out[0]["edition_date"] == "01.09.2024"
    assert out[0]["verified_at"] == "28.11.2026"
    # Index and limit go to the KB index.
    query, kwargs = client.indexes["lawyerai_kb"].calls[0]
    assert query == "увольнение"
    assert kwargs["limit"] == 5


def test_search_chunks_custom_prefix_uses_prefixed_index():
    client = make_client()
    client.indexes["testprefix_kb"] = FakeIndex()
    meili = MeilisearchSearch(client=client, prefix="testprefix")
    run(meili.search_chunks("договор", top_k=3))
    query, kwargs = client.indexes["testprefix_kb"].calls[0]
    assert kwargs["limit"] == 3


def test_search_chunks_act_article_filters_are_filter_strings():
    client = make_client()
    meili = MeilisearchSearch(client=client)
    run(meili.search_chunks("увольнение", top_k=5, act="ТК РФ",
                            article="81"))
    _, kwargs = client.indexes["lawyerai_kb"].calls[0]
    assert kwargs["filter"] == ['act = "ТК РФ"', 'article = "81"']


def test_search_chunks_no_filters_when_none():
    client = make_client()
    meili = MeilisearchSearch(client=client)
    run(meili.search_chunks("договор"))
    _, kwargs = client.indexes["lawyerai_kb"].calls[0]
    assert kwargs["filter"] is None


def test_search_chunks_pins_article_named_in_query():
    # "ст. 421" in the question: two-call merge — the first call is
    # filtered to article 421, the second is the general search;
    # pinned hits come first, deduplicated by id.
    pinned = dict(kb_chunk(id="gk-421", article="421"), _rankingScore=0.9)
    general = dict(kb_chunk(id="gk-421", article="421"), _rankingScore=0.9)
    general2 = dict(kb_chunk(id="gk-422", article="422"), _rankingScore=0.8)

    def side_effect(query, kwargs):
        if kwargs.get("filter") and any(
                "article IN" in f for f in kwargs["filter"]):
            return FakeResults([pinned])
        return FakeResults([general, general2])

    client = make_client(kb_side_effect=side_effect)
    meili = MeilisearchSearch(client=client)
    out = run(meili.search_chunks(
        "что говорит ст. 421 о свободе договора", top_k=5))
    calls = client.indexes["lawyerai_kb"].calls
    assert len(calls) == 2
    assert calls[0][1]["filter"] == ['article IN ["421"]']
    assert calls[1][1]["filter"] is None
    assert [c["id"] for c in out] == ["gk-421", "gk-422"]


def test_search_chunks_pinned_call_falls_back_to_numbers_only():
    # Long question: the full-query pinned call returns nothing
    # (mandatory words match other documents, not the named
    # article) — the pinned call is retried with just the number.
    pinned = dict(kb_chunk(id="tk-81", act="ТК РФ", article="81"),
                  _rankingScore=1.0)

    def side_effect(query, kwargs):
        filters = kwargs.get("filter") or []
        if any("article IN" in f for f in filters):
            if query == "81":
                return FakeResults([pinned])
            return FakeResults([])
        return FakeResults([])

    client = make_client(kb_side_effect=side_effect)
    meili = MeilisearchSearch(client=client)
    out = run(meili.search_chunks(
        "по какой статье можно уволить сотрудника ст. 81", top_k=5))
    calls = client.indexes["lawyerai_kb"].calls
    assert len(calls) == 3
    assert calls[0][0] == "по какой статье можно уволить сотрудника ст. 81"
    assert calls[1][0] == "81"  # numbers-only retry, same IN filter
    assert calls[1][1]["filter"] == ['article IN ["81"]']
    assert calls[2][1]["filter"] is None  # general call
    assert [c["id"] for c in out] == ["tk-81"]


def test_search_chunks_no_second_call_without_article_mention():
    client = make_client()
    meili = MeilisearchSearch(client=client)
    run(meili.search_chunks("увольнение по инициативе работодателя",
                            top_k=5))
    assert len(client.indexes["lawyerai_kb"].calls) == 1


def test_search_chunks_no_pin_when_explicit_article_filter():
    # An explicit article= filter must not be contradicted by an
    # extra IN filter from the question text.
    client = make_client()
    meili = MeilisearchSearch(client=client)
    run(meili.search_chunks("что говорит ст. 421", top_k=5, article="81"))
    calls = client.indexes["lawyerai_kb"].calls
    assert len(calls) == 1
    assert calls[0][1]["filter"] == ['article = "81"']


def test_search_chunks_missing_source_fields_default():
    client = make_client(kb_hits=[{"id": "only-id"}])
    meili = MeilisearchSearch(client=client)
    out = run(meili.search_chunks("договор"))
    assert out == [{
        "id": "only-id", "act": "", "article": "", "part": "",
        "edition_date": "", "text": "", "source_url": "",
        "tags": [], "verified_at": "", "score": 0.0,
    }]


def test_search_chunks_unavailable_returns_empty_without_query():
    client = make_client(health="unavailable")
    meili = MeilisearchSearch(client=client)
    assert run(meili.search_chunks("договор")) == []
    assert client.indexes["lawyerai_kb"].calls == []


def test_search_chunks_query_error_raises_for_caller_fallback():
    client = make_client(kb_side_effect=RuntimeError("boom"))
    meili = MeilisearchSearch(client=client)
    with pytest.raises(RuntimeError):
        run(meili.search_chunks("договор"))


def test_search_chunks_empty_query_returns_empty_without_calling():
    client = make_client()
    meili = MeilisearchSearch(client=client)
    assert run(meili.search_chunks("   ")) == []
    assert client.indexes["lawyerai_kb"].calls == []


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
                  {"title": "Договор купли-продажи"}],
        kb_hits=[{"act": "ГК РФ", "article": "123"},
                 {"act": "ГК РФ", "article": "123"}])
    meili = MeilisearchSearch(client=client)
    out = run(meili.suggest("договор", size=5))
    assert out == ["Договор аренды", "Договор купли-продажи",
                   "ГК РФ — ст. 123"]


def test_suggest_kb_hit_without_article_returns_act_only():
    client = make_client(tpl_hits=[],
                         kb_hits=[{"act": "ТК РФ", "article": ""}])
    meili = MeilisearchSearch(client=client)
    assert run(meili.suggest("трудовой", size=5)) == ["ТК РФ"]


def test_suggest_searches_title_and_kb_text_only():
    client = make_client()
    meili = MeilisearchSearch(client=client)
    run(meili.suggest("договор", size=5))
    _, tpl_kwargs = client.indexes["lawyerai_templates"].calls[0]
    assert tpl_kwargs["attributes_to_search_on"] == ["title"]
    _, kb_kwargs = client.indexes["lawyerai_kb"].calls[0]
    assert kb_kwargs["attributes_to_search_on"] == ["text", "act"]


def test_suggest_never_raises_when_node_errors():
    client = make_client(tpl_side_effect=RuntimeError("down"),
                         kb_side_effect=RuntimeError("down"))
    meili = MeilisearchSearch(client=client)
    assert run(meili.suggest("договор")) == []


def test_suggest_empty_query_returns_empty_without_calling():
    client = make_client()
    meili = MeilisearchSearch(client=client)
    assert run(meili.suggest("   ")) == []
    assert run(meili.suggest("")) == []
    assert client.indexes["lawyerai_templates"].calls == []
    assert client.indexes["lawyerai_kb"].calls == []


def test_suggest_unavailable_returns_empty():
    client = make_client(health="unavailable")
    meili = MeilisearchSearch(client=client)
    assert run(meili.suggest("договор")) == []


# --- health --------------------------------------------------------------

def test_health_reports_counts():
    client = make_client(kb_count=512, tpl_count=500)
    meili = MeilisearchSearch(client=client)
    assert run(meili.health()) == {
        "enabled": meili_search.meili_enabled(),
        "available": True,
        "indices": {"kb": 512, "templates": 500},
    }


def test_health_unavailable_reports_none_counts():
    client = make_client(health="unavailable")
    meili = MeilisearchSearch(client=client)
    health = run(meili.health())
    assert health["available"] is False
    assert health["indices"] == {"kb": None, "templates": None}


def test_health_stats_error_reports_none_for_that_index():
    client = make_client()
    client.indexes["lawyerai_kb"]._stats = RuntimeError("no index")
    meili = MeilisearchSearch(client=client)
    assert run(meili.health())["indices"] == {"kb": None, "templates": 500}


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


# --- search_chunks_meili_or_rag ------------------------------------------

def test_meili_or_rag_disabled_uses_kb(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: False)
    kb = FakeKB()
    chunks, source = search_chunks_meili_or_rag("увольнение", 5, kb)
    assert source == "rag"
    assert chunks == kb.result
    assert kb.calls == [("увольнение", 5)]


def test_meili_or_rag_unavailable_node_falls_back_to_rag(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: True)
    monkeypatch.setattr(meili_search, "get_meili_client",
                        lambda: make_client(health="unavailable"))
    kb = FakeKB()
    chunks, source = search_chunks_meili_or_rag("увольнение", 5, kb)
    assert source == "rag"
    assert chunks == kb.result


def test_meili_or_rag_empty_meili_result_is_honest_no_fallback(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: True)
    monkeypatch.setattr(meili_search, "get_meili_client",
                        lambda: make_client())
    kb = FakeKB()
    chunks, source = search_chunks_meili_or_rag("абракадабра-несуществующее",
                                                5, kb)
    assert (chunks, source) == ([], "meilisearch")
    assert kb.calls == []  # no fallback on zero hits


def test_meili_or_rag_exception_falls_back_to_rag(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: True)
    monkeypatch.setattr(
        meili_search, "get_meili_client",
        lambda: make_client(kb_side_effect=RuntimeError("boom")))
    kb = FakeKB()
    chunks, source = search_chunks_meili_or_rag("увольнение", 5, kb)
    assert source == "rag"
    assert chunks == kb.result


def test_meili_or_rag_live_mock_client_returns_meilisearch(monkeypatch):
    monkeypatch.setattr(meili_search, "meili_enabled", lambda: True)
    monkeypatch.setattr(
        meili_search, "get_meili_client",
        lambda: make_client(kb_hits=[dict(kb_chunk(), _rankingScore=0.9)]))
    kb = FakeKB()
    chunks, source = search_chunks_meili_or_rag("договор", 5, kb)
    assert source == "meilisearch"
    assert chunks[0]["id"] == "gk-1"
    assert chunks[0]["score"] == 0.9
    assert kb.calls == []  # KB never consulted when Meili answers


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
# test master key and the indexes are loaded (--full). The migration
# run starts the binary itself before pytest; in CI it skips.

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
        # Indexes must be loaded (--full); otherwise the live tests
        # fail on index_not_found instead of testing search.
        import urllib.request
        req = urllib.request.Request(
            "http://127.0.0.1:7700/indexes/lawyerai_kb",
            headers={"Authorization": "Bearer test-master-key-1234567890"})
        try:
            urllib.request.urlopen(req, timeout=2)
        except Exception:
            pytest.skip("lawyerai_kb not indexed — run --full first")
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

    def test_live_chunks_article_81_first(self):
        meili = MeilisearchSearch()
        out = run(meili.search_chunks(
            "по какой статье можно уволить сотрудника ст. 81", top_k=5))
        assert out, "live KB index is empty — run --full first"
        assert out[0]["article"] == "81"
