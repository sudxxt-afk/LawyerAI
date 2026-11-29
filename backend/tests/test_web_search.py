"""Real web search: DuckDuckGo provider, whitelist, ranking, cache,
ConsultantPlus site search, and honest mock-mode answers.

NO real network in this file: every HTTP call is injected (http_get) or
monkeypatched (fetcher.fetch_url, WebSearchProvider legs). Live network
is covered by backend/scripts/smoke_web_search.py instead.
"""
import json

from app.search import (
    DuckDuckGoSearchProvider,
    WebSearchProvider,
    _consultant_search_links,
    _parse_ddg_html,
    get_provider,
    get_search_settings,
    resolve_conflicts,
)

# ---------------------------------------------------------------------------
# Fixture: SYNTHETIC DuckDuckGo HTML (hand-built to the documented
# result__a / result__snippet structure — DuckDuckGo itself is bot-blocked
# from this sandbox, so no real DDG page could be saved here).
# ---------------------------------------------------------------------------
DDG_FIXTURE = """
<html><body><div class="results">
<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fpravo.gov.ru%2Fproxy%2Fips%2F%3Fdocbody%3D%26nd%3D102091277&amp;rut=1">Жилищный кодекс РФ — pravo.gov.ru</a>
<a class="result__snippet" href="https://pravo.gov.ru/">Статья 155: плата за жилое помещение вносится до 15 числа месяца</a>
<a class="result__a" href="https://wwwconsultant.ru/evil">КонсультантПлюс — подделка</a>
<a class="result__snippet" href="https://wwwconsultant.ru/">чужой домен, не должен пройти</a>
<a class="result__a" href="https://www.consultant.ru/document/cons_doc_LAW_51057/">ЖК РФ — consultant.ru</a>
<a class="result__snippet" href="https://www.consultant.ru/">Жилищный кодекс, статья 155</a>
<a class="result__a" href="https://sudact.ru/law/zhk-rf/">ЖК РФ — sudact.ru</a>
<a class="result__snippet" href="https://sudact.ru/">агрегатор судебной практики</a>
<a class="result__a" href="https://example.com/law">Случайный сайт</a>
<a class="result__snippet" href="https://example.com/">не в whitelist</a>
<a class="result__a" href="https://dzen.ru/article">Дзен — чёрный список</a>
<a class="result__snippet" href="https://dzen.ru/">агрегатор из blacklist</a>
</div></body></html>
"""

CHALLENGE_FIXTURE = """
<html><body><div class="anomaly-modal">
<img src="../assets/anomaly/images/challenge/abc.jpg">
<p>Please prove you are human</p></div></body></html>
"""


class FakeResp:
    def __init__(self, status_code=200, text="", headers=None):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}


def _ddg_getter(text=DDG_FIXTURE, status=200):
    calls = {"n": 0}

    def http_get(url, headers, timeout):
        calls["n"] += 1
        assert "html.duckduckgo.com" in url
        assert "q=" in url
        return FakeResp(status, text)

    http_get.calls = calls
    return http_get


def test_ddg_parser_unwraps_uddg_and_extracts_snippets():
    parsed = _parse_ddg_html(DDG_FIXTURE)
    assert len(parsed) == 6
    first = parsed[0]
    assert first["url"] == ("https://pravo.gov.ru/proxy/ips/"
                            "?docbody=&nd=102091277")
    assert "155" in first["snippet"]
    assert "до 15" in first["snippet"]


def test_ddg_provider_filters_whitelist(monkeypatch):
    monkeypatch.setattr("app.search.consultant_open_now", lambda now=None: True)
    provider = DuckDuckGoSearchProvider(http_get=_ddg_getter())
    results = provider.search("ЖК ст 155 оплата")
    urls = [r["url"] for r in results]
    assert any("pravo.gov.ru" in u for u in urls)
    assert any("consultant.ru" in u for u in urls)
    assert any("sudact.ru" in u for u in urls)
    # lookalike domain, off-whitelist site and blacklist: all dropped
    assert not any("wwwconsultant.ru" in u for u in urls)
    assert not any("example.com" in u for u in urls)
    assert not any("dzen.ru" in u for u in urls)
    assert provider.last_status == "ok"


def test_ddg_provider_ranks_p0_above_p3(monkeypatch):
    monkeypatch.setattr("app.search.consultant_open_now", lambda now=None: True)
    provider = DuckDuckGoSearchProvider(http_get=_ddg_getter())
    results = provider.search("ЖК ст 155")
    prios = [r["priority"] for r in results]
    assert prios == sorted(prios)
    assert results[0]["priority"] == 0  # pravo.gov.ru first
    assert results[-1]["priority"] == 3  # consultant.ru last


