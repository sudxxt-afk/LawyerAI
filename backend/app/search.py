"""Whitelist-only search (plan 8) — single source of truth for the whitelist.

WHITELIST is the one list: routers/settings.py defaults import it, the
search endpoint returns it, and the fetcher enforces it. Count: 23 domains.
(The research doc counts 22 *sources*; the task's enumerated list contains
23 domain names — minjust.gov.ru and pravo-minjust.ru are one source, and
garant.ru is covered by base.garant.ru — so the code follows the enumerated
23 names. ``судебныерешения.рф`` is EXCLUDED (V-17): a commercial
aggregator, not a state resource; it contradicts the §4 rule against
aggregators without a primary source.)

Priority: P0 (0) — official texts; P1 (1) — supreme courts; P2 (2) —
court practice and agency guidance; P3 (3) — open sections of
ConsultantPlus (consultant.ru, on schedule: weekdays 20:00–24:00 MSK,
weekends/holidays round the clock; the paywall is NEVER bypassed) and
Garant (base.garant.ru, codes open permanently). P0 wins on conflict
(see resolve_conflicts, V-27).

Providers:
- WhitelistSearchProvider ("real", default): actually fetches whitelisted
  official pages through app.fetcher — no paid key, timeouts, size limits,
  paywall detection. It resolves (act, article) pairs named in the query to
  the canonical official text (pravo.gov.ru first, ConsultantPlus open
  section as fallback) and extracts the article body. It is an article
  lookup, not a general web search engine: a query without an article
  number returns no web results.
- MockSearchProvider ("mock"): ONLY for tests; returns local KB hits.
"""
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from urllib.parse import urlparse

logger = logging.getLogger("lawyerai.search")

WHITELIST = [
    # P0 — official texts of acts
    "pravo.gov.ru", "publication.pravo.gov.ru", "minjust.gov.ru", "rg.ru",
    "kremlin.ru", "government.ru", "duma.gov.ru", "council.gov.ru",
    # P1 — supreme courts
    "vsrf.ru", "ksrf.ru",
    # P2 — court practice and agency guidance
    "sudact.ru", "sudrf.ru", "kad.arbitr.ru", "ras.arbitr.ru",
    "nalog.gov.ru", "rostrud.gov.ru", "cbr.ru", "rospotrebnadzor.ru",
    "fssp.gov.ru", "mintrud.gov.ru", "minfin.gov.ru",
    # P3 — reference systems, open sections only
    "consultant.ru", "base.garant.ru", "garant.ru",
]

# priority: lower number = higher priority (P0 > P1 > P2 > P3)
PRIORITY = {
    "pravo.gov.ru": 0, "publication.pravo.gov.ru": 0, "minjust.gov.ru": 0,
    "rg.ru": 0, "kremlin.ru": 0, "government.ru": 0, "duma.gov.ru": 0,
    "council.gov.ru": 0,
    "vsrf.ru": 1, "ksrf.ru": 1,
    "sudact.ru": 2, "sudrf.ru": 2, "kad.arbitr.ru": 2, "ras.arbitr.ru": 2,
    "nalog.gov.ru": 2, "rostrud.gov.ru": 2, "cbr.ru": 2,
    "rospotrebnadzor.ru": 2, "fssp.gov.ru": 2, "mintrud.gov.ru": 2,
    "minfin.gov.ru": 2,
    "consultant.ru": 3, "base.garant.ru": 3, "garant.ru": 3,
}

P3_HOSTS = {"consultant.ru", "base.garant.ru", "garant.ru"}

# Blacklist (sources-research §4): never returned, even if a fetch succeeds.
# судебныерешения.рф is listed here explicitly (V-17): commercial aggregator.
BLACKLIST = frozenset({
    "судебныерешения.рф", "pravoved.ru", "9111.ru", "dzen.ru",
    "wikipedia.org", "otvet.mail.ru", "pikabu.ru", "reddit.com",
    "youtube.com", "tiktok.com",
})


def _host(url: str) -> str:
    try:
        # H-NEW-3: removeprefix, not lstrip — lstrip("www.") strips the
        # CHARACTERS w and ., so "wwwconsultant.ru" would pass as
        # "consultant.ru". hostname (not netloc) also drops any port.
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except Exception:
        return ""


