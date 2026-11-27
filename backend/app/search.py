"""Whitelist-only search provider interface + mock provider (plan 8).

Priority: P0 — official texts (pravo.gov.ru, vsrf.ru, ...); P3 — open
sections of ConsultantPlus (consultant.ru, free texts on schedule:
weekdays 20:00-24:00 MSK, weekends round the clock; if unavailable by
schedule the fragment is simply not used, the paywall is NEVER bypassed)
and Garant (base.garant.ru, codes open permanently). P0 wins on conflict.
Both P3 sources can be toggled in admin settings (search.consultant_enabled,
search.garant_enabled).
"""
from urllib.parse import urlparse

WHITELIST = [
    "pravo.gov.ru", "publication.pravo.gov.ru", "vsrf.ru", "ksrf.ru",
    "sudact.ru", "kad.arbitr.ru", "nalog.gov.ru", "rostrud.gov.ru",
    "rospotrebnadzor.ru", "cbr.ru", "mintrud.gov.ru", "duma.gov.ru",
    "government.ru",
    # P3 — open sections only, never bypassing the paywall
    "consultant.ru", "garant.ru", "base.garant.ru",
]

# priority: lower number = higher priority
PRIORITY = {
    "pravo.gov.ru": 0, "publication.pravo.gov.ru": 0, "vsrf.ru": 0,
    "ksrf.ru": 0, "sudact.ru": 1, "kad.arbitr.ru": 1, "nalog.gov.ru": 1,
    "rostrud.gov.ru": 1, "rospotrebnadzor.ru": 1, "cbr.ru": 1,
    "mintrud.gov.ru": 1, "duma.gov.ru": 1, "government.ru": 1,
    "consultant.ru": 3, "garant.ru": 3, "base.garant.ru": 3,
}

P3_HOSTS = {"consultant.ru", "garant.ru", "base.garant.ru"}


def is_whitelisted(url: str) -> bool:
    try:
        host = urlparse(url).netloc.lower().lstrip("www.")
    except Exception:
        return False
    return any(host == d or host.endswith("." + d) for d in WHITELIST)


def priority_of(url: str) -> int:
    try:
        host = urlparse(url).netloc.lower().lstrip("www.")
    except Exception:
        return 9
    for domain, prio in PRIORITY.items():
        if host == domain or host.endswith("." + domain):
            return prio
    return 9


def is_p3(url: str) -> bool:
    try:
        host = urlparse(url).netloc.lower().lstrip("www.")
    except Exception:
        return False
    return any(host == d or host.endswith("." + d) for d in P3_HOSTS)


class SearchProvider:
    """Interface: search(query, domains=None) -> list of result dicts."""
    name = "base"

    def search(self, query: str, domains=None, limit: int = 10) -> list:
        raise NotImplementedError


class MockSearchProvider(SearchProvider):
    """Mock provider: returns local KB hits as web-search results."""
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
            })
        results.sort(key=lambda r: r.get("priority", 9))
        return results


def get_provider(name: str = "mock") -> SearchProvider:
    if name == "mock":
        return MockSearchProvider()
    return MockSearchProvider()
