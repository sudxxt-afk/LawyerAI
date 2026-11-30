"""Shared storage for rate limits and login lockout (IDEAS.md #3 / #28).

Before this module the counters lived in process memory — a deque in
``main.py`` and a dict in ``routers/auth.py``. A restart wiped them and
two workers counted separately, so the 5-failed-logins lockout and the
per-IP rate limits were trivially evaded by waiting for a deploy.

Now the same counters live in Redis when ``REDIS_URL`` is set and
reachable: they survive restarts and are shared by every instance.
When Redis is not configured, is down at startup, or dies mid-run,
the store falls back to the in-memory implementation (the previous
behaviour) — the API never goes down because Redis did. The fallback
is per-process and temporary: ``get_rate_store()`` re-tries Redis every
``_REDIS_RETRY_SECONDS`` while it is serving from memory, so a
recovered Redis is picked up without a restart.

Key scheme (all keys prefixed, no collision with other Redis uses):
- ``lawyerai:rl:<key>`` — fixed-window request counter for ``allow``.
- ``lawyerai:lock:<key>:fails`` — failed-login counter for ``record_fail``.
- ``lawyerai:lock:<key>:blocked`` — presence flag for ``is_blocked``.

``allow`` uses SET NX + INCR instead of a Lua script: SET NX is
atomic, INCR is atomic, and the only race (the key expiring between
the two calls) is closed by re-setting the TTL when INCR recreates
the key (``n == 1``). The failure mode of any remaining race is
fail-open (a request is allowed), never fail-closed.
"""
import logging
import time

from . import config

try:
    import redis
    from redis.exceptions import RedisError as _RedisError
except ImportError:  # redis is an optional dependency at import time
    redis = None

    class _RedisError(Exception):
        """Never raised when the redis package is absent."""


logger = logging.getLogger("lawyerai.rate_store")

_PREFIX = "lawyerai:"
_REDIS_RETRY_SECONDS = 30.0


class MemoryRateStore:
    """In-memory counters: the pre-Redis behaviour, kept as fallback.

    Fixed-window counters with lazy expiry. ``time_fn`` is injectable
    so tests can move the clock instead of sleeping.
    """

    def __init__(self, time_fn=time.time):
        self._time = time_fn
        self._counters = {}  # key -> [count, window_deadline]
        self._fails = {}     # key -> [count, ttl_deadline]
        self._blocked = {}   # key -> blocked_until

    def _purge(self, table, key):
        rec = table.get(key)
        if rec is not None and rec[1] <= self._time():
            del table[key]
            return None
        return rec

    def allow(self, key, limit, window):
        now = self._time()
        rec = self._purge(self._counters, key)
        if rec is None:
            self._counters[key] = [1, now + window]
            return limit >= 1
        if rec[0] >= limit:
            return False
        rec[0] += 1
        return True

    def record_fail(self, key, ttl):
        now = self._time()
        rec = self._purge(self._fails, key)
        if rec is None:
            self._fails[key] = [1, now + ttl]
            return 1
        rec[0] += 1
        return rec[0]

    def get_fails(self, key):
        rec = self._purge(self._fails, key)
        return rec[0] if rec else 0

    def is_blocked(self, key):
        until = self._blocked.get(key)
        if until is None:
            return False
        if until <= self._time():
            del self._blocked[key]
            return False
        return True

    def set_blocked(self, key, ttl):
        self._blocked[key] = self._time() + ttl

    def clear(self, key):
        self._counters.pop(key, None)
        self._fails.pop(key, None)
        self._blocked.pop(key, None)


