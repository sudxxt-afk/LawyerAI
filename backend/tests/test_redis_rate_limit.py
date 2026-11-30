"""Redis-backed rate limits and login lockout (IDEAS.md #3 / #28).

The store is exercised through a FakeRedis with a controllable clock,
so no live Redis server is needed. The live-server behaviour (counter
survives a backend restart, fallback when Redis is down) is checked
manually against a real redis-server — see IDEAS.md §28.
"""
import pytest

import redis

from app import rate_store
from app.rate_store import MemoryRateStore, RedisRateStore


class FakeClock:
    def __init__(self, start=1_000_000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeRedis:
    """Minimal redis-py surface with a controllable clock."""

    def __init__(self, clock=None):
        self.clock = clock or FakeClock()
        self.data = {}  # key -> (value, deadline | None)
        self.fail = False
        self.expire_calls = []

    def _check_fail(self):
        if self.fail:
            raise redis.exceptions.ConnectionError("fake redis down")

    def _purge(self, key):
        item = self.data.get(key)
        if item is not None and item[1] is not None \
                and item[1] <= self.clock.now:
            del self.data[key]
            return None
        return item

    def ping(self):
        self._check_fail()
        return True

    def get(self, key):
        self._check_fail()
        item = self._purge(key)
        return item[0] if item else None

    def set(self, key, value, ex=None, nx=False):
        self._check_fail()
        if nx and self._purge(key) is not None:
            return None
        deadline = self.clock.now + ex if ex else None
        self.data[key] = (value, deadline)
        return True

    def incr(self, key):
        self._check_fail()
        item = self._purge(key)
        if item is None:
            self.data[key] = (1, None)
            return 1
        value = int(item[0]) + 1
        self.data[key] = (value, item[1])
        return value

    def expire(self, key, seconds):
        self._check_fail()
        self.expire_calls.append((key, seconds))
        item = self._purge(key)
        if item is None:
            return False
        self.data[key] = (item[0], self.clock.now + seconds)
        return True

    def exists(self, key):
        self._check_fail()
        return 1 if self._purge(key) is not None else 0

    def delete(self, *keys):
        self._check_fail()
        n = 0
        for key in keys:
            if self._purge(key) is not None:
                del self.data[key]
                n += 1
        return n


@pytest.fixture(autouse=True)
def _reset_store():
    rate_store.reset_rate_store()
    yield
    rate_store.reset_rate_store()


def _memory_store():
    clock = FakeClock()
    return MemoryRateStore(time_fn=clock), clock


def _redis_store():
    clock = FakeClock()
    return RedisRateStore(FakeRedis(clock)), clock


# --- MemoryRateStore -------------------------------------------------

def test_memory_allow_window():
    store, clock = _memory_store()
    assert [store.allow("k", 3, 60) for _ in range(3)] == [True] * 3
    assert store.allow("k", 3, 60) is False
    clock.advance(61)
    assert store.allow("k", 3, 60) is True
    assert store.allow("other", 3, 60) is True  # keys are independent


def test_memory_allow_limit_zero():
    store, _ = _memory_store()
    assert store.allow("k", 0, 60) is False


def test_memory_lockout_flow():
    store, clock = _memory_store()
    for _ in range(4):
        assert store.record_fail("u", 900) <= 4
        assert store.is_blocked("u") is False
    assert store.record_fail("u", 900) == 5
    assert store.get_fails("u") == 5
    store.set_blocked("u", 900)
    assert store.is_blocked("u") is True
    store.clear("u")
    assert store.is_blocked("u") is False
    assert store.get_fails("u") == 0


def test_memory_lockout_expires():
    store, clock = _memory_store()
    store.record_fail("u", 900)
    store.set_blocked("u", 900)
    assert store.is_blocked("u") is True
    clock.advance(901)
    assert store.is_blocked("u") is False
    assert store.get_fails("u") == 0


# --- RedisRateStore (FakeRedis) ---------------------------------------

def test_redis_allow_window():
    store, clock = _redis_store()
    assert [store.allow("k", 3, 60) for _ in range(3)] == [True] * 3
    assert store.allow("k", 3, 60) is False
    clock.advance(61)
    assert store.allow("k", 3, 60) is True


def test_redis_lockout_flow():
    store, clock = _redis_store()
    for _ in range(4):
        store.record_fail("u", 900)
        assert store.is_blocked("u") is False
    assert store.record_fail("u", 900) == 5
    assert store.get_fails("u") == 5
    store.set_blocked("u", 900)
    assert store.is_blocked("u") is True
    store.clear("u")
    assert store.is_blocked("u") is False
    assert store.get_fails("u") == 0


def test_redis_lockout_expires():
    store, clock = _redis_store()
    store.record_fail("u", 900)
    store.set_blocked("u", 900)
    clock.advance(901)
    assert store.is_blocked("u") is False
    assert store.get_fails("u") == 0


def test_redis_uses_prefixed_keys():
    fake = FakeRedis()
    store = RedisRateStore(fake)
    store.allow("k", 5, 60)
    store.record_fail("u", 900)
    store.set_blocked("u", 900)
    assert fake.data, "no keys written to redis"
    assert all(k.startswith("lawyerai:") for k in fake.data), fake.data


def test_redis_allow_recreates_ttl_after_race():
    """Key expiring between SET NX and INCR must not leak without TTL."""

    class RaceFakeRedis(FakeRedis):
        def set(self, *args, **kwargs):
            return None  # pretend the key exists

        def incr(self, key):
            # ...but it expired in between: redis recreates it at 1.
            self.data[key] = (1, None)
            return 1

    fake = RaceFakeRedis()
    store = RedisRateStore(fake)
    assert store.allow("k", 5, 60) is True
    assert ("lawyerai:rl:k", 60) in fake.expire_calls


def test_redis_fallback_on_connection_error():
    fake = FakeRedis()
    fake.fail = True
    store = RedisRateStore(fake)
    # Every op degrades to the in-memory fallback and still limits.
    assert [store.allow("k", 2, 60) for _ in range(2)] == [True] * 2
    assert store.allow("k", 2, 60) is False
    for _ in range(5):
        store.record_fail("u", 900)
    store.set_blocked("u", 900)
    assert store.is_blocked("u") is True
    store.clear("u")
    assert store.is_blocked("u") is False


# --- factory ----------------------------------------------------------

def test_factory_no_redis_url_uses_memory(monkeypatch):
    from app import config

    monkeypatch.setattr(config, "REDIS_URL", "")
    assert isinstance(rate_store.get_rate_store(), MemoryRateStore)


def test_factory_redis_package_missing(monkeypatch):
    from app import config

    monkeypatch.setattr(config, "REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.setattr(rate_store, "redis", None)
    assert isinstance(rate_store.get_rate_store(), MemoryRateStore)


def test_factory_unreachable_redis_uses_memory(monkeypatch):
    from app import config

    # Nothing listens on 6399: ping fails fast with ConnectionError.
    monkeypatch.setattr(config, "REDIS_URL", "redis://127.0.0.1:6399/0")
    assert isinstance(rate_store.get_rate_store(), MemoryRateStore)


def test_factory_uses_redis_when_reachable(monkeypatch):
    from app import config

    fake = FakeRedis()
    monkeypatch.setattr(config, "REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.setattr(redis.Redis, "from_url",
                        lambda *args, **kwargs: fake)
    assert isinstance(rate_store.get_rate_store(), RedisRateStore)


def test_factory_retries_redis_after_failure(monkeypatch):
    from app import config

    monkeypatch.setattr(config, "REDIS_URL", "redis://127.0.0.1:6399/0")
    assert isinstance(rate_store.get_rate_store(), MemoryRateStore)
    # Redis comes up later: the next call after the retry interval
    # switches the process-wide store to Redis without a restart.
    fake = FakeRedis()
    monkeypatch.setattr(redis.Redis, "from_url",
                        lambda *args, **kwargs: fake)
    monkeypatch.setattr(rate_store, "_REDIS_RETRY_SECONDS", 0)
    monkeypatch.setattr(rate_store, "_LAST_REDIS_ATTEMPT", 0.0)
    assert isinstance(rate_store.get_rate_store(), RedisRateStore)


# --- wiring: main.py rate limit and auth lockout ----------------------

def test_main_hit_uses_store():
    from app.main import _hit

    clock = FakeClock()
    rate_store.set_rate_store(MemoryRateStore(time_fn=clock))
    assert [_hit("login:1.2.3.4", 5, 60) for _ in range(5)] == [True] * 5
    assert _hit("login:1.2.3.4", 5, 60) is False
    clock.advance(61)
    assert _hit("login:1.2.3.4", 5, 60) is True


def test_auth_lockout_helpers():
    from app.routers.auth import _clear_fails, _is_blocked, _record_fail

    clock = FakeClock()
    rate_store.set_rate_store(MemoryRateStore(time_fn=clock))
    assert _is_blocked("1.2.3.4", "User@Example.com") is False
    for _ in range(5):
        _record_fail("1.2.3.4", "User@Example.com")
    assert _is_blocked("1.2.3.4", "user@example.com") is True
    # Email is lowercased in the key: same user, different case.
    assert _is_blocked("1.2.3.4", "USER@EXAMPLE.COM") is True
    assert _is_blocked("5.6.7.8", "user@example.com") is False
    _clear_fails("1.2.3.4", "user@example.com")
    assert _is_blocked("1.2.3.4", "user@example.com") is False


def test_auth_lockout_expires():
    from app.routers.auth import _is_blocked, _record_fail

    clock = FakeClock()
    rate_store.set_rate_store(MemoryRateStore(time_fn=clock))
    for _ in range(5):
        _record_fail("1.2.3.4", "user@example.com")
    assert _is_blocked("1.2.3.4", "user@example.com") is True
    clock.advance(901)
    assert _is_blocked("1.2.3.4", "user@example.com") is False
