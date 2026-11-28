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
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false").lower() == "true"
ENV = os.environ.get("ENV", "dev")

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
