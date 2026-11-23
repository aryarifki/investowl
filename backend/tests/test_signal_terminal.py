"""Test Driven Development for Signal Terminal & Confluence Screener."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from idx_bandarmology import storage
from main import app

client = TestClient(app)


def test_get_daily_signals():
    """RED -> GREEN: Test endpoint returning algorithmic daily signals from scanner.py."""
    resp = client.get("/api/signal/daily?limit=10")
    assert resp.status_code == 200
    res = resp.json()

    assert "latest_date" in res
    assert "count" in res
    assert "data" in res
    assert isinstance(res["data"], list)

    if res["data"]:
        first = res["data"][0]
        assert "ticker" in first
        assert "date" in first
        assert "composite_score" in first
        assert "ml_win_prob" in first
        assert "ml_label" in first
        assert "scores" in first
        assert "technical" in first["scores"]
        assert "smart_money" in first["scores"]
        assert "sector" in first["scores"]
        assert "features" in first
        assert "wyckoff_phase" in first["features"]


def test_get_daily_signals_score_filter_and_label():
    """P1 #18: Verify min_score filter, top_only filter, and honest label representation."""
    # Test top_only filter (score >= 65)
    resp = client.get("/api/signal/daily?top_only=true")
    assert resp.status_code == 200
    res = resp.json()
    for item in res.get("data", []):
        assert item["composite_score"] >= 65.0
        # If prob is None, label must not masquerade as 'WIN'/'HOLD'/'LOSS'
        if item["ml_win_prob"] is None:
            assert item["ml_label"] not in ("WIN", "HOLD", "LOSS")

    # Test min_score filter
    resp_min = client.get("/api/signal/daily?min_score=50")
    assert resp_min.status_code == 200
    res_min = resp_min.json()
    for item in res_min.get("data", []):
        assert item["composite_score"] >= 50.0


def test_get_active_signals():
    """RED -> GREEN: Test endpoint returning actionable open signals with TP, SL, R:R."""
    resp = client.get("/api/signal/active?limit=10")
    assert resp.status_code == 200
    res = resp.json()

    assert "count" in res
    assert "data" in res
    assert isinstance(res["data"], list)

    if res["data"]:
        first = res["data"][0]
        assert "id" in first
        assert "ticker" in first
        assert "entry_price" in first
        assert "tp_price" in first
        assert "sl_price" in first
        assert "target_gain_pct" in first
        assert "stop_risk_pct" in first
        assert "risk_reward_ratio" in first
        assert first["status"] == "OPEN"


def test_get_active_signals_episode_view():
    """Read-only episode view: one row per ticker, confirmations counted."""
    client.post("/api/signal/refresh")
    resp = client.get("/api/signal/active?limit=5000")
    assert resp.status_code == 200
    data = resp.json()["data"]

    tickers = [row["ticker"] for row in data]
    assert len(tickers) == len(set(tickers))

    with storage.engine.connect() as conn:
        raw_counts = {
            row.ticker: row.n
            for row in conn.execute(text("""
                SELECT ticker, COUNT(*) AS n
                FROM signals
                WHERE status = 'OPEN'
                GROUP BY ticker
            """)).fetchall()
        }

    assert len(data) == len(raw_counts)
    for row in data:
        assert row["confirmation_count"] == raw_counts[row["ticker"]]
        assert row["last_confirmed_date"] is not None
    assert sum(row["confirmation_count"] for row in data) == sum(raw_counts.values())


def test_get_confluence_screener():
    """RED -> GREEN: Test endpoint returning multi-parameter confluence screener."""
    resp = client.get("/api/signal/confluence-screener?universe_mode=lq45&window_days=20")
    assert resp.status_code == 200
    res = resp.json()

    assert "meta" in res
    assert "count" in res
    assert "data" in res
    assert isinstance(res["data"], list)

    if res["data"]:
        first = res["data"][0]
        assert "ticker" in first
        assert "current_price" in first
        assert "conviction_score" in first
        assert "signal" in first
        assert "bandar_avg_price" in first
        assert "bandar_price_distance_pct" in first
        assert "foreign_hmm_state" in first
        assert "free_float_est" in first
        assert "top_buyer" in first
        assert "quick_tags" in first
        assert "total_value" in first
        assert isinstance(first["quick_tags"], list)

    # Test filtering with min_liquidity
    resp_liq = client.get("/api/signal/confluence-screener?universe_mode=lq45&window_days=20&min_liquidity=1000000000")
    assert resp_liq.status_code == 200
    res_liq = resp_liq.json()
    assert "data" in res_liq
    for row in res_liq["data"]:
        assert row.get("total_value", 0.0) >= 1000000000