class RedisRateStore:
    """Redis-backed counters with an in-memory fallback on any error."""

    def __init__(self, client):
        self._client = client
        self._fallback = MemoryRateStore()

    def _rl_key(self, key):
        return f"{_PREFIX}rl:{key}"

    def _fails_key(self, key):
        return f"{_PREFIX}lock:{key}:fails"

    def _blocked_key(self, key):
        return f"{_PREFIX}lock:{key}:blocked"

    def allow(self, key, limit, window):
        rkey = self._rl_key(key)
        try:
            # First request in the window: create the counter with TTL.
            if self._client.set(rkey, 1, ex=window, nx=True):
                return limit >= 1
            n = self._client.incr(rkey)
            if n == 1:
                # The key expired between SET NX and INCR and INCR
                # recreated it without a TTL: give it one, or the
                # counter would stick at 1 forever (fail-open leak).
                self._client.expire(rkey, window)
            return n <= limit
        except _RedisError:
            logger.warning("redis unavailable in allow(), using memory "
                           "fallback", exc_info=True)
            return self._fallback.allow(key, limit, window)

    def record_fail(self, key, ttl):
        fkey = self._fails_key(key)
        try:
            n = self._client.incr(fkey)
            if n == 1:
                self._client.expire(fkey, ttl)
            return int(n)
        except _RedisError:
            logger.warning("redis unavailable in record_fail(), using "
                           "memory fallback", exc_info=True)
            return self._fallback.record_fail(key, ttl)

    def get_fails(self, key):
        try:
            value = self._client.get(self._fails_key(key))
            return int(value) if value is not None else 0
        except _RedisError:
            logger.warning("redis unavailable in get_fails(), using "
                           "memory fallback", exc_info=True)
            return self._fallback.get_fails(key)

    def is_blocked(self, key):
        try:
            return bool(self._client.exists(self._blocked_key(key)))
        except _RedisError:
            logger.warning("redis unavailable in is_blocked(), using "
                           "memory fallback", exc_info=True)
            return self._fallback.is_blocked(key)

    def set_blocked(self, key, ttl):
        try:
            self._client.set(self._blocked_key(key), "1", ex=ttl)
        except _RedisError:
            logger.warning("redis unavailable in set_blocked(), using "
                           "memory fallback", exc_info=True)
            self._fallback.set_blocked(key, ttl)

    def clear(self, key):
        try:
            self._client.delete(self._fails_key(key),
                                self._blocked_key(key))
        except _RedisError:
            logger.warning("redis unavailable in clear(), using memory "
                           "fallback", exc_info=True)
            self._fallback.clear(key)


_STORE = None
_LAST_REDIS_ATTEMPT = 0.0


def _try_redis_store():
    """Build a Redis store, or None when Redis is not usable."""
    if redis is None:
        logger.warning("redis package not installed; rate limits and "
                       "lockout use in-memory storage")
        return None
    url = config.REDIS_URL
    if not url:
        return None
    try:
        client = redis.Redis.from_url(
            url, socket_connect_timeout=2, socket_timeout=2,
            decode_responses=True)
        client.ping()
    except _RedisError:
        logger.warning("redis at %s unreachable; rate limits and lockout "
                       "use in-memory storage",
                       url.split("@")[-1], exc_info=True)
        return None
    logger.info("rate limits and lockout use redis")
    return RedisRateStore(client)


def _build_store():
    global _LAST_REDIS_ATTEMPT
    _LAST_REDIS_ATTEMPT = time.monotonic()
    return _try_redis_store() or MemoryRateStore()


def get_rate_store():
    """Process-wide store, built lazily on first use.

    While serving from memory with REDIS_URL set, Redis is re-tried
    every ``_REDIS_RETRY_SECONDS`` so a late or recovered Redis is
    picked up without a restart.
    """
    global _STORE, _LAST_REDIS_ATTEMPT
    if _STORE is None:
        _STORE = _build_store()
        return _STORE
    if isinstance(_STORE, MemoryRateStore) and config.REDIS_URL:
        now = time.monotonic()
        if now - _LAST_REDIS_ATTEMPT >= _REDIS_RETRY_SECONDS:
            _LAST_REDIS_ATTEMPT = now
            candidate = _try_redis_store()
            if candidate is not None:
                _STORE = candidate
    return _STORE


def set_rate_store(store):
    """Override the process-wide store (tests)."""
    global _STORE
    _STORE = store


def reset_rate_store():
    """Drop the process-wide store so the next call rebuilds it."""
    global _STORE
    _STORE = None
