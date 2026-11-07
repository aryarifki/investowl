import pytest
import time
import pandas as pd
from fastapi.testclient import TestClient
from main import app
from idx_bandarmology import analysis, storage

client = TestClient(app)


def test_causality_preloaded_data_injection():
    """Verify that causality functions accept preloaded DataFrames and execute without database hits."""
    # Synthetic prices
    dates = pd.date_range("2026-01-01", periods=60, freq="B")
    prices = pd.DataFrame({
        "date": dates,
        "ticker": ["BBRI"] * 60,
        "close": [5000 + i * 10 for i in range(60)],
        "volume": [1_000_000] * 60,
    })
    flow = pd.DataFrame({
        "date": dates,
        "ticker": ["BBRI"] * 60,
        "foreign_net_broker": [100_000_000 + (i % 5) * 10_000_000 for i in range(60)],
    })
    activity = pd.DataFrame({
        "date": dates,
        "ticker": ["BBRI"] * 60,
        "broker_code": ["AK"] * 60,
        "participant_type": ["Asing"] * 60,
        "net_value": [100_000_000 + (i % 5) * 10_000_000 for i in range(60)],
    })

    # Test causality_foreign_vs_price with preloaded DataFrames
    res_f = analysis.causality_foreign_vs_price("BBRI", max_lags=3, lookback_days=50, prices=prices, flow=flow)
    assert res_f is not None
    assert "best_lag" in res_f
    assert "min_p_value" in res_f
    assert res_f["n_obs"] > 0

    # Test causality_by_participant with preloaded DataFrames
    res_part = analysis.causality_by_participant("BBRI", max_lags=3, lookback_days=50, prices=prices, activity=activity)
    assert not res_part.empty
    assert "participant_type" in res_part.columns
    assert "best_lag" in res_part.columns

    # Test causality_by_broker with preloaded DataFrames
    res_broker = analysis.causality_by_broker("BBRI", top_n=5, max_lags=3, lookback_days=50, prices=prices, activity=activity)
    assert not res_broker.empty
    assert "broker_code" in res_broker.columns
    assert "p_value" in res_broker.columns


def test_causality_endpoints_caching_and_latency():
    """Verify latency and caching for /api/bandar/causality/{ticker} and /api/bandar/stocks/{ticker}/causality."""
    ticker = "BBRI"

    # 1. /api/bandar/causality/{ticker}
    resp1 = client.get(f"/api/bandar/causality/{ticker}")
    assert resp1.status_code == 200
    data1 = resp1.json()
    assert "granger_test" in data1
    assert "participant_causality" in data1
    assert "top_brokers" in data1

    # Second hit should be fast cache hit (< 100ms)
    t0 = time.time()
    resp1_cached = client.get(f"/api/bandar/causality/{ticker}")
    dur1 = time.time() - t0
    assert resp1_cached.status_code == 200
    assert dur1 < 0.15  # < 150ms

    # 2. /api/bandar/stocks/{ticker}/causality
    resp2 = client.get(f"/api/bandar/stocks/{ticker}/causality")
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert "foreign" in data2
    assert "participants" in data2
    assert "brokers" in data2

    # Second hit should be fast cache hit (< 100ms)
    t1 = time.time()
    resp2_cached = client.get(f"/api/bandar/stocks/{ticker}/causality")
    dur2 = time.time() - t1
    assert resp2_cached.status_code == 200
    assert dur2 < 0.15  # < 150ms
