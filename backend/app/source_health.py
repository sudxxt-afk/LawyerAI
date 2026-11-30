"""Health checks for the whitelisted legal sources (idea #25).

The lawyer answers are built only from whitelisted domains
(``backend/app/search.py``: WHITELIST). If a P0 source goes down,
RAG/web search silently degrades and nobody notices. This module
probes every whitelisted domain with a plain HEAD (GET fallback) and
reports {domain, url, status, http_status, latency_ms, checked_at}.

Statuses:
- ``ok`` — the host answered 2xx/3xx within the timeout;
- ``fail`` — no answer, a 4xx/5xx, or the request raised;
- ``scheduled`` — consultant.ru only: its open texts are available on
  schedule (weekdays 20:00-24:00 MSK, weekends round the clock), so
  unavailability outside the schedule is NOT a P0 incident, it is
  marked separately with a note.

Results are cached in memory with a ~15 minute TTL; the checker is
injectable (``checker`` parameter) so tests never touch the network.
Standard library only — no new dependencies.
"""
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .search import PRIORITY, WHITELIST

CACHE_TTL_SECONDS = 15 * 60
CHECK_TIMEOUT_SECONDS = 5.0

# ConsultantPlus open texts: weekdays 20:00-24:00 MSK, weekends round
# the clock (see backend/app/search.py module docstring).
CONSULTANT_HOST = "consultant.ru"
CONSULTANT_SCHEDULE_NOTE = (
    "Открытые тексты ConsultantPlus доступны по расписанию: "
    "будни 20:00–24:00 МСК, выходные круглосуточно. "
    "Недоступность вне расписания — не авария."
)
MSK = ZoneInfo("Europe/Moscow")

# Module-level cache: {"checked_at": datetime|None, "results": list|None}
_CACHE = {"checked_at": None, "results": None}


def tier_of(domain: str) -> str:
    """P0/P1/P3 label from the search priority map (P3 = reference systems)."""
    prio = PRIORITY.get(domain, 9)
    return {0: "P0", 1: "P1", 2: "P2", 3: "P3"}.get(prio, "P?")


def is_consultant_open(now: datetime | None = None) -> bool:
    """True when consultant.ru open texts are available by schedule."""
    now = now or datetime.now(MSK)
    now = now.astimezone(MSK)
    if now.weekday() >= 5:  # Saturday, Sunday
        return True
    return 20 <= now.hour < 24


def _default_checker(domain: str, timeout: float = CHECK_TIMEOUT_SECONDS):
    """Probe one domain. Returns (http_status, latency_ms).

    HEAD first; some servers reject HEAD (405/501) — fall back to GET.
    Any URLError/OSError/timeout propagates as an exception; the caller
    turns it into a ``fail`` result.
    """
    url = f"https://{domain}/"
    start = time.monotonic()
    try:
        req = urllib.request.Request(
            url, method="HEAD", headers={"User-Agent": "LawyerAI-health/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
    except urllib.error.HTTPError as e:
        if e.code in (405, 501):
            req = urllib.request.Request(
                url, method="GET",
                headers={"User-Agent": "LawyerAI-health/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                resp.read(1)  # one byte is enough to know it answers
                status = resp.status
        else:
            status = e.code
    latency_ms = int((time.monotonic() - start) * 1000)
    return status, latency_ms


def check_domain(domain: str, checker=None,
                 timeout: float = CHECK_TIMEOUT_SECONDS,
                 now: datetime | None = None) -> dict:
    """Check a single domain. ``checker(domain)`` must return
    (http_status, latency_ms) or raise; the default checker does a
    real HEAD/GET probe. ``now`` is injectable for the schedule rule."""
    checked_at = datetime.now(timezone.utc)
    result = {
        "domain": domain,
        "url": f"https://{domain}/",
        "status": "fail",
        "http_status": None,
        "latency_ms": None,
        "priority": PRIORITY.get(domain, 9),
        "tier": tier_of(domain),
        "checked_at": checked_at.isoformat(),
        "note": None,
    }
    check = checker or _default_checker
    try:
        http_status, latency_ms = check(domain, timeout)
    except Exception as exc:  # network down, DNS failure, timeout, ...
        result["http_status"] = None
        result["latency_ms"] = None
        result["note"] = f"{type(exc).__name__}: {exc}"
    else:
        result["http_status"] = http_status
        result["latency_ms"] = latency_ms
        result["status"] = "ok" if 200 <= http_status < 400 else "fail"
    if result["status"] == "fail" and domain == CONSULTANT_HOST \
            and not is_consultant_open(now):
        # Not an incident: the open texts are simply off-schedule.
        result["status"] = "scheduled"
        result["note"] = CONSULTANT_SCHEDULE_NOTE
    return result


def check_all(checker=None, timeout: float = CHECK_TIMEOUT_SECONDS,
              now: datetime | None = None) -> list:
    """Check every whitelisted domain, P0 first."""
    domains = sorted(WHITELIST, key=lambda d: (PRIORITY.get(d, 9), d))
    return [check_domain(d, checker=checker, timeout=timeout, now=now)
            for d in domains]


def get_cached_health(checker=None, force: bool = False,
                      now: datetime | None = None) -> dict:
    """Health snapshot from the in-memory cache (TTL ~15 min).

    On a cold cache — or when ``force`` is set — runs a fresh check.
    Returns {"checked_at", "cached", "sources", "failed", "summary"}.
    """
    checked_at = _CACHE["checked_at"]
    fresh = (
        checked_at is not None
        and _CACHE["results"] is not None
        and (datetime.now(timezone.utc) - checked_at).total_seconds()
        < CACHE_TTL_SECONDS
    )
    if force or not fresh:
        results = check_all(checker=checker, now=now)
        _CACHE["results"] = results
        _CACHE["checked_at"] = datetime.now(timezone.utc)
        cached = False
    else:
        results = _CACHE["results"]
        cached = True
    failed = [r for r in results if r["status"] == "fail"]
    p0_failed = [r for r in failed if r["tier"] == "P0"]
    return {
        "checked_at": _CACHE["checked_at"].isoformat(),
        "cached": cached,
        "sources": results,
        "failed": [r["domain"] for r in failed],
        "summary": {
            "total": len(results),
            "ok": sum(1 for r in results if r["status"] == "ok"),
            "fail": len(failed),
            "scheduled": sum(1 for r in results
                             if r["status"] == "scheduled"),
            "p0_failed": [r["domain"] for r in p0_failed],
        },
    }


def refresh_health(checker=None, now: datetime | None = None) -> dict:
    """Force a fresh check and update the cache."""
    return get_cached_health(checker=checker, force=True, now=now)


def reset_cache() -> None:
    """Test helper: drop the cached snapshot."""
    _CACHE["checked_at"] = None
    _CACHE["results"] = None
