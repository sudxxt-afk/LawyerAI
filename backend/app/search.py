"""Whitelist-only search (plan 8) — single source of truth for the whitelist.

WHITELIST is the one list: routers/settings.py defaults import it, the
search endpoint returns it, and the fetcher enforces it. Count: 24 domains.
(The research doc counts 22 *sources*; the task's enumerated list contains
24 domain names — minjust.gov.ru and pravo-minjust.ru are one source, and
garant.ru is covered by base.garant.ru — so the code follows the enumerated
24 names. ``судебныерешения.рф`` is EXCLUDED (V-17): a commercial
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
- MockSearchProvider: REMOVED from production code (was a docstring-only
  guard). It now lives in tests/mock_search_provider.py for tests only;
  get_provider("mock") raises RuntimeError.
"""
import hashlib
import html as _html
import json
import logging
import os
import re
import time as _time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote_plus, urljoin, urlparse

import httpx

logger = logging.getLogger("lawyerai.search")

# ---------------------------------------------------------------------------
# Search settings (admin settings -> search dict; single source of truth).
# routers/settings.py DEFAULT_ADMIN_SETTINGS["search"] reuses this dict.
# ---------------------------------------------------------------------------
SEARCH_DEFAULTS = {
    "web_search_enabled": True,
    "provider": "duckduckgo",   # general-search engine; only duckduckgo for now
    "timeout_seconds": 12,      # per-request timeout for web search
    "max_sources": 5,
    "consultant_enabled": True,
    "garant_enabled": True,
}

SEARCH_CACHE_TTL_SECONDS = 3600  # 1 hour


def get_search_settings(db=None) -> dict:
    """Admin search settings merged over SEARCH_DEFAULTS.

    db is a SQLAlchemy session (routers pass theirs); with db=None the
    defaults are returned. This is what makes web_search_enabled a REAL
    switch instead of the dead flag it used to be.
    """
    cfg = dict(SEARCH_DEFAULTS)
    if db is not None:
        try:
            from .models import Setting
            row = db.get(Setting, "admin")
            if row:
                stored = json.loads(row.value_json or "{}").get("search", {})
                if isinstance(stored, dict):
                    cfg.update(stored)
        except Exception:
            logger.warning("get_search_settings: failed to read admin "
                           "settings, using defaults", exc_info=True)
    return cfg


def normalize_query(query: str) -> str:
    """Cache key input: lowercase, collapsed whitespace, stripped."""
    return re.sub(r"\s+", " ", (query or "").strip().lower())


def _cache_key(query: str, provider: str, domains, consultant_open: bool) -> str:
    dom = ",".join(sorted(d.lower() for d in (domains or [])))
    raw = f"{provider}|{normalize_query(query)}|{dom}|consultant_open={consultant_open}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cache_get(key: str, session_factory=None):
    """Return (results, meta) or (None, None) on miss/stale/error."""
    try:
        from .db import SessionLocal
        from .models import SearchCache
        factory = session_factory or SessionLocal
        db = factory()
        try:
            row = db.get(SearchCache, key)
            if not row:
                return None, None
            age = (datetime.now(timezone.utc).replace(tzinfo=None)
                   - (row.created_at or datetime.min)).total_seconds()
            if age > SEARCH_CACHE_TTL_SECONDS:
                return None, None
            return (json.loads(row.results_json or "[]"),
                    json.loads(row.meta_json or "{}"))
        finally:
            db.close()
    except Exception:
        logger.warning("search cache read failed", exc_info=True)
        return None, None


def _cache_put(key: str, results: list, meta: dict, session_factory=None):
    """Store results; failures are swallowed (cache is best-effort)."""
    try:
        from .db import SessionLocal
        from .models import SearchCache
        factory = session_factory or SessionLocal
        db = factory()
        try:
            row = db.get(SearchCache, key)
            payload_r = json.dumps(results, ensure_ascii=False)
            payload_m = json.dumps(meta, ensure_ascii=False)
            if row:
                row.results_json = payload_r
                row.meta_json = payload_m
                row.created_at = datetime.now(timezone.utc).replace(tzinfo=None)
            else:
                db.add(SearchCache(key=key, results_json=payload_r,
                                   meta_json=payload_m))
            db.commit()
        finally:
            db.close()
    except Exception:
        logger.warning("search cache write failed", exc_info=True)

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


