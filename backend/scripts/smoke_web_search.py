"""Live smoke test for real web search (NOT part of pytest).

Runs 3 real queries through WebSearchProvider and prints what came back:
domain, title, snippet. No mocks, real network.

Usage (from backend/):
    DATABASE_URL=sqlite:////tmp/smoke_search.db \
    python scripts/smoke_web_search.py

Expected in this sandbox (2026-11-28, egress proxy):
- DuckDuckGo HTML returns a bot-check page (HTTP 202 + anomaly) -> the
  provider reports status "challenge" and yields no DDG results.
- pravo.gov.ru times out from the sandbox egress -> article leg falls
  back to ConsultantPlus open sections (weekends: open round the clock).
- ConsultantPlus site search + article extraction return REAL article
  texts; the ЖК 155 snippet must say the payment is due by the 15th
  (not the 10th — the old pre-01.03.2026 wording).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/smoke_search.db")
os.environ.setdefault("JWT_SECRET", "smoke-test-jwt-secret-that-is-long-enough")
os.environ.setdefault("DOWNLOAD_SECRET", "smoke-test-download-secret-long-enough")
os.environ.setdefault("OPENROUTER_API_KEY", "")
# This sandbox sits behind an egress proxy whose resolver answers the
# gateway address for EVERY host, so the fetcher's public-DNS check can
# never pass here. The documented opt-in for proxied deployments
# (LAWYERAI_FETCHER_TRUST_PROXY_DNS=1, see app/fetcher.py) applies:
# traffic goes only to the configured proxy, whitelist still enforced.
os.environ.setdefault("LAWYERAI_FETCHER_TRUST_PROXY_DNS", "1")

import app.models  # noqa: E402,F401  (registers all tables for create_all)
from app.db import Base, engine  # noqa: E402
from app.search import (  # noqa: E402
    WebSearchProvider, is_whitelisted, consultant_open_now)

QUERIES = [
    "ЖК ст 155 оплата коммунальных услуг до 15",
    "госпошлина ст 333.19 НК 2024",
    "ТК ст 81 увольнение по инициативе работодателя",
]


def main():
    Base.metadata.create_all(bind=engine)
    print(f"ConsultantPlus open now: {consultant_open_now()}")
    provider = WebSearchProvider()
    all_ok = True
    for q in QUERIES:
        print(f"\n=== {q} ===")
        results, meta = provider.search_with_meta(q, limit=10)
        print(f"meta: provider={meta['provider']} "
              f"results={meta['results_count']} cached={meta['cached']}")
        for eng, info in meta.get("engines", {}).items():
            print(f"  engine {eng}: status={info['status']} "
                  f"results={info['results']}")
        if not results:
            print("  (no results)")
            all_ok = False
            continue
        for r in results:
            url = r.get("url", "")
            if not is_whitelisted(url):
                print(f"  !! NON-WHITELIST RESULT: {url}")
                all_ok = False
            print(f"  - [{r.get('source')}] {r.get('title')}")
            print(f"    {url}")
            print(f"    snippet: {(r.get('snippet') or '')[:200]}")
        if "155" in q:
            joined = " ".join(r.get("snippet", "") for r in results)
            # Current wording (ФЗ-177, in force 01.03.2026): payment is due
            # by the 15th ("пятнадцатого числа"), NOT the 10th ("десятого").
            if "пятнадцатого" in joined and "десятого" not in joined:
                print("  CHECK: ЖК 155 snippet says payment by the 15th: OK")
            else:
                print("  CHECK: ЖК 155 snippet does NOT say 15th "
                      "(or still says 10th)")
                all_ok = False
    print("\nSMOKE:", "OK" if all_ok else "PROBLEMS FOUND")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
