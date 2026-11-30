"""Idea #25 — source health: whitelisted-domain probes, cache TTL,
admin endpoints. No test touches the network: the checker is stubbed.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app import source_health
from app.search import WHITELIST

MSK = ZoneInfo("Europe/Moscow")


# --- stub checkers ---------------------------------------------------

def stub_ok(domain, timeout=5.0):
    return 200, 42


def stub_mixed(domain, timeout=5.0):
    if domain == "pravo.gov.ru":
        return 503, 120
    if domain == "consultant.ru":
        raise ConnectionError("DNS failure")
    return 200, 10


@pytest.fixture(autouse=True)
def _clean_cache():
    source_health.reset_cache()
    yield
    source_health.reset_cache()


# --- checker logic ---------------------------------------------------

def test_check_domain_ok():
    r = source_health.check_domain("pravo.gov.ru", checker=stub_ok)
    assert r["status"] == "ok"
    assert r["http_status"] == 200
    assert r["latency_ms"] == 42
    assert r["domain"] == "pravo.gov.ru"
    assert r["url"] == "https://pravo.gov.ru/"
    assert r["tier"] == "P0"
    assert r["checked_at"]


def test_check_domain_http_5xx_is_fail():
    r = source_health.check_domain("pravo.gov.ru", checker=stub_mixed)
    assert r["status"] == "fail"
    assert r["http_status"] == 503


def test_check_domain_exception_is_fail_with_note():
    def raising(domain, timeout=5.0):
        raise ConnectionError("DNS failure")

    r = source_health.check_domain("vsrf.ru", checker=raising)
    assert r["status"] == "fail"
    assert r["http_status"] is None
    assert "ConnectionError" in (r["note"] or "")


def test_consultant_off_schedule_is_scheduled_not_fail():
    # Monday 10:00 MSK — outside the 20:00-24:00 weekday window.
    monday_morning = datetime(2026, 11, 30, 10, 0, tzinfo=MSK)
    r = source_health.check_domain("consultant.ru", checker=stub_mixed,
                                   now=monday_morning)
    assert r["status"] == "scheduled"
    assert "расписанию" in (r["note"] or "")


def test_consultant_on_schedule_failure_is_fail():
    # Monday 21:00 MSK — inside the window, a failure is a real failure.
    monday_evening = datetime(2026, 11, 30, 21, 0, tzinfo=MSK)
    r = source_health.check_domain("consultant.ru", checker=stub_mixed,
                                   now=monday_evening)
    assert r["status"] == "fail"


def test_consultant_weekend_failure_is_fail():
    # Saturday — open round the clock, so a failure counts.
    saturday = datetime(2026, 11, 28, 10, 0, tzinfo=MSK)
    r = source_health.check_domain("consultant.ru", checker=stub_mixed,
                                   now=saturday)
    assert r["status"] == "fail"


def test_is_consultant_open_schedule():
    assert source_health.is_consultant_open(
        datetime(2026, 11, 30, 20, 0, tzinfo=MSK)) is True   # Mon 20:00
    assert source_health.is_consultant_open(
        datetime(2026, 11, 30, 19, 59, tzinfo=MSK)) is False  # Mon 19:59
    assert source_health.is_consultant_open(
        datetime(2026, 11, 28, 3, 0, tzinfo=MSK)) is True    # Sat 03:00
    assert source_health.is_consultant_open(
        datetime(2026, 11, 29, 3, 0, tzinfo=MSK)) is True    # Sun 03:00


def test_tier_of_all_priorities():
    assert source_health.tier_of("pravo.gov.ru") == "P0"
    assert source_health.tier_of("vsrf.ru") == "P1"
    assert source_health.tier_of("sudact.ru") == "P2"
    assert source_health.tier_of("consultant.ru") == "P3"
    assert source_health.tier_of("example.com") == "P?"


def test_check_all_covers_whitelist_p0_first():
    results = source_health.check_all(checker=stub_ok)
    assert [r["domain"] for r in results] == sorted(
        WHITELIST, key=lambda d: (source_health.PRIORITY.get(d, 9), d))
    assert all(r["status"] == "ok" for r in results)
    assert results[0]["tier"] == "P0"


# --- cache / TTL -----------------------------------------------------

def test_cache_serves_second_call_without_recheck():
    calls = {"n": 0}

    def counting(domain, timeout=5.0):
        calls["n"] += 1
        return 200, 1

    first = source_health.get_cached_health(checker=counting)
    assert first["cached"] is False
    assert calls["n"] == len(WHITELIST)
    second = source_health.get_cached_health(checker=counting)
    assert second["cached"] is True
    assert calls["n"] == len(WHITELIST)  # no second probe
    assert second["sources"] == first["sources"]


def test_cache_ttl_expires():
    source_health.get_cached_health(checker=stub_ok)
    # Age the cache past the TTL.
    source_health._CACHE["checked_at"] = (
        datetime.now(timezone.utc)
        - timedelta(seconds=source_health.CACHE_TTL_SECONDS + 1))
    calls = {"n": 0}

    def counting(domain, timeout=5.0):
        calls["n"] += 1
        return 200, 1

    result = source_health.get_cached_health(checker=counting)
    assert result["cached"] is False
    assert calls["n"] == len(WHITELIST)


def test_refresh_forces_recheck_and_summary():
    source_health.get_cached_health(checker=stub_ok)
    result = source_health.refresh_health(checker=stub_mixed)
    assert result["cached"] is False
    assert "pravo.gov.ru" in result["failed"]
    assert result["summary"]["fail"] >= 1
    assert result["summary"]["p0_failed"] == ["pravo.gov.ru"]
    assert result["summary"]["total"] == len(WHITELIST)


# --- endpoints -------------------------------------------------------

def test_source_health_requires_auth(client):
    r = client.get("/api/admin/source-health")
    assert r.status_code == 401, r.text


def test_source_health_forbidden_for_user(client, user_headers):
    headers, _email = user_headers
    r = client.get("/api/admin/source-health", headers=headers)
    assert r.status_code == 403, r.text


def test_source_health_admin_200(client, admin_headers, monkeypatch):
    monkeypatch.setattr(source_health, "_default_checker",
                        lambda domain, timeout=5.0: (200, 5))
    r = client.get("/api/admin/source-health", headers=admin_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["total"] == len(WHITELIST)
    assert body["summary"]["ok"] == len(WHITELIST)
    assert body["failed"] == []
    assert body["checked_at"]
    domains = {s["domain"] for s in body["sources"]}
    assert domains == set(WHITELIST)
    assert all(s["status"] == "ok" for s in body["sources"])


def test_source_health_refresh_admin_200_and_updates_cache(
        client, admin_headers, monkeypatch):
    monkeypatch.setattr(source_health, "_default_checker",
                        lambda domain, timeout=5.0: (200, 5))
    r = client.post("/api/admin/source-health/refresh",
                    headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["cached"] is False
    # A second GET now serves the refreshed cache.
    r2 = client.get("/api/admin/source-health", headers=admin_headers)
    assert r2.status_code == 200
    assert r2.json()["cached"] is True


def test_source_health_refresh_forbidden_for_user(client, user_headers):
    headers, _email = user_headers
    r = client.post("/api/admin/source-health/refresh", headers=headers)
    assert r.status_code == 403, r.text


def test_source_health_refresh_requires_auth(client):
    r = client.post("/api/admin/source-health/refresh")
    assert r.status_code == 401, r.text