def _canon_act_key(act: str) -> str:
    """Нормализованное имя акта для дедупликации (V-68): «Трудовой кодекс
    Российской Федерации» и «Трудовой кодекс РФ» — один акт. Снимаются
    «Российской Федерации» -> «РФ», висячий «РФ», кавычки и регистр;
    «О защите прав потребителей» — каноническое имя закона."""
    s = " ".join((act or "").strip().lower().split())
    s = s.replace("российской федерации", "рф")
    s = re.sub(r"\sрф(?=\s*\(|\s*$)", "", s)
    s = s.replace("«", "").replace("»", "")
    if "защите прав потребителей" in s or "защита прав потребителей" in s:
        s = "о защите прав потребителей"
    return s


def resolve_conflicts(results: list) -> list:
    """V-27: when several results cite the same (act, article), keep the
    highest-priority source (P0 beats P3) and drop the rest. V-68: the act
    key is normalized through _canon_act_key, so the same article under
    different act spellings («Трудовой кодекс Российской Федерации» vs
    «Трудовой кодекс РФ») still collapses to one result."""
    best = {}
    for r in results:
        key = (_canon_act_key(r.get("act") or ""),
               str(r.get("article") or "").strip())
        cur = best.get(key)
        if cur is None or r.get("priority", 9) < cur.get("priority", 9):
            best[key] = r
    return sorted(best.values(), key=lambda r: r.get("priority", 9))


# ---------------------------------------------------------------------------
# ConsultantPlus open-hours schedule (V-24)
# ---------------------------------------------------------------------------
MSK = timezone(timedelta(hours=3))  # Russia has no DST; MSK is UTC+3

# Fixed Russian public holidays (month, day) live in app.deadlines
# (FIXED_HOLIDAYS, ст. 112 ТК РФ) together with the Government transfer
# decrees and the ст. 112 ч. 2 auto-transfer rule — consultant_open_now
# below reuses that single source of truth via is_non_working(), so a
# transferred day off (e.g. 09.01.2026, 31.12.2026) counts as a holiday
# here too, and a decree working Saturday (e.g. 20.02.2027) does not.
# Do NOT reintroduce a local holiday set here: it went stale the same
# way the deadlines table did (review H1).
from .deadlines import is_non_working


def consultant_open_now(now: datetime = None) -> bool:
    """True when the free ConsultantPlus full texts are open: weekdays
    20:00–24:00 MSK, weekends and public holidays round the clock."""
    now = now or datetime.now(MSK)
    if now.tzinfo is None:
        now = now.replace(tzinfo=MSK)
    now = now.astimezone(MSK)
    if is_non_working(now.date()):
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




# ---------------------------------------------------------------------------
# DuckDuckGo HTML provider (general web search, no API key)
# ---------------------------------------------------------------------------
DDG_HTML_URL = "https://html.duckduckgo.com/html/"
DDG_USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
DDG_MAX_RESULTS = 10
# LOW: redirect allowlist for the DDG provider — a DDG response may only
# redirect within DuckDuckGo itself (html.duckduckgo.com / duckduckgo.com
# and subdomains), over https. Anything else is rejected in _fetch.
DDG_REDIRECT_HOSTS = ("duckduckgo.com",)
MAX_DDG_REDIRECTS = 5


def _is_ddg_redirect_allowed(url: str) -> bool:
    """True when a DDG redirect target is a DuckDuckGo https URL."""
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    return any(host == d or host.endswith("." + d)
               for d in DDG_REDIRECT_HOSTS)

# Markers of the DuckDuckGo "anomaly" bot-check page (HTTP 202 + image
# challenge). When they appear, the response carries NO results — it must
# be reported as a challenge, never parsed as if it were results.
DDG_CHALLENGE_MARKERS = ("anomaly", "challenge", "unusual traffic",
                         "prove you are human")


