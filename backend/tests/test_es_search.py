"""Unit tests for the Elasticsearch search layer (app/es_search.py).

Everything here runs against a MOCKED Elasticsearch client — no live
node is needed (and none exists in the sandbox). The tests pin the
contract the rest of the app relies on:

- ES chunk dicts are rag-compatible (same keys as
  ``KnowledgeBase.search`` in rag.py, text capped at 1200 chars);
- act/article filters go into the query as term filters;
- an EMPTY Elasticsearch result is an honest empty result, never a
  reason to fall back to RAG; fallback happens only on error /
  unavailability (see ``search_chunks_es_or_rag``).
"""
import pytest

from app import es_search
from app.es_search import (
    ElasticsearchSearch,
    get_es_client,
    search_chunks_es_or_rag,
)

LONG_TEXT = "x" * 1500


@pytest.fixture(autouse=True)
def _reset_es_client_singleton():
    """get_es_client() caches its result module-wide; reset per test."""
    es_search._es_client = None
    es_search._es_client_tried = False
    yield
    es_search._es_client = None
    es_search._es_client_tried = False


def make_client(ping=True, search_response=None, search_side_effect=None,
                count=0):
    """A mock ES client: ping() + search() + count()."""
    from unittest.mock import MagicMock

    client = MagicMock()
    if isinstance(ping, Exception):
        client.ping.side_effect = ping
    else:
        client.ping.return_value = ping
    if search_side_effect is not None:
        client.search.side_effect = search_side_effect
    else:
        client.search.return_value = search_response or {"hits": {"hits": []}}
    client.count.return_value = {"count": count}
    return client


def es_hits(*sources_with_scores):
    """Build an ES search response from (source_dict, score) pairs."""
    return {"hits": {"hits": [
        {"_source": src, "_score": score}
        for src, score in sources_with_scores
    ]}}