def test_ddg_provider_marks_sudact_aggregator(monkeypatch):
    monkeypatch.setattr("app.search.consultant_open_now", lambda now=None: True)
    provider = DuckDuckGoSearchProvider(http_get=_ddg_getter())
    results = provider.search("ЖК ст 155")
    sudact = [r for r in results if "sudact.ru" in r["url"]]
    assert sudact and sudact[0]["aggregator"] is True
    assert sudact[0]["needs_primary_verification"] is True


def test_ddg_provider_skips_consultant_outside_hours(monkeypatch):
    monkeypatch.setattr("app.search.consultant_open_now", lambda now=None: False)
    provider = DuckDuckGoSearchProvider(http_get=_ddg_getter())
    results = provider.search("ЖК ст 155")
    assert not any("consultant.ru" in r["url"] for r in results)
    assert any("pravo.gov.ru" in r["url"] for r in results)


def test_ddg_challenge_page_returns_nothing():
    provider = DuckDuckGoSearchProvider(
        http_get=_ddg_getter(text=CHALLENGE_FIXTURE, status=202))
    assert provider.search("ЖК ст 155") == []
    assert provider.last_status == "challenge"


def test_ddg_429_retries_once_and_succeeds(monkeypatch):
    monkeypatch.setattr("app.search._time.sleep", lambda s: None)
    calls = {"n": 0}

    def http_get(url, headers, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResp(429, "", {"Retry-After": "1"})
        return FakeResp(200, DDG_FIXTURE)

    monkeypatch.setattr("app.search.consultant_open_now", lambda now=None: True)
    provider = DuckDuckGoSearchProvider(http_get=http_get)
    results = provider.search("ЖК ст 155")
    assert calls["n"] == 2
    assert results and provider.last_status == "ok"


def test_ddg_network_error_returns_empty():
    def http_get(url, headers, timeout):
        raise ConnectionError("no network")

    provider = DuckDuckGoSearchProvider(http_get=http_get)
    assert provider.search("ЖК ст 155") == []
    assert provider.last_status == "error"


def test_get_provider_names():
    assert get_provider("real").name == "real"
    assert get_provider("duckduckgo").name == "duckduckgo"
    assert get_provider("web").name == "web"
    # "mock" is no longer a production provider — it raises, and the
    # test-only provider lives in tests/mock_search_provider.py.
    import pytest
    from tests.mock_search_provider import MockSearchProvider

    with pytest.raises(RuntimeError):
        get_provider("mock")
    assert MockSearchProvider().name == "mock"


def test_resolve_conflicts_p0_beats_p3():
    results = resolve_conflicts([
        {"act": "Жилищный кодекс РФ", "article": "155", "priority": 3,
         "url": "https://www.consultant.ru/x"},
        {"act": "Жилищный кодекс РФ", "article": "155", "priority": 0,
         "url": "https://pravo.gov.ru/x"},
    ])
    assert len(results) == 1
    assert "pravo.gov.ru" in results[0]["url"]


def test_resolve_conflicts_collapses_act_synonyms_v68():
    # V-68: same article under different act spellings is one result.
    results = resolve_conflicts([
        {"act": "Трудовой кодекс Российской Федерации", "article": "81",
         "priority": 3, "url": "https://www.consultant.ru/x"},
        {"act": "Трудовой кодекс РФ", "article": "81", "priority": 0,
         "url": "https://pravo.gov.ru/x"},
    ])
    assert len(results) == 1
    assert "pravo.gov.ru" in results[0]["url"]
    results = resolve_conflicts([
        {"act": "Закон РФ «О защите прав потребителей»", "article": "25",
         "priority": 3, "url": "https://www.consultant.ru/x"},
        {"act": "О защите прав потребителей", "article": "25", "priority": 0,
         "url": "https://pravo.gov.ru/x"},
    ])
    assert len(results) == 1
    assert "pravo.gov.ru" in results[0]["url"]


def test_search_settings_defaults_and_db_override():
    assert get_search_settings(None)["web_search_enabled"] is True
    assert get_search_settings(None)["provider"] == "duckduckgo"
    assert get_search_settings(None)["timeout_seconds"] == 12


class _FakeArticles:
    def __init__(self, results):
        self.results = results
        self.calls = 0

    def search(self, query, domains=None, limit=10):
        self.calls += 1
        return list(self.results)


class _FakeDDG:
    def __init__(self, results):
        self.results = results
        self.calls = 0
        self.last_status = "ok"

    def search(self, query, domains=None, limit=10):
        self.calls += 1
        return list(self.results)


def test_web_provider_caches_second_call(monkeypatch):
    monkeypatch.setattr("app.search.consultant_open_now", lambda now=None: True)
    ddg_results = [{
        "title": "ЖК РФ", "act": "", "article": "", "part": "",
        "snippet": "до 15 числа", "url": "https://pravo.gov.ru/x",
        "source": "pravo.gov.ru", "date": "", "priority": 0,
        "aggregator": False, "needs_primary_verification": False}]
    ddg = _FakeDDG(ddg_results)
    articles = _FakeArticles([])
    provider = WebSearchProvider(ddg=ddg, articles=articles)
    first, meta1 = provider.search_with_meta("жк ст 155 оплата")
    assert len(first) == 1 and meta1["cached"] is False
    assert meta1["provider"] == "duckduckgo"
    second, meta2 = provider.search_with_meta("ЖК  ст   155  ОПЛАТА")
    assert len(second) == 1 and meta2["cached"] is True
    assert ddg.calls == 1 and articles.calls == 1  # no second network round


def test_web_provider_merges_and_ranks(monkeypatch):
    monkeypatch.setattr("app.search.consultant_open_now", lambda now=None: True)
    ddg = _FakeDDG([{
        "title": "ЖК", "act": "", "article": "", "part": "",
        "snippet": "s", "url": "https://www.consultant.ru/doc",
        "source": "consultant.ru", "date": "", "priority": 3,
        "aggregator": False, "needs_primary_verification": False}])
    articles = _FakeArticles([{
        "title": "ЖК — ст. 155", "act": "Жилищный кодекс РФ",
        "article": "155", "part": "", "snippet": "до 15 числа",
        "url": "https://pravo.gov.ru/doc", "source": "pravo.gov.ru",
        "date": "04.08.2026", "priority": 0,
        "needs_primary_verification": False}])
    provider = WebSearchProvider(ddg=ddg, articles=articles)
    results, meta = provider.search_with_meta("жк ст 155")
    assert len(results) == 2
    assert "pravo.gov.ru" in results[0]["url"]  # P0 first
    assert meta["results_count"] == 2
    assert meta["engines"]["duckduckgo"]["results"] == 1
    assert meta["engines"]["articles"]["results"] == 1


def test_consultant_site_search_parses_links():
    html_text = ('<a href="/document/cons_doc_LAW_527341/">1 "Жилищный кодекс '
                 'Российской Федерации" от 29.12.2004 N 188-ФЗ</a>'
                 '<a href="/document/cons_doc_LAW_48666/">2 Документ утратил '
                 'силу "Жилищный кодекс РСФСР"</a>')
    links = _consultant_search_links(html_text)
    assert links[0][0] == "https://www.consultant.ru/document/cons_doc_LAW_527341/"
    assert "Жилищный кодекс" in links[0][1]


def test_article_lookup_via_consultant_site_search(monkeypatch):
    import app.fetcher as fetcher

    toc = ('<a href="/document/cons_doc_LAW_51057/4b915eab001a797267f9e18ef420f11e94aeaf2c/">'
           'Статья 155. Внесение платы за жилое помещение</a>')
    article = ('<title>Статья 155. Внесение платы</title>'
               '<p>Статья 155. Внесение платы за жилое помещение и коммунальные '
               'услуги (ред. от 04.08.2026)</p>'
               '<p>1. Плата за жилое помещение и коммунальные услуги вносится '
               'ежемесячно до десятого числа месяца, следующего за истекшим '
               'месяцем, если иной срок не установлен договором управления '
               'многоквартирным домом.</p>'
               '<p>С 1 марта 2026 года плата вносится до 15 числа месяца.</p>'
               '<p>' + 'Текст статьи. ' * 20 + '</p>')
    search_page = ('<a href="/document/cons_doc_LAW_527341/">1 "Жилищный кодекс '
                   'Российской Федерации" от 29.12.2004 N 188-ФЗ</a>')

    def fake_fetch(url, timeout=10):
        if "consultant.ru/search" in url:
            return search_page
        if "LAW_527341" in url:
            return toc
        if "4b915eab" in url:
            return article
        raise ValueError("not mocked: " + url)

    monkeypatch.setattr(fetcher, "fetch_url", fake_fetch)
    monkeypatch.setattr("app.search.consultant_open_now", lambda now=None: True)
    provider = get_provider()  # real = article lookup
    results = provider.search("ЖК РФ ст. 155 оплата коммунальных услуг", limit=5)
    assert len(results) == 1
    assert results[0]["article"] == "155"
    assert "15 числа" in results[0]["snippet"]


# ---------------------------------------------------------------------------
# Lawyer chat: honest web_search meta, no fake web sources in mock mode.
# ---------------------------------------------------------------------------
def _set_admin_search(db, **overrides):
    from app.models import Setting
    cfg = {"web_search_enabled": True, "provider": "duckduckgo",
           "timeout_seconds": 12, "max_sources": 5,
           "consultant_enabled": True, "garant_enabled": True}
    cfg.update(overrides)
    row = db.get(Setting, "admin")
    if row:
        row.value_json = json.dumps({"search": cfg}, ensure_ascii=False)
    else:
        db.add(Setting(key="admin", value_json=json.dumps(
            {"search": cfg}, ensure_ascii=False)))
    db.commit()


def test_lawyer_answer_disabled_search_is_honest():
    from app.db import SessionLocal
    from app.rag import get_kb
    from app.routers.chats import _lawyer_answer

    db = SessionLocal()
    try:
        _set_admin_search(db, web_search_enabled=False)
        user = type("U", (), {"id": 1, "tariff": "pro"})()
        answer, sources, _usage, _cost, meta, _retrieval = _lawyer_answer(  # M-C4: 6-tuple now, retrieval flag added
            "ЖК ст 155 до какого числа платить", get_kb(), user, "deep", db=db)
        assert meta["enabled"] is False
        assert meta["used"] is False
        assert "веб-поиск выключен" in answer
        # no web sources invented: every source comes from the KB, i.e.
        # has a real act (web link results have act == "")
        assert all(s.get("act") for s in sources)
    finally:
        db.close()


def test_lawyer_answer_failed_search_is_honest(monkeypatch):
    from app.db import SessionLocal
    from app.rag import get_kb
    from app.routers.chats import _lawyer_answer

    db = SessionLocal()
    try:
        _set_admin_search(db, web_search_enabled=True)

        def _dead_search(self, query, domains=None, limit=10):
            return [], {"enabled": True, "used": False,
                        "provider": "duckduckgo", "results_count": 0,
                        "reason": "unavailable (duckduckgo: challenge, "
                                  "articles: error)",
                        "engines": {"duckduckgo": {"status": "challenge",
                                                   "results": 0},
                                    "articles": {"status": "error",
                                                 "results": 0}}}

        monkeypatch.setattr(
            "app.search.WebSearchProvider.search_with_meta", _dead_search)
        user = type("U", (), {"id": 1, "tariff": "pro"})()
        answer, sources, _usage, _cost, meta, _retrieval = _lawyer_answer(  # M-C4: 6-tuple now, retrieval flag added
            "ЖК ст 155 до какого числа платить", get_kb(), user, "deep", db=db)
        assert meta["used"] is False
        assert "веб-поиск недоступен" in answer
        assert "только по локальной базе знаний" in answer
    finally:
        db.close()


def test_lawyer_answer_uses_web_results(monkeypatch):
    from app.db import SessionLocal
    from app.rag import get_kb
    from app.routers.chats import _lawyer_answer

    db = SessionLocal()
    try:
        _set_admin_search(db, web_search_enabled=True)

        def _live_search(self, query, domains=None, limit=10):
            # ЖК ст. 156 is NOT in the local KB (only 30/153/155 are),
            # so the web chunk must survive the dedupe and land in sources.
            results = [{
                "title": "ЖК РФ — ст. 156", "act": "Жилищный кодекс РФ",
                "article": "156", "part": "", "snippet": "Размер платы за жилое помещение устанавливается исходя из занимаемой общей площади.",
                "url": "https://pravo.gov.ru/doc156", "source": "pravo.gov.ru",
                "date": "04.08.2026", "priority": 0,
                "aggregator": False, "needs_primary_verification": False}]
            return results, {"enabled": True, "used": True,
                             "provider": "articles", "results_count": 1,
                             "reason": "", "engines": {}}

        monkeypatch.setattr(
            "app.search.WebSearchProvider.search_with_meta", _live_search)
        user = type("U", (), {"id": 1, "tariff": "pro"})()
        answer, sources, _usage, _cost, meta, _retrieval = _lawyer_answer(  # M-C4: 6-tuple now, retrieval flag added
            "ЖК ст 156 размер платы за жилое помещение", get_kb(), user, "deep", db=db)
        assert meta["used"] is True
        assert meta["results_count"] == 1
        assert any("pravo.gov.ru/doc156" in (s.get("url") or "")
                   for s in sources)
        assert "Размер платы за жилое помещение" in answer
        assert "веб-поиск недоступен" not in answer
    finally:
        db.close()
