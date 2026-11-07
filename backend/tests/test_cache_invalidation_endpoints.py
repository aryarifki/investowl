"""Unit tests for P1 #33: Cache Invalidation Endpoints for shareholders, nyangkut, confluence_v2, ticker_search."""
from __future__ import annotations

from fastapi.testclient import TestClient
from main import app
from core.cache import cache

client = TestClient(app)


def test_refresh_signal_endpoint_clears_signal_and_confluence():
    """Verify /api/signal/refresh invalidates both signal:* and confluence_v2:*."""
    cache.set("signal:test", {"s": 1})
    cache.set("confluence_v2:test", {"c": 1})
    
    assert cache.get("signal:test") is not None
    assert cache.get("confluence_v2:test") is not None
    
    resp = client.post("/api/signal/refresh")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "cleared_keys" in data
    
    assert cache.get("signal:test") is None
    assert cache.get("confluence_v2:test") is None


def test_refresh_shareholders_endpoint():
    """Verify /api/bandar/shareholders/refresh invalidates shareholders* keys."""
    cache.set("shareholders:test", {"sh": 1})
    cache.set("shareholders_v2:test", {"sh2": 1})
    
    assert cache.get("shareholders:test") is not None
    assert cache.get("shareholders_v2:test") is not None
    
    resp = client.post("/api/bandar/shareholders/refresh")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    
    assert cache.get("shareholders:test") is None
    assert cache.get("shareholders_v2:test") is None


def test_refresh_nyangkut_endpoint():
    """Verify /api/nyangkut/refresh invalidates nyangkut* and ticker_search:* keys."""
    cache.set("nyangkut_tracker:BBCA", {"retail": 1})
    cache.set("nyangkut_leaderboard:summary", {"lead": 1})
    cache.set("ticker_search:bbca", [{"ticker": "BBCA"}])
    
    assert cache.get("nyangkut_tracker:BBCA") is not None
    assert cache.get("ticker_search:bbca") is not None
    
    resp = client.post("/api/nyangkut/refresh")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    
    assert cache.get("nyangkut_tracker:BBCA") is None
    assert cache.get("ticker_search:bbca") is None
