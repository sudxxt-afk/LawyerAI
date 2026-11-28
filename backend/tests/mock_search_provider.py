"""Mock web-search provider — TESTS ONLY.

Moved out of app/search.py: production code must never be able to serve
local KB hits disguised as web-search results. Tests that need a
deterministic provider import this class directly.
"""
from urllib.parse import urlparse

from app.rag import get_kb
from app.search import (SearchProvider, is_whitelisted, priority_of,
                        requires_primary_verification)


class MockSearchProvider(SearchProvider):
    """Returns local KB hits as web-search results (tests only)."""

    name = "mock"

    def __init__(self, kb=None):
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
        return results
