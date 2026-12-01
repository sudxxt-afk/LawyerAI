"""Central config: loads backend/.env, exposes secrets with strict checks.

No secret ever has a usable default. JWT_SECRET / DOWNLOAD_SECRET must be
set and >= 32 chars, otherwise the app refuses to start (C-01, C-07).
"""
import os

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
load_dotenv()  # also honour CWD .env / real environment


def _required_secret(name: str) -> str:
    value = os.environ.get(name, "")
    if not value or len(value) < 32:
        raise RuntimeError(f"{name} must be set to a random string >= 32 chars")
    return value


def jwt_secret() -> str:
    return _required_secret("JWT_SECRET")


def download_secret() -> str:
    return _required_secret("DOWNLOAD_SECRET")


def billing_webhook_secret() -> str:
    return os.environ.get("BILLING_WEBHOOK_SECRET", "")


DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./lawyerai.db")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
OPENROUTER_API_BASE = os.environ.get("OPENROUTER_API_BASE",
                                     "https://openrouter.ai/api/v1")
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "deepseek/deepseek-chat-v3.1")
OPENROUTER_LAWYER_MODEL = os.environ.get("OPENROUTER_LAWYER_MODEL", OPENROUTER_MODEL)
OPENROUTER_CHEAP_MODEL = os.environ.get("OPENROUTER_CHEAP_MODEL",
                                        "deepseek/deepseek-v4.1-flash")

# HyDE (Hypothetical Document Embeddings, см. app/rag.py): включён по
# умолчанию, но реально работает, только когда LLM доступен (есть
# OPENROUTER_API_KEY, не mock-режим). Kill-switch на каждый запрос —
# LAWYERAI_DISABLE_HYDE=1 (см. rag.hyde_available).
HYDE_ENABLED = os.environ.get("HYDE_ENABLED", "true").lower() == "true"

# Meilisearch (поиск только по каталогу шаблонов; база знаний,
# /lawyer/search и чат юриста — только RAG). Выключен по
# умолчанию: Meili считается включённым, только когда
# MEILISEARCH_ENABLED=true И задан MEILISEARCH_URL
# (см. meili_search.meili_enabled()). Без ноды бэкенд работает
# на обычном гибридном поиске (backend/app/search.py).
MEILISEARCH_URL = os.environ.get("MEILISEARCH_URL", "")
MEILISEARCH_API_KEY = os.environ.get("MEILISEARCH_API_KEY", "")
MEILISEARCH_INDEX_PREFIX = os.environ.get("MEILISEARCH_INDEX_PREFIX",
                                          "lawyerai")
MEILISEARCH_ENABLED = os.environ.get("MEILISEARCH_ENABLED",
                                     "false").lower() == "true"


def meilisearch_url() -> str:
    return MEILISEARCH_URL


def meilisearch_api_key() -> str:
    return MEILISEARCH_API_KEY


def meilisearch_index_prefix() -> str:
    return MEILISEARCH_INDEX_PREFIX


COOKIE_SECURE = os.environ.get(
    "COOKIE_SECURE",
    # M-S6: the auth cookie defaults to Secure in production (ENV
    # defaults to "prod" below); an explicit COOKIE_SECURE env value
    # still wins. Dev keeps the old default (false) so http://localhost
    # logins keep working.
    "true" if os.environ.get("ENV", "prod") == "prod" else "false"
).lower() == "true"
# Fail closed: without an explicit ENV the app runs as production.
# "dev" enables the mock billing provider and the demo user, so it must
# never be the default of a forgotten deploy.
ENV = os.environ.get("ENV", "prod")

# SMTP (outbound mail: password reset). Everything comes from env;
# without these, password reset honestly returns 503 (see mail.py).
SMTP_HOST = os.environ.get("SMTP_HOST", "")
try:
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587") or 587)
except ValueError:
    SMTP_PORT = 587
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", "") or SMTP_USER
SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "true").lower() == "true"

# Redis for rate limits / login lockout (IDEAS.md #3/#28). Empty =
# in-memory fallback (previous behaviour). In docker-compose the
# redis service is reachable as redis://redis:6379/0; locally use
# redis://127.0.0.1:6379/0. The URL may carry a password
# (redis://:pass@host:6379/0); it is never logged in full, only the
# part after '@' (see rate_store._try_redis_store).
REDIS_URL = os.environ.get("REDIS_URL", "")

# ClamAV (IDEAS.md #4/#32): antivirus scan of uploads. Disabled by
# default — uploads behave as before and no daemon is contacted.
# Enable with CLAMAV_ENABLED=true and a running clamd: locally the
# packaged daemon (TCP 127.0.0.1:3310 or its unix socket
# /run/clamav/clamd.ctl), in docker-compose the `clamav` service
# behind the `antivirus` profile (host `clamav`, port 3310).
# CLAMAV_SOCKET, when set, wins over CLAMAV_HOST/CLAMAV_PORT.
# When enabled but the daemon is down, uploads fail closed (503).
CLAMAV_ENABLED = os.environ.get("CLAMAV_ENABLED", "false").lower() == "true"
CLAMAV_HOST = os.environ.get("CLAMAV_HOST", "127.0.0.1")
try:
    CLAMAV_PORT = int(os.environ.get("CLAMAV_PORT", "3310") or 3310)
except ValueError:
    CLAMAV_PORT = 3310
CLAMAV_SOCKET = os.environ.get("CLAMAV_SOCKET", "")
try:
    CLAMAV_TIMEOUT_S = float(os.environ.get("CLAMAV_TIMEOUT_S", "30") or 30)
except ValueError:
    CLAMAV_TIMEOUT_S = 30.0

# IPs of reverse proxies allowed to set X-Forwarded-For (H-NEW-2).
# Empty by default: X-Forwarded-For is then ignored entirely and the
# direct TCP peer (request.client.host) is used for rate limits and
# lockout, so the header cannot be forged to evade them. Set this ONLY
# to the real proxy IPs when the app runs behind a trusted proxy, and
# run uvicorn with --proxy-headers --forwarded-allow-ips=<same list>.
TRUSTED_PROXY_IPS = frozenset(
    ip.strip() for ip in os.environ.get("TRUSTED_PROXY_IPS", "").split(",")
    if ip.strip())


def client_ip(request) -> str:
    """Client IP for rate limiting / lockout (H-NEW-2).

    X-Forwarded-For is honoured ONLY when the direct peer is a trusted
    proxy; otherwise the direct peer address is used.
    """
    direct = request.client.host if getattr(request, "client", None) else ""
    if direct and direct in TRUSTED_PROXY_IPS:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return direct
