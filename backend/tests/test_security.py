"""Security headers, CORS, SSRF fetcher, search whitelist."""
from app.fetcher import is_fetchable
from app.search import WHITELIST


def test_security_headers(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "max-age=31536000" in r.headers["strict-transport-security"]


def test_cors_evil_origin_not_reflected(client):
    r = client.get("/api/tariffs",
                   headers={"Origin": "https://evil.example"})
    assert r.headers.get("access-control-allow-origin") != "https://evil.example"


def test_whitelist_includes_p3_sources():
    assert "consultant.ru" in WHITELIST
    assert "base.garant.ru" in WHITELIST
    assert "garant.ru" in WHITELIST
    assert "pravo.gov.ru" in WHITELIST


def test_fetcher_blocks_private_and_nonwhitelist(monkeypatch):
    import app.fetcher as fetcher

    # no DNS needed for these: they fail before resolution
    assert is_fetchable("http://169.254.169.254/latest/meta-data/") is False
    assert is_fetchable("http://localhost:8000/admin") is False
    assert is_fetchable("http://127.0.0.1:8000/health") is False
    assert is_fetchable("https://evil.example/x") is False
    assert is_fetchable("ftp://pravo.gov.ru/x") is False
    # http is allowed only for pravo.gov.ru, with a public IP
    monkeypatch.setattr(fetcher, "resolve_host_is_public", lambda host: True)
    assert is_fetchable("http://pravo.gov.ru/x") is True


def test_fetcher_allows_whitelisted_https(monkeypatch):
    import app.fetcher as fetcher

    monkeypatch.setattr(fetcher, "resolve_host_is_public", lambda host: True)
    assert is_fetchable("https://pravo.gov.ru/x") is True
    assert is_fetchable("https://consultant.ru/document/x") is True
    assert is_fetchable("https://base.garant.ru/x") is True
    monkeypatch.setattr(fetcher, "resolve_host_is_public", lambda host: False)
    assert is_fetchable("https://pravo.gov.ru/x") is False


def test_search_endpoint(client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/lawyer/search",
                    json={"query": "увольнение ст 81"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["results"]
    assert "consultant.ru" in r.json()["whitelist"]
    assert "p3" in r.json()