def is_whitelisted(url: str) -> bool:
    host = _host(url)
    return any(host == d or host.endswith("." + d) for d in WHITELIST)


def is_blacklisted(url: str) -> bool:
    host = _host(url)
    return any(host == d or host.endswith("." + d) for d in BLACKLIST)


def priority_of(url: str) -> int:
    host = _host(url)
    for domain, prio in PRIORITY.items():
        if host == domain or host.endswith("." + domain):
            return prio
    return 9


def is_p3(url: str) -> bool:
    host = _host(url)
    return any(host == d or host.endswith("." + d) for d in P3_HOSTS)


def requires_primary_verification(url: str) -> bool:
    """V-18: court acts from sudact.ru MUST be verified against the primary
    source (sudrf.ru / the court's own site) — the check is mandatory, not
    a recommendation. sudact.ru is an aggregator, not the publisher."""
    return _host(url) == "sudact.ru" or _host(url).endswith(".sudact.ru")


def resolve_conflicts(results: list) -> list:
    """V-27: when several results cite the same (act, article), keep the
    highest-priority source (P0 beats P3) and drop the rest."""
    best = {}
    for r in results:
        key = ((r.get("act") or "").strip().lower(),
               str(r.get("article") or "").strip())
        cur = best.get(key)
        if cur is None or r.get("priority", 9) < cur.get("priority", 9):
            best[key] = r
    return sorted(best.values(), key=lambda r: r.get("priority", 9))


# ---------------------------------------------------------------------------
# ConsultantPlus open-hours schedule (V-24)
# ---------------------------------------------------------------------------
MSK = timezone(timedelta(hours=3))  # Russia has no DST; MSK is UTC+3

# Fixed Russian public holidays (month, day). Movable/regional holidays are
# not covered — the schedule check is an approximation, documented here.
CONSULTANT_HOLIDAYS = frozenset({
    (1, 1), (1, 2), (1, 3), (1, 4), (1, 5), (1, 6), (1, 7), (1, 8),
    (2, 23), (3, 8), (5, 1), (5, 9), (6, 12), (11, 4),
})


def consultant_open_now(now: datetime = None) -> bool:
    """True when the free ConsultantPlus full texts are open: weekdays
    20:00–24:00 MSK, weekends and public holidays round the clock."""
    now = now or datetime.now(MSK)
    if now.tzinfo is None:
        now = now.replace(tzinfo=MSK)
    now = now.astimezone(MSK)
    if now.weekday() >= 5 or (now.month, now.day) in CONSULTANT_HOLIDAYS:
        return True
    return time(20, 0) <= now.time() < time(23, 59, 59)


# ---------------------------------------------------------------------------
# Paywall / login detection (V-24)
# ---------------------------------------------------------------------------
# Markers are checked against the EXTRACTED article body only — ConsultantPlus
# pages always carry "Вход в систему" / "Купить КонсультантПлюс" in the
# site header/footer, so those strings must never be treated as a paywall.
PAYWALL_MARKERS = (
    "оформите подписку", "оформить подписку", "оформить доступ",
    "платный доступ", "требуется оплата", "требуется регистрация",
    "полный текст недоступен", "полный текст документа недоступен",
    "документ недоступен", "доступ к полному тексту закрыт",
    "войдите в систему", "необходимо войти", "вход для подписчиков",
    "только для подписчиков", "доступ ограничен", "некоммерческая "
    "интернет-версия недоступна",
)


def looks_like_paywall(text: str) -> bool:
    lowered = (text or "").lower()
    return any(m in lowered for m in PAYWALL_MARKERS)


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------
class SearchProvider:
    """Interface: search(query, domains=None) -> list of result dicts."""
    name = "base"

    def search(self, query: str, domains=None, limit: int = 10) -> list:
        raise NotImplementedError


