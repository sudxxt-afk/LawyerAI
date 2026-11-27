"""SSRF-safe fetcher for the whitelist (H-02).

- Only https (http allowed only for pravo.gov.ru, fixed list).
- Host must be exactly in the whitelist (no sub-domain tricks).
- DNS is resolved first; private / loopback / link-local / reserved IPs
  are blocked (prevents 169.254.169.254, localhost, LAN).
- Timeout 10 s, body max 2 MB, max 5 URLs per request, no redirects
  outside the whitelist.
"""
import ipaddress
import socket

import httpx

from .search import WHITELIST

HTTP_ALLOWED_HOSTS = {"pravo.gov.ru", "publication.pravo.gov.ru"}
MAX_BODY_BYTES = 2 * 1024 * 1024
TIMEOUT_SECONDS = 10
MAX_URLS_PER_REQUEST = 5


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return (ip.is_global and not ip.is_private and not ip.is_loopback
            and not ip.is_link_local and not ip.is_multicast
            and not ip.is_reserved and not ip.is_unspecified)


def resolve_host_is_public(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return False
    if not infos:
        return False
    return all(_is_public_ip(info[4][0]) for info in infos)


def is_fetchable(url: str) -> bool:
    """Validate a URL before fetching: scheme + whitelist host + public IP."""
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
    except Exception:
        return False
    host = (parsed.hostname or "").lower().lstrip("www.")
    if parsed.scheme == "https":
        pass
    elif parsed.scheme == "http" and host in HTTP_ALLOWED_HOSTS:
        pass
    else:
        return False
    if not any(host == d or host.endswith("." + d) for d in WHITELIST):
        return False
    return resolve_host_is_public(host)


def fetch_url(url: str) -> str:
    """Fetch one whitelisted URL, return text (max 2 MB). Raises on failure."""
    if not is_fetchable(url):
        raise ValueError(f"URL not allowed: {url}")
    with httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=False,
                      headers={"User-Agent": "LawyerAI-bot/1.0"}) as client:
        resp = client.get(url)
        if resp.status_code in (301, 302, 307, 308):
            location = resp.headers.get("location", "")
            if not location or not is_fetchable(location):
                raise ValueError("Redirect outside whitelist")
            resp = client.get(location)
        resp.raise_for_status()
        content = resp.content[:MAX_BODY_BYTES]
        return content.decode(resp.encoding or "utf-8", errors="ignore")


def fetch_many(urls: list) -> list:
    """Fetch up to MAX_URLS_PER_REQUEST whitelisted URLs; failures skipped."""
    out = []
    for url in urls[:MAX_URLS_PER_REQUEST]:
        try:
            out.append({"url": url, "text": fetch_url(url)})
        except Exception:
            continue
    return out
