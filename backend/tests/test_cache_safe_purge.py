"""Unit test safe Redis purge backend (tanpa Redis server)."""
from __future__ import annotations

from core.cache import TTLCache, UnifiedCache, _is_protected_redis_key, _safe_purge_redis


class FakeRedis:
    def __init__(self, keys):
        self.keys = list(keys)
        self.deleted = []

    def scan_iter(self, match="*", count=500):
        yield from self.keys

    def unlink(self, key):
        self.deleted.append(key)

    def delete(self, key):
        self.deleted.append(key)


def test_safe_purge_redis_mempertahankan_rate_limit_dan_setting():
    client = FakeRedis([
        "rate_limit:127.0.0.1:/api/signal",
        "setting:require_login_full_feature",
        "forensic:foreign-exodus:45",
        "ttl:signal:daily",
    ])
    deleted = _safe_purge_redis(client)
    assert deleted == 2
    assert "forensic:foreign-exodus:45" in client.deleted
    assert "ttl:signal:daily" in client.deleted
    assert "rate_limit:127.0.0.1:/api/signal" not in client.deleted
    assert "setting:require_login_full_feature" not in client.deleted


def test_protected_prefix_backend():
    assert _is_protected_redis_key("rate_limit:abc")
    assert _is_protected_redis_key("setting:require_login_full_feature")
    assert not _is_protected_redis_key("cache:abc")


def test_unified_invalidate_star_tidak_menghapus_protected():
    client = FakeRedis([
        "rate_limit:127.0.0.1:/api/signal",
        "setting:require_login_full_feature",
        "forensic:foreign-exodus:45",
    ])
    cache = object.__new__(UnifiedCache)
    cache._fallback = TTLCache(maxsize=8, ttl_seconds=60.0, enable_redis=False)
    cache._redis = client
    deleted = cache.invalidate_by_pattern("*")
    assert deleted == 1
    assert client.deleted == ["forensic:foreign-exodus:45"]