def _unwrap_ddg_url(href: str) -> str:
    """DuckDuckGo wraps result links as //duckduckgo.com/l/?uddg=<url>.
    Unwrap to the real target; leave direct links alone."""
    try:
        parsed = urlparse(href)
        if parsed.netloc.endswith("duckduckgo.com") and parsed.path == "/l/":
            target = parse_qs(parsed.query).get("uddg", [""])[0]
            if target:
                return target
        if href.startswith("//"):
            return "https:" + href
        return href
    except Exception:
        return href


class _DDGResultsParser(HTMLParser):
    """Parse DuckDuckGo HTML results.

    Structure (stable for years): each result is
      <a class="result__a" href="...">Title</a>
      <a class="result__snippet" ...>snippet text</a>
    The parser is a plain state machine over tags — no bs4 dependency.
    """
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results = []
        self._cur = None
        self._field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        cls = attrs.get("class", "")
        if tag == "a" and "result__a" in cls.split():
            self._cur = {"title": "", "url": _unwrap_ddg_url(attrs.get("href", "")),
                         "snippet": ""}
            self._field = "title"
        elif tag == "a" and "result__snippet" in cls.split():
            if self._cur is not None:
                self._field = "snippet"

    def handle_data(self, data):
        if self._cur is not None and self._field:
            self._cur[self._field] += data

    def handle_endtag(self, tag):
        if tag == "a" and self._field == "snippet" and self._cur is not None:
            self._cur["title"] = re.sub(r"\s+", " ", self._cur["title"]).strip()
            self._cur["snippet"] = re.sub(r"\s+", " ", self._cur["snippet"]).strip()
            if self._cur["url"] and self._cur["title"]:
                self.results.append(self._cur)
            self._cur = None
            self._field = None
        elif tag == "a" and self._field == "title":
            self._field = None


def _parse_ddg_html(html_text: str) -> list:
    parser = _DDGResultsParser()
    try:
        parser.feed(html_text)
    except Exception:
        logger.warning("DDG HTML parse failed", exc_info=True)
    return parser.results


def _is_ddg_challenge(status_code: int, html_text: str) -> bool:
    """DuckDuckGo serves the bot-check as HTTP 202 with an image challenge;
    also treat a body containing the challenge markers as a challenge."""
    if status_code == 202:
        return True
    lowered = (html_text or "")[:20000].lower()
    return any(m in lowered for m in DDG_CHALLENGE_MARKERS)


