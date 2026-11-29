"""SSRF-safe fetcher for the whitelist (H-02).

- Only https (http allowed only for pravo.gov.ru, fixed list).
- Host must be in the whitelist. Subdomains of a whitelisted domain are
  DELIBERATELY allowed (e.g. publication.pravo.gov.ru, bsr.sudrf.ru) —
  the old docstring said "exactly in the whitelist", the code always
  allowed subdomains; the docstring now matches the code (V-25).
- DNS is resolved first; private / loopback / link-local / reserved IPs
  are blocked (prevents 169.254.169.254, localhost, LAN).
- Timeout 10 s, body max 2 MB, max 5 URLs per request, no redirects
  outside the whitelist.

Known residual risk (V-25, TOCTOU / DNS rebinding): the host IP is checked
once in resolve_host_is_public, then httpx resolves the hostname again when
connecting, so a hostile DNS could in theory return a different (private)
address on the second lookup. Mitigations in place: the whitelist only
contains well-known public domains, redirects are re-validated, and the
connection goes through the environment egress proxy when one is set
(HTTPS_PROXY/HTTP_PROXY, honoured explicitly with trust_env=False so a
malformed NO_PROXY entry cannot break proxy parsing). Fully pinning the
connection to the checked IP would require a custom transport; that is
documented here as an accepted residual risk, not silently fixed.

HTTP client: httpx with trust_env=False and the proxy taken explicitly from
the environment (never logged — the proxy URL may contain credentials),
verifying TLS against the system CA bundle when present (the sandbox
egress proxy terminates TLS with a locally-trusted CA that certifi does
not know). Without a proxy in the environment the client connects
directly with the default verification.
"""
import ipaddress
import os
import socket

import httpx

from .search import WHITELIST

HTTP_ALLOWED_HOSTS = {"pravo.gov.ru", "publication.pravo.gov.ru"}
MAX_BODY_BYTES = 2 * 1024 * 1024
TIMEOUT_SECONDS = 10
# LOW: redirect recursion was unbounded (each hop a fresh 10 s timeout,
# recursion until Python's recursion limit). 5 hops max, same as browsers.
MAX_REDIRECTS = 5
SYSTEM_CA_BUNDLE = "/etc/ssl/certs/ca-certificates.crt"

# Deployments whose DNS is intercepted (this sandbox's resolver answers the
# egress-gateway address 198.18.x.x for EVERY host) can never pass the
# public-IP check, even for public hosts. When an egress proxy is configured
# AND the operator explicitly opts in with LAWYERAI_FETCHER_TRUST_PROXY_DNS=1,
# the DNS check is skipped: our process then connects only to the configured
# proxy (a trusted endpoint), which resolves the target itself. The whitelist
# and scheme checks still apply. Default: off — direct connections are
# always DNS-checked.
TRUST_PROXY_DNS = os.environ.get("LAWYERAI_FETCHER_TRUST_PROXY_DNS") == "1"


def _proxy_configured() -> bool:
    return bool(os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY"))


def _client(timeout: float) -> httpx.Client:
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY") or None
    verify = SYSTEM_CA_BUNDLE if os.path.exists(SYSTEM_CA_BUNDLE) else True
    return httpx.Client(timeout=timeout, follow_redirects=False,
                        headers={"User-Agent": "LawyerAI-bot/1.0"},
                        trust_env=False, proxy=proxy, verify=verify)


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
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if parsed.scheme == "https":
        pass
    elif parsed.scheme == "http" and host in HTTP_ALLOWED_HOSTS:
        pass
    else:
        return False
    if not any(host == d or host.endswith("." + d) for d in WHITELIST):
        return False
    if TRUST_PROXY_DNS and _proxy_configured():
        # Proxied deployment with operator opt-in (see above): the proxy,
        # not this process, resolves the target host.
        return True
    return resolve_host_is_public(host)


def fetch_url(url: str, timeout: float = TIMEOUT_SECONDS,
              _redirects: int = 0) -> str:
    """Fetch one whitelisted URL, return text (max 2 MB). Raises on failure.

    The body is read in 64 KB chunks and the stream is closed as soon as
    the 2 MB cap is reached — a huge response never lands in memory whole
    (the old code did resp.content[:MAX_BODY_BYTES], i.e. downloaded
    everything first). Redirects are followed at most MAX_REDIRECTS
    times (each hop re-validated against the whitelist by is_fetchable).
    """
    if _redirects > MAX_REDIRECTS:
        raise ValueError("Too many redirects")
    if not is_fetchable(url):
        raise ValueError(f"URL not allowed: {url}")
    with _client(timeout) as client:
        with client.stream("GET", url) as resp:
            if resp.status_code in (301, 302, 307, 308):
                location = resp.headers.get("location", "")
                if not location or not is_fetchable(location):
                    raise ValueError("Redirect outside whitelist")
                resp.close()
                return fetch_url(location, timeout=timeout,
                                 _redirects=_redirects + 1)
            resp.raise_for_status()
            chunks = []
            total = 0
            for chunk in resp.iter_bytes(64 * 1024):
                if not chunk:
                    continue
                room = MAX_BODY_BYTES - total
                if room <= 0:
                    break
                chunks.append(chunk[:room])
                total += len(chunk[:room])
                if total >= MAX_BODY_BYTES:
                    break
            content = b"".join(chunks)
        return content.decode(resp.encoding or "utf-8", errors="ignore")
