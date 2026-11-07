import pytest
import time
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_screener_v2_batch_performance():
    """Verify screener-v2 executes batched queries in under 1 second without per-ticker roundtrips."""
    t0 = time.time()
    resp = client.get("/api/bandar/screener-v2?universe_mode=lq45&window_days=20")
    dur = time.time() - t0
    assert resp.status_code == 200
    data = resp.json()
    assert "data" in data
    assert len(data["data"]) > 0
    # Batched execution should finish in well under 1 second
    assert dur < 1.0


def test_confluence_screener_batch_performance():
    """Verify confluence-screener executes with batched SQL queries and proper caching."""
    t0 = time.time()
    resp = client.get("/api/signal/confluence-screener?universe_mode=lq45&window_days=20")
    dur = time.time() - t0
    assert resp.status_code == 200
    data = resp.json()
    assert "data" in data
    assert len(data["data"]) > 0
    assert dur < 1.0

    # Repeat hit should be fast cache hit
    t1 = time.time()
    resp_cached = client.get("/api/signal/confluence-screener?universe_mode=lq45&window_days=20")
    dur_cached = time.time() - t1
    assert resp_cached.status_code == 200
    assert dur_cached < 0.1