class MockSearchProvider(SearchProvider):
    """Mock provider: returns local KB hits as web-search results.

    TESTS ONLY. Production code must use WhitelistSearchProvider.
    """
    name = "mock"

    def __init__(self, kb=None):
        from .rag import get_kb
        self.kb = kb or get_kb()

    def search(self, query: str, domains=None, limit: int = 10) -> list:
        chunks = self.kb.search(query, top_k=limit)
        results = []
        for ch in chunks:
            url = ch.get("source_url", "")
            if domains and not is_whitelisted(url):
                continue
            results.append({
                "title": f"{ch.get('act')} — ст. {ch.get('article')}",
                "act": ch.get("act"),
                "article": ch.get("article"),
                "part": ch.get("part", ""),
                "snippet": ch.get("text", "")[:300],
                "url": url,
                "source": urlparse(url).netloc if url else "pravo.gov.ru",
                "date": ch.get("edition_date", ""),
                "priority": priority_of(url),
                "needs_primary_verification": requires_primary_verification(url),
            })
        results.sort(key=lambda r: r.get("priority", 9))
        return results


# Canonical official texts for (act, article) lookup.
# pravo nd numbers are the verified ones from legal-validation §1.4;
# ConsultantPlus LAW_ ids are the open-section documents (no nd invented).
# Format: code -> list of (act full name, pravo nd | None, consultant LAW | None)
ACT_DOCS = {
    "гк": [
        ("Гражданский кодекс РФ (часть первая)", 102073575, None),
        ("Гражданский кодекс РФ (часть вторая)", 102073580, None),
        ("Гражданский кодекс РФ (часть третья)", None, "LAW_34154"),
        ("Гражданский кодекс РФ (часть четвёртая)", None, "LAW_64629"),
    ],
    "тк": [("Трудовой кодекс РФ", 102090695, None)],
    "зозпп": [("Закон РФ «О защите прав потребителей» от 07.02.1992 № 2300-1",
               102010731, None)],
    "гпк": [("Гражданский процессуальный кодекс РФ", 102078919, None)],
    "коап": [("Кодекс РФ об административных правонарушениях", 102074277, None)],
    "жк": [("Жилищный кодекс РФ", 102091277, None)],
    "ск": [("Семейный кодекс РФ", 102058473, None)],
    "нк": [
        ("Налоговый кодекс РФ (часть первая)", 102071208, None),
        ("Налоговый кодекс РФ (часть вторая)", None, "LAW_28165"),
    ],
}

_CODE_RE = r"(ГК|ТК|ЗоЗПП|ГПК|КоАП|ЖК|СК|НК)"
_ARTICLE_RE = r"(\d+(?:\.\d+)?)"


def parse_article_refs(query: str) -> list:
    """Extract distinct (code, article) pairs named in the query."""
    found = []
    for m in re.finditer(
            rf"{_CODE_RE}\s*(?:РФ)?[,\s]+(?:ст\.?|статья)\s*{_ARTICLE_RE}",
            query, re.IGNORECASE):
        found.append((m.group(1).lower(), m.group(2)))
    for m in re.finditer(
            rf"(?:ст\.?|статья)\s*{_ARTICLE_RE}\s*{_CODE_RE}",
            query, re.IGNORECASE):
        found.append((m.group(2).lower(), m.group(1)))
    seen, out = set(), []
    for pair in found:
        if pair not in seen:
            seen.add(pair)
            out.append(pair)
    return out


def _strip_html(html_text: str) -> str:
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ",
                  html_text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", "\n", text)
    import html as _html
    text = _html.unescape(text)
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text


def _extract_article_body(text: str, article: str):
    """Return (body, edition_date) for one article, or (None, '').

    The heading occurs several times on a ConsultantPlus page (HTML <title>,
    header, body) — the LAST occurrence is the in-text heading. The body
    runs to the next article heading or to a page-chrome marker
    ("Комментарии к статье" etc.). A body shorter than 100 chars is treated
    as unusable (paywall / stub page) and dropped with a logged reason.
    """
    matches = list(re.finditer(rf"Статья\s+{re.escape(article)}(?!\d)", text))
    if not matches:
        return None, ""
    m = matches[-1]
    rest = text[m.start():]
    end = len(rest)
    nxt = re.search(r"\nСтатья\s+\d+(?:\.\d+)?(?!\d)", rest[10:])
    if nxt:
        end = min(end, nxt.start() + 10)
    for marker in ("\nКомментарии к статье", "\nСм. также:",
                   "\nОткрыть полный текст документа"):
        i = rest.find(marker, 10)
        if i != -1:
            end = min(end, i)
    body = rest[:end].strip()
    ed = ""
    em = re.search(r"\(ред\. от (\d{2}\.\d{2}\.\d{4})\)", text[:m.start() + 2000])
    if em:
        ed = em.group(1)
    if len(body) < 100:
        return None, ed
    if looks_like_paywall(body):
        return None, ed
    return body[:6000], ed