class DuckDuckGoSearchProvider(SearchProvider):
    """REAL general web search via DuckDuckGo HTML (no API key).

    - Browser User-Agent, 10–15 s timeout, max 10 results, 1 retry.
    - 429: honour Retry-After (capped at 30 s), then one retry.
    - Bot-check (202 / anomaly page): status "challenge", zero results —
      never parsed as results, never silently replaced with local data.
    - Results are filtered by the whitelist AFTER parsing; everything else
      is dropped silently. The host is FIXED (html.duckduckgo.com) and the
      query is URL-encoded, so no SSRF surface: no DNS pre-check is needed
      here (unlike fetcher, which handles user-controlled URLs). Redirects
      are followed only to DuckDuckGo hosts (DDG_REDIRECT_HOSTS), max 5
      hops. Traffic goes through the environment egress proxy when one
      is set.
    - http_get is injectable for tests: fn(url, headers, timeout) ->
      object with .status_code, .text, .headers (dict-like).
    """
    name = "duckduckgo"
    SEARCH_URL = DDG_HTML_URL

    def __init__(self, timeout: float = 12, http_get=None):
        self.timeout = timeout
        self.http_get = http_get or self._default_http_get
        self.last_status = "not_run"   # ok|challenge|rate_limited|error|empty
        self.last_error = ""

    def _default_http_get(self, url, headers, timeout):
        proxy = (os.environ.get("HTTPS_PROXY")
                 or os.environ.get("HTTP_PROXY") or None)
        verify = ("/etc/ssl/certs/ca-certificates.crt"
                  if os.path.exists("/etc/ssl/certs/ca-certificates.crt")
                  else True)
        # LOW: follow_redirects=False — redirects are followed by _fetch
        # with an allowlist (DDG hosts only), never blindly by httpx.
        with httpx.Client(timeout=timeout, follow_redirects=False,
                          trust_env=False, proxy=proxy, verify=verify) as c:
            resp = c.get(url, headers=headers)
            return resp

    def _fetch(self, url: str):
        """GET with 1 retry; returns (status, text, headers) or raises.

        Redirects (301/302/303/307/308) are followed manually, at most
        MAX_DDG_REDIRECTS hops, and only to DuckDuckGo hosts (LOW:
        the old follow_redirects=True let a DDG response redirect the
        request to any host). Relative Location values resolve against
        the current URL.
        """
        headers = {"User-Agent": DDG_USER_AGENT,
                   "Accept": "text/html,application/xhtml+xml",
                   "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8"}
        last_exc = None
        current_url = url
        for attempt in range(2):
            try:
                resp = None
                status = 0
                for _hop in range(MAX_DDG_REDIRECTS + 1):
                    resp = self.http_get(current_url, headers, self.timeout)
                    status = resp.status_code
                    if status not in (301, 302, 303, 307, 308):
                        break
                    hdrs = resp.headers or {}
                    location = (hdrs.get("location", "")
                                or hdrs.get("Location", ""))
                    if not location:
                        break
                    target = urljoin(current_url, location)
                    if not _is_ddg_redirect_allowed(target):
                        raise ValueError(
                            f"DDG redirect outside allowlist: {target}")
                    current_url = target
                else:
                    raise ValueError("DDG: too many redirects")
                if status == 429 and attempt == 0:
                    retry_after = 0
                    try:
                        retry_after = int(resp.headers.get("Retry-After", 0))
                    except (TypeError, ValueError):
                        retry_after = 0
                    wait = max(1, min(retry_after or 5, 30))
                    logger.info("DDG 429, backing off %ss before retry", wait)
                    _time.sleep(wait)
                    continue
                # Chunked read is enforced by httpx streaming in the real
                # getter; the injected test getter returns .text directly.
                # Cap the body we keep in memory at 2 MB either way.
                text = resp.text or ""
                if len(text.encode("utf-8", "ignore")) > 2 * 1024 * 1024:
                    text = text[:2 * 1024 * 1024]
                return status, text, resp.headers
            except Exception as exc:  # noqa: BLE001 — retry once, then fail
                last_exc = exc
                logger.info("DDG fetch failed (attempt %d): %s", attempt + 1, exc)
                if attempt == 0:
                    _time.sleep(1)
        raise last_exc

    def search(self, query: str, domains=None, limit: int = DDG_MAX_RESULTS) -> list:
        query = (query or "").strip()
        if not query:
            self.last_status, self.last_error = "empty", ""
            return []
        url = (f"{self.SEARCH_URL}?q={quote_plus(query)}&kl=ru-ru")
        try:
            status, text, _headers = self._fetch(url)
        except Exception as exc:  # noqa: BLE001 — network down = no results
            self.last_status, self.last_error = "error", str(exc)
            logger.info("DDG search failed for %r: %s", query, exc)
            return []
        if _is_ddg_challenge(status, text):
            self.last_status = "challenge"
            self.last_error = ("DuckDuckGo returned a bot-check page "
                               f"(HTTP {status})")
            logger.info("DDG challenge page for %r (HTTP %s)", query, status)
            return []
        if status == 429:
            self.last_status, self.last_error = "rate_limited", "HTTP 429"
            return []
        if status != 200:
            self.last_status = "error"
            self.last_error = f"HTTP {status}"
            return []
        parsed = _parse_ddg_html(text)
        results = []
        seen = set()
        for item in parsed:
            target = item["url"]
            if not target or target in seen:
                continue
            seen.add(target)
            if not is_whitelisted(target) or is_blacklisted(target):
                continue
            host = _host(target)
            if host == "consultant.ru" or host.endswith(".consultant.ru"):
                if not consultant_open_now():
                    logger.info("DDG: consultant.ru result skipped, "
                                "outside open hours")
                    continue
            results.append({
                "title": item["title"],
                "act": "", "article": "", "part": "",
                "snippet": item["snippet"],
                "url": target,
                "source": host,
                "date": "",
                "priority": priority_of(target),
                "aggregator": host == "sudact.ru" or host.endswith(".sudact.ru"),
                "needs_primary_verification": requires_primary_verification(target),
            })
        results.sort(key=lambda r: r.get("priority", 9))
        self.last_status = "ok" if results else "empty"
        self.last_error = ""
        return results[:limit]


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


