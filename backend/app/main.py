"""LawyerAI API entrypoint.

Security: CSP + security headers (C-03), exact-origin CORS (H-03),
Redis-backed rate limits with in-memory fallback (IDEAS.md #3/#28):
100 req/min per IP, 5 logins/min, 3 registrations/hour, 5
password-reset requests/hour, 10 reset submissions/hour. RAG index is
warmed once at startup (lifespan, P0), never rebuilt per request.
"""
import logging
import math
import os
import time
from contextlib import asynccontextmanager
from decimal import Decimal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .db import Base, SessionLocal, engine, ensure_schema
from .logging_config import setup_logging
from .metrics import metrics_middleware
from .rate_store import get_rate_store
from .routers import (admin, alimony, attachments, auth, backups, billing, cases, chats, deadlines,
                      documents, export, gosposhlina, indexation208,
                      interest395, limitation, metrics, review, salary_delay,
                      search, settings, templates, zpp_penalty)

setup_logging()
logger = logging.getLogger("lawyerai")

ALLOWED_METHODS = ["GET", "POST", "PATCH", "DELETE"]
ALLOWED_HEADERS = ["Authorization", "Content-Type", "X-Requested-With"]

# --- rate limiting (Redis-backed, in-memory fallback; IDEAS.md #28) ---
# Limits and windows are unchanged from the old in-memory version; only
# the storage moved to rate_store.get_rate_store().allow().
GLOBAL_LIMIT = (int(os.environ.get("RATE_GLOBAL_N", "100")), 60)  # req/min/IP
LOGIN_LIMIT = (int(os.environ.get("RATE_LOGIN_N", "5")), 60)      # logins/min/IP
REGISTER_LIMIT = (int(os.environ.get("RATE_REGISTER_N", "3")), 3600)  # reg/hour/IP
# Dedicated limits for password recovery (review LOW): /auth/forgot
# and /auth/reset used to share only the global 100/min/IP limit, so a
# single IP could hammer code delivery / code guessing across emails.
FORGOT_LIMIT = (int(os.environ.get("RATE_FORGOT_N", "5")), 3600)  # forgot/hour/IP
RESET_LIMIT = (int(os.environ.get("RATE_RESET_N", "10")), 3600)   # reset/hour/IP


def _hit(key: str, limit: int, window: int) -> bool:
    """True if the request is within the limit (fixed window)."""
    return get_rate_store().allow(key, limit, window)


# --- maintenance mode (admin setting system.maintenance) -------------
# Cached for 30 s so every request does not hit the DB; the cache is
# dropped by PUT /settings/admin (see routers/settings.py).
_MAINTENANCE_CACHE = {"value": False, "at": 0.0}
_MAINTENANCE_TTL = 30.0


def reset_maintenance_cache():
    _MAINTENANCE_CACHE["value"] = False
    _MAINTENANCE_CACHE["at"] = 0.0


def _maintenance_on() -> bool:
    now = time.time()
    if now - _MAINTENANCE_CACHE["at"] < _MAINTENANCE_TTL:
        return _MAINTENANCE_CACHE["value"]
    value = False
    try:
        from .models import Setting

        db = SessionLocal()
        try:
            row = db.get(Setting, "admin")
            if row:
                import json
                value = bool(json.loads(row.value_json or "{}").get(
                    "system", {}).get("maintenance", False))
        finally:
            db.close()
    except Exception:
        # Fail open (never block the API because the settings read broke),
        # but log it.
        logger.warning("maintenance check failed, allowing request",
                       exc_info=True)
    _MAINTENANCE_CACHE.update({"value": value, "at": now})
    return value


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Warm the RAG index once at startup (P0) — never per request.
    from .rag import get_kb
    kb = get_kb()
    logger.info("rag index warmed: %d chunks", len(kb.chunks))
    # V-44: прогреть эмбеддинги и реранкер при старте, а не лениво при
    # первом поиске (~2 мин CPU): иначе первый запрос падает по таймауту
    # в тихий TF-IDF-fallback. warmup() не роняет старт без моделей.
    try:
        kb.warmup()
        logger.info("rag models warmed")
    except Exception:
        logger.warning("rag models warmup failed", exc_info=True)
    # First run: seed admin/demo users, KB and templates if tables are empty.
    from .db import SessionLocal
    from .models import Template
    db = SessionLocal()
    try:
        if db.query(Template).count() == 0:
            from .seed import seed
            seed()
            logger.info("database seeded")
    finally:
        db.close()
    yield


app = FastAPI(title="LawyerAI API", version="1.0.0", lifespan=lifespan)


