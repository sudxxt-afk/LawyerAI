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

# Elasticsearch (поиск по базе знаний и шаблонам). Выключен по
# умолчанию: ES считается включённым, только когда
# ELASTICSEARCH_ENABLED=true И задан ELASTICSEARCH_URL
# (см. elasticsearch_enabled() ниже). Без ноды бэкенд работает
# на обычном гибридном поиске (backend/app/search.py).
ELASTICSEARCH_URL = os.environ.get("ELASTICSEARCH_URL", "")
ELASTICSEARCH_API_KEY = os.environ.get("ELASTICSEARCH_API_KEY", "")
ELASTICSEARCH_USERNAME = os.environ.get("ELASTICSEARCH_USERNAME", "")
ELASTICSEARCH_PASSWORD = os.environ.get("ELASTICSEARCH_PASSWORD", "")
ELASTICSEARCH_INDEX_PREFIX = os.environ.get("ELASTICSEARCH_INDEX_PREFIX",
                                            "lawyerai")
ELASTICSEARCH_ENABLED = os.environ.get("ELASTICSEARCH_ENABLED",
                                       "false").lower() == "true"


def elasticsearch_url() -> str:
    return ELASTICSEARCH_URL


def elasticsearch_api_key() -> str:
    return ELASTICSEARCH_API_KEY


def elasticsearch_username() -> str:
    return ELASTICSEARCH_USERNAME


def elasticsearch_password() -> str:
    return ELASTICSEARCH_PASSWORD


def elasticsearch_index_prefix() -> str:
    return ELASTICSEARCH_INDEX_PREFIX


def elasticsearch_enabled() -> bool:
    """ES включён только когда ELASTICSEARCH_ENABLED=true И задан URL."""
    return ELASTICSEARCH_ENABLED and bool(ELASTICSEARCH_URL)
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false").lower() == "true"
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