def test_get_outcomes_summary():
    """Test endpoint returning aggregated signal outcome metrics."""
    resp = client.get("/api/signal/outcomes/summary")
    assert resp.status_code == 200
    res = resp.json()

    assert "total_evaluated" in res
    assert "counts" in res
    assert "win" in res["counts"]
    assert "loss" in res["counts"]
    assert "active" in res["counts"]
    assert "returns" in res
    assert "t1_pct" in res["returns"]
    assert "t5_pct" in res["returns"]
    assert "win_rate_5d" in res["returns"]
    assert "excursion_20d" in res
    assert "max_runup_pct" in res["excursion_20d"]
    assert "max_drawdown_pct" in res["excursion_20d"]
    assert "realized" in res


def test_get_outcomes_export():
    """Test endpoint exporting signals dataset for machine learning."""
    resp = client.get("/api/signal/outcomes/export?limit=5")
    assert resp.status_code == 200
    res = resp.json()

    assert "count" in res
    assert "data" in res
    assert isinstance(res["data"], list)

    if res["data"]:
        first = res["data"][0]
        assert "id" in first
        assert "ticker" in first
        assert "signal_date" in first
        assert "entry_price" in first
        assert "outcome_label" in first
        assert "status" in first
        assert "features" in first
        assert isinstance(first["features"], dict)


def test_confluence_screener_cold_cache_and_free_float_public_exclusion():
    """Verify cold-cache confluence screener runs without NameError: np and keeps authentic blue-chip free float."""
    from core.cache import cache

    cache.delete("confluence_raw_v3:lq45|None|20|BBCA,BBRI,GOTO,ASII")
    resp = client.get("/api/signal/confluence-screener?tickers=BBCA,BBRI,GOTO,ASII&window_days=20")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert len(data) == 4
    by_tk = {row["ticker"]: row for row in data}
    for tk in ("BBCA", "BBRI", "GOTO", "ASII"):
        assert by_tk[tk]["free_float_est"] > 40.0, f"{tk} free_float_est wrong: {by_tk[tk]['free_float_est']}"
        assert "LOW_FLOAT" not in by_tk[tk]["quick_tags"], f"{tk} wrongly tagged LOW_FLOAT"


def test_confluence_screener_directional_foreign_hmm_consistency(monkeypatch):
    """Positive latest foreign net flow must never be labeled Distribution, and negative must never be Accumulation."""
    import pandas as pd
    import routers.signal as signal_router
    from idx_bandarmology import storage

    dates = pd.bdate_range("2026-10-01", periods=10)
    # 9 days of huge +50B foreign inflows followed by a tiny +0.1B inflow -> negative z-score, still positive latest flow!
    flow_rows = [
        {
            "ticker": "BBCA",
            "date": d,
            "bandar_signal": "AKUMULASI",
            "bandar_signal_score": 1,
            "foreign_net_broker": 50e9 if i < 9 else 1e8,
            "total_value": 100e9,
        }
        for i, d in enumerate(dates)
    ] + [
        {
            "ticker": "BBRI",
            "date": d,
            "bandar_signal": "DISTRIBUSI",
            "bandar_signal_score": -1,
            "foreign_net_broker": -50e9 if i < 9 else -1e8,
            "total_value": 100e9,
        }
        for i, d in enumerate(dates)
    ]
    px_rows = [
        {"ticker": tk, "date": d, "close": 1000.0 + i * 5}
        for tk in ("BBCA", "BBRI")
        for i, d in enumerate(dates)
    ]
    act_rows = [
        {
            "ticker": tk,
            "date": d,
            "broker_code": "AK",
            "participant_type": "Asing",
            "buy_value": 1e9,
            "sell_value": 0.0,
            "net_value": 1e9,
            "buy_lot": 10000,
            "sell_lot": 0,
            "frequency": 10,
        }
        for tk in ("BBCA", "BBRI")
        for d in dates
    ]

    monkeypatch.setattr(signal_router.cache, "get", lambda *a, **k: None)
    monkeypatch.setattr(signal_router.cache, "set", lambda *a, **k: None)
    monkeypatch.setattr(storage, "read_broker_flow", lambda *a, **k: pd.DataFrame(flow_rows))
    monkeypatch.setattr(storage, "read_prices", lambda *a, **k: pd.DataFrame(px_rows))
    monkeypatch.setattr(storage, "read_broker_activity", lambda *a, **k: pd.DataFrame(act_rows))

    resp = client.get("/api/signal/confluence-screener?tickers=BBCA,BBRI&window_days=20")
    assert resp.status_code == 200
    by_tk = {row["ticker"]: row for row in resp.json()["data"]}
    assert by_tk["BBCA"]["foreign_hmm_state"] == "Slowing Accumulation"
    assert "Distribution" not in by_tk["BBCA"]["foreign_hmm_state"]
    assert by_tk["BBRI"]["foreign_hmm_state"] == "Slowing Distribution"
    assert "Accumulation" not in by_tk["BBRI"]["foreign_hmm_state"]