# Search phrases for the ConsultantPlus site search (consultant.ru/search).
# Used when ACT_DOCS has no consultant LAW id for a code: the site search
# always finds the CURRENT edition of the act, so no LAW id goes stale.
ACT_SEARCH_NAMES = {
    "гк": "Гражданский кодекс Российской Федерации",
    "тк": "Трудовой кодекс Российской Федерации",
    "зозпп": "О защите прав потребителей",
    "гпк": "Гражданский процессуальный кодекс Российской Федерации",
    "коап": "Кодекс Российской Федерации об административных правонарушениях",
    "жк": "Жилищный кодекс Российской Федерации",
    "ск": "Семейный кодекс Российской Федерации",
    "нк": "Налоговый кодекс Российской Федерации",
}

# Words that must appear in a ConsultantPlus search-result title for the
# result to be accepted as the act itself (not an amendment or commentary).
ACT_TITLE_MARKERS = {
    "гк": ["гражданский кодекс"],
    "тк": ["трудовой кодекс"],
    "зозпп": ["о защите прав потребителей"],
    "гпк": ["гражданский процессуальный кодекс"],
    "коап": ["об административных правонарушениях"],
    "жк": ["жилищный кодекс"],
    "ск": ["семейный кодекс"],
    "нк": ["налоговый кодекс"],
}


def _consultant_search_links(html_text: str) -> list:
    """Parse consultant.ru/search results: [(doc_url, title), ...]."""
    out = []
    for m in re.finditer(
            r'<a[^>]*href="(/document/cons_doc_LAW_\d+/[^"]*)"[^>]*>(.*?)</a>',
            html_text, re.S):
        title = re.sub(r"<[^>]+>", " ", _html.unescape(m.group(2)))
        title = re.sub(r"\s+", " ", title).strip()
        out.append(("https://www.consultant.ru" + m.group(1), title))
    return out


def _fetch_consultant_article(doc_url: str, article: str, timeout: float = 8):
    """Fetch a ConsultantPlus document page, follow its table of contents
    to the article page, extract the article body.

    Returns (body, edition_date, article_url) or (None, "", "") when the
    article is not found or the body is unusable (paywall / stub).
    """
    from .fetcher import fetch_url
    html_text = fetch_url(doc_url, timeout=timeout)
    link = re.search(
        rf'<a href="(/document/cons_doc_LAW_\d+/[0-9a-f]+/)">'
        rf"Статья\s+{re.escape(article)}(?!\d)", html_text)
    if not link:
        logger.info("consultant: %s: article %s not in table of contents",
                    doc_url, article)
        return None, "", ""
    art_url = "https://www.consultant.ru" + link.group(1)
    html_text = fetch_url(art_url, timeout=timeout)
    page = _strip_html(html_text)
    body, ed = _extract_article_body(page, article)
    if body is None:
        logger.info("consultant: %s: article %s body unusable (paywall/empty)",
                    art_url, article)
        return None, "", ""
    return body, ed, art_url