def kb_chunk(**overrides):
    chunk = {
        "id": "gk-1",
        "act": "ГК РФ",
        "article": "123",
        "part": "1",
        "edition_date": "01.09.2024",
        "text": "Текст статьи о договоре.",
        "source_url": "https://example.com/gk/123",
        "tags": ["договор"],
        "verified_at": "01.09.2024",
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


# --- ElasticsearchSearch: availability --------------------------------

def test_available_when_ping_ok():
    es = ElasticsearchSearch(client=make_client(ping=True))
    assert es.available is True


def test_unavailable_when_ping_false():
    es = ElasticsearchSearch(client=make_client(ping=False))
    assert es.available is False


def test_unavailable_when_ping_raises():
    es = ElasticsearchSearch(client=make_client(ping=RuntimeError("down")))
    assert es.available is False


# --- search_chunks -----------------------------------------------------

def test_search_chunks_returns_rag_compatible_dicts():
    client = make_client(search_response=es_hits(
        (kb_chunk(text=LONG_TEXT), 4.5678),
        (kb_chunk(id="tk-2", act="ТК РФ", article="81", tags=[]), 1.234),
    ))
    es = ElasticsearchSearch(client=client)
    out = es.search_chunks("увольнение", top_k=5)
    assert len(out) == 2
    # Same keys as KnowledgeBase.search() returns, plus score.
    expected_keys = {"id", "act", "article", "part", "edition_date",
                     "text", "source_url", "tags", "verified_at", "score"}
    for chunk in out:
        assert set(chunk.keys()) == expected_keys
    # Text is capped at 1200 chars, like rag.py does.
    assert len(out[0]["text"]) == 1200
    assert out[0]["text"] == LONG_TEXT[:1200]
    # Score is rounded to 3 decimals.
    assert out[0]["score"] == 4.568
    assert out[1]["score"] == 1.234
    # Index and size go to the KB index.
    _, kwargs = client.search.call_args
    assert kwargs["index"] == "lawyerai_kb"
    assert kwargs["size"] == 5


def test_search_chunks_custom_prefix_uses_prefixed_index():
    client = make_client()
    es = ElasticsearchSearch(client=client, prefix="testprefix")
    es.search_chunks("договор", top_k=3)
    _, kwargs = client.search.call_args
    assert kwargs["index"] == "testprefix_kb"
    assert kwargs["size"] == 3


def test_search_chunks_act_article_filters_are_terms():
    client = make_client()
    es = ElasticsearchSearch(client=client)
    es.search_chunks("увольнение", top_k=5, act="ТК РФ", article="81")
    _, kwargs = client.search.call_args
    query = kwargs["query"]
    filters = query["bool"]["filter"]
    assert {"term": {"act.keyword": "ТК РФ"}} in filters
    assert {"term": {"article": "81"}} in filters
    # Filters must target the keyword multi-field, never analysed text.
    assert not any("act" in f.get("term", {})
                   and "act.keyword" not in f["term"] for f in filters)


def test_search_chunks_no_filters_when_none():
    client = make_client()
    es = ElasticsearchSearch(client=client)
    es.search_chunks("договор")
    _, kwargs = client.search.call_args
    assert kwargs["query"]["bool"]["filter"] == []


def test_search_chunks_boosts_article_named_in_query():
    # "ст. 421" в вопросе — буст term по article (как _apply_boosts
    # в rag.py): только буст, без фильтрации (minimum_should_match нет).
    client = make_client()
    es = ElasticsearchSearch(client=client)
    es.search_chunks("что говорит ст. 421 о свободе договора", top_k=5)
    _, kwargs = client.search.call_args
    should = kwargs["query"]["bool"].get("should", [])
    assert {"term": {"article": {"value": "421", "boost": 8}}} in should
    assert "minimum_should_match" not in kwargs["query"]["bool"]


def test_search_chunks_no_article_boost_without_article_mention():
    client = make_client()
    es = ElasticsearchSearch(client=client)
    es.search_chunks("увольнение по инициативе работодателя", top_k=5)
    _, kwargs = client.search.call_args
    assert "should" not in kwargs["query"]["bool"]


def test_search_chunks_missing_source_fields_default():
    client = make_client(search_response=es_hits(({"id": "only-id"}, None),))
    es = ElasticsearchSearch(client=client)
    out = es.search_chunks("договор")
    assert out == [{
        "id": "only-id", "act": "", "article": "", "part": "",
        "edition_date": "", "text": "", "source_url": "",
        "tags": [], "verified_at": "", "score": 0.0,
    }]


def test_search_chunks_unavailable_returns_empty_without_query():
    client = make_client(ping=False)
    es = ElasticsearchSearch(client=client)
    assert es.search_chunks("договор") == []
    client.search.assert_not_called()


def test_search_chunks_query_error_raises_for_caller_fallback():
    client = make_client(search_side_effect=RuntimeError("boom"))
    es = ElasticsearchSearch(client=client)
    with pytest.raises(RuntimeError):
        es.search_chunks("договор")


# --- search_templates --------------------------------------------------

def test_search_templates_returns_light_dicts():
    client = make_client(search_response=es_hits(
        ({"slug": "dogovor-arendy", "title": "Договор аренды",
          "category": "недвижимость",
          "description": "Аренда квартиры"}, 3.21),
        ({"slug": "isk", "title": "Исковое заявление",
          "category": "суд", "description": "Иск в суд"}, 1.0),
    ))
    es = ElasticsearchSearch(client=client)
    out = es.search_templates("аренда", top_k=10)
    assert out == [
        {"slug": "dogovor-arendy", "title": "Договор аренды",
         "category": "недвижимость", "description": "Аренда квартиры",
         "score": 3.21},
        {"slug": "isk", "title": "Исковое заявление", "category": "суд",
         "description": "Иск в суд", "score": 1.0},
    ]
    _, kwargs = client.search.call_args
    assert kwargs["index"] == "lawyerai_templates"


def test_search_templates_category_filter_is_term():
    client = make_client()
    es = ElasticsearchSearch(client=client)
    es.search_templates("договор", category="недвижимость")
    _, kwargs = client.search.call_args
    assert {"term": {"category": "недвижимость"}} in \
        kwargs["query"]["bool"]["filter"]


def test_search_templates_unavailable_returns_empty():
    client = make_client(ping=False)
    es = ElasticsearchSearch(client=client)
    assert es.search_templates("договор") == []


# --- suggest -----------------------------------------------------------

def test_suggest_dedupes_case_insensitively():
    client = make_client()
    client.search.side_effect = [
        es_hits(({"title": "Договор аренды"}, 2.0),
                ({"title": "договор аренды"}, 1.5),
                ({"title": "Договор купли-продажи"}, 1.0)),
        es_hits(({"act": "ГК РФ", "article": "123"}, 1.0),
                ({"act": "ГК РФ", "article": "123"}, 0.9)),
    ]
    es = ElasticsearchSearch(client=client)
    out = es.suggest("договор", size=5)
    assert out == ["Договор аренды", "Договор купли-продажи",
                   "ГК РФ — ст. 123"]


def test_suggest_kb_hit_without_article_returns_act_only():
    client = make_client()
    client.search.side_effect = [
        es_hits(),
        es_hits(({"act": "ТК РФ", "article": ""}, 1.0),),
    ]
    es = ElasticsearchSearch(client=client)
    assert es.suggest("трудовой", size=5) == ["ТК РФ"]


def test_suggest_never_raises_when_node_errors():
    client = make_client(search_side_effect=RuntimeError("down"))
    es = ElasticsearchSearch(client=client)
    assert es.suggest("договор") == []


def test_suggest_empty_query_returns_empty_without_calling():
    client = make_client()
    es = ElasticsearchSearch(client=client)
    assert es.suggest("   ") == []
    assert es.suggest("") == []
    client.search.assert_not_called()


def test_suggest_unavailable_returns_empty():
    client = make_client(ping=False)
    es = ElasticsearchSearch(client=client)
    assert es.suggest("договор") == []


# --- health ------------------------------------------------------------

def test_health_reports_counts():
    client = make_client()
    client.count.side_effect = [{"count": 512}, {"count": 203}]
    es = ElasticsearchSearch(client=client)
    assert es.health() == {
        "enabled": es_search.es_enabled(),
        "available": True,
        "indices": {"kb": 512, "templates": 203},
    }
    called_indexes = [c.kwargs["index"] for c in client.count.call_args_list]
    assert called_indexes == ["lawyerai_kb", "lawyerai_templates"]


def test_health_unavailable_reports_none_counts():
    client = make_client(ping=False)
    es = ElasticsearchSearch(client=client)
    health = es.health()
    assert health["available"] is False
    assert health["indices"] == {"kb": None, "templates": None}


def test_health_count_error_reports_none_for_that_index():
    client = make_client()
    client.count.side_effect = [RuntimeError("no index"), {"count": 203}]
    es = ElasticsearchSearch(client=client)
    assert es.health()["indices"] == {"kb": None, "templates": 203}


# --- get_es_client ------------------------------------------------------

def test_get_es_client_none_when_disabled(monkeypatch):
    monkeypatch.setattr(es_search, "es_enabled", lambda: False)
    assert get_es_client() is None


def test_get_es_client_none_when_library_missing(monkeypatch):
    monkeypatch.setattr(es_search, "es_enabled", lambda: True)
    monkeypatch.setattr(es_search, "Elasticsearch", None)
    assert get_es_client() is None


def test_get_es_client_none_when_constructor_raises(monkeypatch):
    from unittest.mock import MagicMock

    monkeypatch.setattr(es_search, "es_enabled", lambda: True)
    factory = MagicMock(side_effect=RuntimeError("bad url"))
    monkeypatch.setattr(es_search, "Elasticsearch", factory)
    assert get_es_client() is None


def test_get_es_client_returns_singleton_when_enabled(monkeypatch):
    from unittest.mock import MagicMock

    monkeypatch.setattr(es_search, "es_enabled", lambda: True)
    sentinel = MagicMock()
    factory = MagicMock(return_value=sentinel)
    monkeypatch.setattr(es_search, "Elasticsearch", factory)
    assert get_es_client() is sentinel
    assert get_es_client() is sentinel  # cached, factory called once
    assert factory.call_count == 1


# --- es_enabled ---------------------------------------------------------

def test_es_enabled_needs_flag_and_url(monkeypatch):
    from app import config

    monkeypatch.setattr(config, "ELASTICSEARCH_ENABLED", True)
    monkeypatch.setattr(config, "ELASTICSEARCH_URL", "http://localhost:9200")
    assert es_search.es_enabled() is True
    monkeypatch.setattr(config, "ELASTICSEARCH_URL", "")
    assert es_search.es_enabled() is False
    monkeypatch.setattr(config, "ELASTICSEARCH_URL", "http://localhost:9200")
    monkeypatch.setattr(config, "ELASTICSEARCH_ENABLED", False)
    assert es_search.es_enabled() is False


# --- search_chunks_es_or_rag -------------------------------------------

def test_es_or_rag_disabled_uses_kb(monkeypatch):
    monkeypatch.setattr(es_search, "es_enabled", lambda: False)
    kb = FakeKB()
    chunks, source = search_chunks_es_or_rag("увольнение", 5, kb)
    assert source == "rag"
    assert chunks == kb.result
    assert kb.calls == [("увольнение", 5)]


def test_es_or_rag_unavailable_node_falls_back_to_rag(monkeypatch):
    monkeypatch.setattr(es_search, "es_enabled", lambda: True)
    monkeypatch.setattr(es_search, "get_es_client",
                        lambda: make_client(ping=False))
    kb = FakeKB()
    chunks, source = search_chunks_es_or_rag("увольнение", 5, kb)
    assert source == "rag"
    assert chunks == kb.result


def test_es_or_rag_empty_es_result_is_honest_no_fallback(monkeypatch):
    monkeypatch.setattr(es_search, "es_enabled", lambda: True)
    monkeypatch.setattr(es_search, "get_es_client",
                        lambda: make_client(ping=True))
    kb = FakeKB()
    chunks, source = search_chunks_es_or_rag("абракадабра-несуществующее",
                                             5, kb)
    assert (chunks, source) == ([], "elasticsearch")
    assert kb.calls == []  # no fallback on zero hits


def test_es_or_rag_es_exception_falls_back_to_rag(monkeypatch):
    monkeypatch.setattr(es_search, "es_enabled", lambda: True)
    monkeypatch.setattr(
        es_search, "get_es_client",
        lambda: make_client(search_side_effect=RuntimeError("boom")))
    kb = FakeKB()
    chunks, source = search_chunks_es_or_rag("увольнение", 5, kb)
    assert source == "rag"
    assert chunks == kb.result


def test_es_or_rag_live_mock_client_returns_elasticsearch(monkeypatch):
    monkeypatch.setattr(es_search, "es_enabled", lambda: True)
    monkeypatch.setattr(
        es_search, "get_es_client",
        lambda: make_client(search_response=es_hits(
            (kb_chunk(), 2.5),)))
    kb = FakeKB()
    chunks, source = search_chunks_es_or_rag("договор", 5, kb)
    assert source == "elasticsearch"
    assert chunks[0]["id"] == "gk-1"
    assert chunks[0]["score"] == 2.5
    assert kb.calls == []  # KB never consulted when ES answers


# --- /lawyer/search response still carries search_backend --------------

def test_search_endpoint_reports_rag_backend_when_es_disabled(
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
# Elasticsearch serves template/document search only; the lawyer chat
# retrieves from the local hybrid KnowledgeBase, which scores higher
# on the legal benchmark (recall@5 0.969 vs plain ES BM25 0.612).
# Guard: the chat router must not reference the ES helper at all,
# so enabling ES can never silently change chat answers.

def test_chat_router_does_not_use_elasticsearch():
    import pathlib
    src = pathlib.Path(__file__).resolve().parent.parent.joinpath(
        "app", "routers", "chats.py").read_text(encoding="utf-8")
    assert "es_search" not in src
    assert "search_chunks_es_or_rag" not in src

