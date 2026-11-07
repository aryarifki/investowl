"""Unit tests for P1 #19 & #32: Cache TTL Consistency between L1 In-Memory and L2 Redis."""
from __future__ import annotations

import time
import pytest
from core.cache import TTLCache, UnifiedCache


class FakeRedisWithTTL:
    def __init__(self, data=None):
        self.store: dict[str, tuple[str, float, float]] = {}  # key -> (payload, expire_at, ttl)
        if data:
            now = time.time()
            for k, v in data.items():
                self.store[k] = (v, now + 300, 300)

    def get(self, key: str):
        if key not in self.store:
            return None
        payload, expire_at, _ = self.store[key]
        if time.time() > expire_at:
            del self.store[key]
            return None
        return payload

    def set(self, key: str, payload: str, ex: int = 300):
        now = time.time()
        self.store[key] = (payload, now + ex, float(ex))
        return True

    def ttl(self, key: str) -> int:
        if key not in self.store:
            return -2
        _, expire_at, _ = self.store[key]
        remaining = int(expire_at - time.time())
        return remaining if remaining > 0 else -2

    def delete(self, *keys):
        count = 0
        for k in keys:
            if k in self.store:
                del self.store[k]
                count += 1
        return count


def test_ttl_cache_per_key_expiration():
    """Verify TTLCache expires keys according to per-key ttl_seconds parameter."""
    cache = TTLCache(maxsize=10, ttl_seconds=300.0, enable_redis=False)
    
    # Store key1 with short TTL (0.1s) and key2 with standard TTL (default 300s)
    cache.set("short_key", {"data": 123}, ttl_seconds=0.1)
    cache.set("long_key", {"data": 456})
    
    # Immediately accessible
    assert cache.get("short_key") == {"data": 123}
    assert cache.get("long_key") == {"data": 456}
    
    # Sleep past short TTL
    time.sleep(0.15)
    
    # short_key must expire, long_key must remain
    assert cache.get("short_key") is None
    assert cache.get("long_key") == {"data": 456}


def test_unified_cache_l1_ttl_propagation():
    """P1 #32: Verify UnifiedCache.set propagates ttl_seconds to L1 fallback instead of static 3600s."""
    client = FakeRedisWithTTL()
    cache = object.__new__(UnifiedCache)
    cache._fallback = TTLCache(maxsize=512, ttl_seconds=3600.0, enable_redis=False)
    cache._redis = client
    
    # Set with 0.1s TTL
    cache.set("quick_endpoint", {"status": "ok"}, ttl_seconds=0.1)
    
    # In L1 right now
    assert cache._fallback.get("quick_endpoint") == {"status": "ok"}
    assert cache.get("quick_endpoint") == {"status": "ok"}
    
    # Wait past 0.1s
    time.sleep(0.15)
    
    # L1 must NOT serve stale data for 3600s!
    assert cache._fallback.get("quick_endpoint") is None
    assert cache.get("quick_endpoint") is None


def test_unified_cache_l2_backfill_uses_remaining_redis_ttl():
    """P1 #19: When L1 misses and L2 hits, L1 must backfill with remaining Redis TTL."""
    client = FakeRedisWithTTL()
    client.set("persisted_key", '{"result": 999}', ex=2)  # 2s remaining in Redis
    
    cache = object.__new__(UnifiedCache)
    cache._fallback = TTLCache(maxsize=512, ttl_seconds=3600.0, enable_redis=False)
    cache._redis = client
    
    # First get causes L2 -> L1 backfill
    val = cache.get("persisted_key")
    assert val == {"result": 999}
    
    # Verify key was backfilled to L1
    assert "persisted_key" in cache._fallback._cache
    expire_at, l1_val = cache._fallback._cache["persisted_key"]
    assert l1_val == {"result": 999}
    
    # The L1 expiration time must be around now + 2s (within 3s), definitely NOT now + 3600s!
    assert (expire_at - time.time()) <= 3.0
    assert (expire_at - time.time()) >= 0.5