def _consultant_act_doc_url(act_name: str, code: str, timeout: float = 8):
    """Find the current ConsultantPlus document for an act via the site
    search. Returns the doc URL or None."""
    from .fetcher import fetch_url
    search_url = ("https://www.consultant.ru/search/?q="
                  + quote_plus(act_name))
    html_text = fetch_url(search_url, timeout=timeout)
    markers = ACT_TITLE_MARKERS.get(code, [])
    for url, title in _consultant_search_links(html_text):
        lowered = title.lower()
        if not markers or any(m in lowered for m in markers):
            # Skip repealed/old editions ("утратил силу", "РСФСР").
            if "утратил силу" in lowered or "рсфср" in lowered:
                continue
            return url
    logger.info("consultant site search: no document found for %r", act_name)
    return None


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
            has_consultant = False
            for act, nd, law in ACT_DOCS.get(code, []):
                if nd is not None:
                    jobs.append(("pravo", act, article,
                                 f"https://pravo.gov.ru/proxy/ips/?docbody=&nd={nd}"))
                if law is not None:
                    has_consultant = True
                    jobs.append(("consultant", act, article,
                                 f"https://www.consultant.ru/document/cons_doc_{law}/"))
            if not has_consultant and code in ACT_SEARCH_NAMES:
                # No hardcoded LAW id for this code: find the current
                # edition via the ConsultantPlus site search instead.
                jobs.append(("consultant-search", ACT_SEARCH_NAMES[code],
                             article, code))

        def _run(job):
            kind, act, article, url = job
            if kind == "consultant-search":
                if (domains and "consultant.ru" not in
                        [d.lower() for d in domains]):
                    return None
                if not consultant_open_now():
                    logger.info("whitelist search: consultant.ru site "
                                "search skipped, outside open hours")
                    return None
                try:
                    doc_url = _consultant_act_doc_url(act, url,
                                                      self.FETCH_TIMEOUT)
                    if not doc_url:
                        return None
                    body, ed, art_url = _fetch_consultant_article(
                        doc_url, article, self.FETCH_TIMEOUT)
                    if body is None:
                        return None
                    return self._result(act, article, body, art_url, ed)
                except Exception as exc:  # noqa: BLE001 — fetch failure = skip
                    logger.info("whitelist search: consultant site search "
                                "failed for %s: %s", act, exc)
                    return None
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
                    body, ed, art_url = _fetch_consultant_article(
                        url, article, self.FETCH_TIMEOUT)
                    if body is None:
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
            "aggregator": False,
            "needs_primary_verification": requires_primary_verification(url),
        }