class WhitelistSearchProvider(SearchProvider):
    """REAL whitelist provider: fetches official texts via app.fetcher.

    No paid key, no search-engine API: the provider resolves the (act,
    article) pairs named in the query to their canonical official texts —
    pravo.gov.ru first (P0), ConsultantPlus open section as fallback (P3,
    schedule-gated) — and extracts the article body from the fetched page.
    Fetches run in parallel, 8 s each; failures, paywalls and empty bodies
    are dropped and logged, never silently replaced with local data.
    Verified in this sandbox 27.11.2026: consultant.ru and base.garant.ru
    fetch fine; pravo.gov.ru times out from this sandbox's egress proxy
    (it is still tried first — it may work from the production host).
    """
    name = "real"
    FETCH_TIMEOUT = 8

    def search(self, query: str, domains=None, limit: int = 10) -> list:
        refs = parse_article_refs(query)[:2]
        if not refs:
            return []
        jobs = []
        for code, article in refs:
            for act, nd, law in ACT_DOCS.get(code, []):
                if nd is not None:
                    jobs.append(("pravo", act, article,
                                 f"https://pravo.gov.ru/proxy/ips/?docbody=&nd={nd}"))
                if law is not None:
                    jobs.append(("consultant", act, article,
                                 f"https://www.consultant.ru/document/cons_doc_{law}/"))

        def _run(job):
            kind, act, article, url = job
            if domains and _host(url) not in [d.lower() for d in domains]:
                return None
            if kind == "consultant" and not consultant_open_now():
                logger.info("whitelist search: %s skipped, consultant.ru "
                            "outside open hours (weekdays 20:00-24:00 MSK)",
                            url)
                return None
            try:
                from .fetcher import fetch_url
                if kind == "consultant":
                    html_text = fetch_url(url, timeout=self.FETCH_TIMEOUT)
                    page = _strip_html(html_text)
                    link = re.search(
                        rf'<a href="(/document/cons_doc_LAW_\d+/[0-9a-f]+/)">'
                        rf"Статья\s+{re.escape(article)}(?!\d)", html_text)
                    if not link:
                        logger.info("whitelist search: %s: article %s not "
                                    "in ConsultantPlus table of contents", url, article)
                        return None
                    art_url = "https://www.consultant.ru" + link.group(1)
                    html_text = fetch_url(art_url, timeout=self.FETCH_TIMEOUT)
                    page = _strip_html(html_text)
                    body, ed = _extract_article_body(page, article)
                    if body is None:
                        logger.info("whitelist search: %s: article %s body "
                                    "unusable (paywall/empty)", art_url, article)
                        return None
                    return self._result(act, article, body, art_url, ed)
                html_text = fetch_url(url, timeout=self.FETCH_TIMEOUT)
                page = _strip_html(html_text)
                body, ed = _extract_article_body(page, article)
                if body is None:
                    logger.info("whitelist search: %s: article %s not found "
                                "in fetched text", url, article)
                    return None
                return self._result(act, article, body, url, ed)
            except Exception as exc:  # noqa: BLE001 — fetch failure = skip
                logger.info("whitelist search: fetch failed for %s: %s",
                            url, exc)
                return None

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = [r for r in pool.map(_run, jobs) if r]
        results = [r for r in results
                   if is_whitelisted(r["url"]) and not is_blacklisted(r["url"])]
        return resolve_conflicts(results)[:limit]

    @staticmethod
    def _result(act, article, body, url, edition_date):
        return {
            "title": f"{act} — ст. {article}",
            "act": act,
            "article": article,
            "part": "",
            "snippet": body[:1200],
            "url": url,
            "source": _host(url),
            "date": edition_date,
            "priority": priority_of(url),
            "needs_primary_verification": requires_primary_verification(url),
        }


def get_provider(name: str = "real") -> SearchProvider:
    """Default is the REAL provider. "mock" is tests-only."""
    if name == "mock":
        return MockSearchProvider()
    return WhitelistSearchProvider()