def _json_safe(value):
    """Recursively make a value JSON-serializable for error payloads.

    Pydantic validation errors can carry unserializable objects in ctx
    (e.g. Decimal('NaN') from a finite_number failure); Starlette's
    default encoder then turns the 422 into a 500. Non-finite floats
    become null, Decimals and anything else unknown become strings.
    """
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    return str(value)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    # Coordinator follow-up: a literal NaN in a JSON body (e.g. amount)
    # used to 500 here because exc.errors() held Decimal('NaN').
    return JSONResponse(
        status_code=422, content={"detail": _json_safe(exc.errors())})


origins = [o.strip() for o in os.environ.get(
    "CORS_ORIGINS", "http://localhost:5173,http://localhost:19006").split(",") if o.strip()]
# NOTE (M-A1): CORSMiddleware is added LAST, below — in Starlette the
# last-added middleware is the outermost, so CORS headers are present
# on 429/503 responses from the rate limiter / maintenance mode too.
# (It used to be added here, first, i.e. innermost: a cross-origin
# frontend hitting a rate limit got a CORS-blocked 429 and saw a
# network error instead of "too many attempts".)

Base.metadata.create_all(bind=engine)

# Column added after the table was first created (clause-diff): add it
# to pre-existing databases; create_all() alone cannot do that.
ensure_schema()


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'self'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Strict-Transport-Security"] = (
        "max-age=31536000; includeSubDomains")
    return resp


@app.middleware("http")
async def maintenance_mode(request: Request, call_next):
    # Admin switch system.maintenance: when on, the API is closed except
    # for login (so users see the message), /api/admin/* and
    # /api/settings/admin (so an admin can turn it off again).
    # /health stays open for probes; /metrics stays open for the admin
    # (it is admin-only itself — see routers/metrics.py).
    path = request.url.path
    if (path.startswith("/api/") and not path.startswith("/api/admin")
            and not path.startswith("/api/settings/admin")
            and path != "/api/auth/login" and path != "/api/metrics"
            and _maintenance_on()):
        return JSONResponse(
            {"detail": "Сервис временно недоступен: технические работы"},
            status_code=503)
    return await call_next(request)


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    # H-NEW-2: X-Forwarded-For is honoured only from a trusted proxy
    # (config.TRUSTED_PROXY_IPS); otherwise the direct peer is used.
    from . import config

    ip = config.client_ip(request) or "unknown"
    path = request.url.path
    if path == "/api/auth/login" and request.method == "POST":
        if not _hit(f"login:{ip}", *LOGIN_LIMIT):
            return JSONResponse({"detail": "Слишком много попыток входа"},
                                status_code=429,
                                headers={"Retry-After": "60"})
    elif path == "/api/auth/register" and request.method == "POST":
        # No exemption for duplicate emails (review LOW): every
        # registration attempt is rate-limited, so email existence
        # cannot be enumerated fast. The endpoint itself returns a
        # neutral message instead of "email уже существует".
        if not _hit(f"register:{ip}", *REGISTER_LIMIT):
            return JSONResponse({"detail": "Слишком много регистраций"},
                                status_code=429,
                                headers={"Retry-After": "3600"})
    elif path == "/api/auth/forgot" and request.method == "POST":
        if not _hit(f"forgot:{ip}", *FORGOT_LIMIT):
            return JSONResponse(
                {"detail": "Слишком много запросов восстановления пароля"},
                status_code=429, headers={"Retry-After": "3600"})
    elif path == "/api/auth/reset" and request.method == "POST":
        if not _hit(f"reset:{ip}", *RESET_LIMIT):
            return JSONResponse(
                {"detail": "Слишком много попыток сброса пароля"},
                status_code=429, headers={"Retry-After": "3600"})
    elif path.startswith("/api/"):
        if not _hit(f"global:{ip}", *GLOBAL_LIMIT):
            return JSONResponse({"detail": "Слишком много запросов"},
                                status_code=429,
                                headers={"Retry-After": "60"})
    return await call_next(request)


# Metrics middleware runs right inside CORS (Starlette: the last
# added middleware is the outermost) and records every request,
# including 429s from rate_limit and 503s from maintenance.
app.middleware("http")(metrics_middleware)

# M-A1: CORSMiddleware added LAST = outermost (Starlette: last-added
# is outermost), so 429/503 responses carry CORS headers. Never ["*"]
# with credentials (H-03).
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                   allow_methods=ALLOWED_METHODS, allow_headers=ALLOWED_HEADERS,
                   max_age=600)


@app.get("/health")
def health():
    # Deliberately minimal: no mock_mode flag — a public endpoint must
    # not advertise whether an LLM key is configured.
    return {"status": "ok"}


for router in (auth.router, chats.router, search.router, templates.router,
               deadlines.router, interest395.router, documents.router,
               review.router, settings.router, billing.router, admin.router,
               export.router, gosposhlina.router, metrics.router,
               zpp_penalty.router, indexation208.router,
               attachments.router, limitation.router, salary_delay.router, alimony.router,
               backups.router, cases.router):
    app.include_router(router, prefix="/api")