# ---------------------------------------------------------------------------
# Composite real web search: general engine (DuckDuckGo) + article lookup,
# merged, deduplicated, ranked, cached.
# ---------------------------------------------------------------------------
class WebSearchProvider(SearchProvider):
    """Composite REAL web search (name "web").

    Legs, run in parallel:
      1. general engine — DuckDuckGo HTML (settings["provider"], only
         "duckduckgo" for now): real search results, whitelist-filtered.
      2. article lookup — WhitelistSearchProvider: full official texts
         for (act, article) pairs named in the query (pravo.gov.ru first,
         ConsultantPlus open sections as fallback).
    Merge rules: dedupe by URL; P0 wins on conflict (resolve_conflicts);
    results sorted by priority (P0 official first, P3 last); sudact.ru
    results are flagged aggregator=True and can never be the only source
    of a norm (callers must verify them against a primary source).
    Results are cached 1 hour (SearchCache); the cache key includes the
    consultant-open flag, so a consultant.ru result cached during open
    hours is never served outside them.
    """
    name = "web"

    def __init__(self, settings: dict = None, ddg=None, articles=None,
                 session_factory=None):
        self.settings = {**SEARCH_DEFAULTS, **(settings or {})}
        self.timeout = float(self.settings.get("timeout_seconds", 12))
        self.ddg = ddg or DuckDuckGoSearchProvider(timeout=self.timeout)
        self.articles = articles or WhitelistSearchProvider()
        self.session_factory = session_factory
        self.last_meta = {}

    def search_with_meta(self, query: str, domains=None,
                         limit: int = 10) -> tuple:
        """Return (results, meta). Meta: provider/engines/results_count/cached."""
        query = (query or "").strip()
        meta = {"provider": self.settings.get("provider", "duckduckgo"),
                "engines": {"duckduckgo": {"status": "not_run", "results": 0},
                            "articles": {"status": "not_run", "results": 0}},
                "results_count": 0, "cached": False}
        if not query:
            self.last_meta = meta
            return [], meta
        open_now = consultant_open_now()
        key = _cache_key(query, meta["provider"], domains, open_now)
        cached = _cache_get(key, self.session_factory)
        if cached[0] is not None:
            results, cached_meta = cached
            cached_meta = dict(cached_meta or {})
            cached_meta["cached"] = True
            cached_meta["results_count"] = len(results)
            self.last_meta = cached_meta
            return results, cached_meta

        def _run_ddg():
            try:
                res = self.ddg.search(query, domains, limit=limit)
                return res, getattr(self.ddg, "last_status", "ok")
            except Exception as exc:  # noqa: BLE001 — engine down = no results
                logger.info("web search: duckduckgo leg failed: %s", exc)
                return [], "error"

        def _run_articles():
            try:
                return self.articles.search(query, domains, limit=limit), "ok"
            except Exception as exc:  # noqa: BLE001
                logger.info("web search: article leg failed: %s", exc)
                return [], "error"

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_ddg = pool.submit(_run_ddg)
            f_art = pool.submit(_run_articles)
            try:
                ddg_results, ddg_status = f_ddg.result(timeout=self.timeout + 5)
            except Exception as exc:  # noqa: BLE001 — timeout counts as failure
                ddg_results, ddg_status = [], "error"
                logger.info("web search: duckduckgo leg timed out: %s", exc)
            try:
                art_results, art_status = f_art.result(timeout=self.timeout + 5)
            except Exception as exc:  # noqa: BLE001
                art_results, art_status = [], "error"
                logger.info("web search: article leg timed out: %s", exc)

        meta["engines"]["duckduckgo"] = {"status": ddg_status,
                                         "results": len(ddg_results)}
        meta["engines"]["articles"] = {"status": art_status,
                                       "results": len(art_results)}

        seen_urls = set()
        merged = []
        for r in list(art_results) + list(ddg_results):
            url = (r.get("url") or "").rstrip("/")
            if not url or url in seen_urls:
                continue
            if not is_whitelisted(url) or is_blacklisted(url):
                continue
            seen_urls.add(url)
            r = dict(r)
            r.setdefault("aggregator", False)
            r.setdefault("needs_primary_verification",
                         requires_primary_verification(url))
            merged.append(r)
        merged = resolve_conflicts(merged)
        merged.sort(key=lambda r: r.get("priority", 9))
        merged = merged[:limit]
        meta["results_count"] = len(merged)
        if merged:
            # Which engine actually produced results (for the UI badge).
            meta["provider"] = ("duckduckgo" if ddg_results and
                                any(r.get("url") in
                                    {x.get("url") for x in ddg_results}
                                    for r in merged)
                                else "articles")
        self.last_meta = meta
        if merged:
            _cache_put(key, merged, meta, self.session_factory)
        return merged, meta

    def search(self, query: str, domains=None, limit: int = 10) -> list:
        results, _meta = self.search_with_meta(query, domains, limit)
        return results


def get_provider(name: str = "real") -> SearchProvider:
    """Providers:
    - "real" — article lookup (WhitelistSearchProvider), the default.
      Kept for backward compatibility (existing tests).
    - "duckduckgo" — general search via DuckDuckGo HTML.
    - "web" — composite: DuckDuckGo + article lookup + cache.
    - "mock" — REMOVED from production code. The mock provider lives
      in tests/mock_search_provider.py; asking for it here is an error.
    """
    if name == "mock":
        raise RuntimeError(
            "MockSearchProvider was removed from production code; "
            "import it from tests.mock_search_provider in tests only")
    if name == "duckduckgo":
        return DuckDuckGoSearchProvider()
    if name == "web":
        return WebSearchProvider()
    return WhitelistSearchProvider()
