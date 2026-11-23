"""Unit & integration tests for the 4-module Foreign Smart Money Forensic engine."""
from __future__ import annotations

import math
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def _assert_all_finite(obj, path="root"):
    if isinstance(obj, float):
        assert math.isfinite(obj), f"Non-finite float at {path}: {obj}"
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_all_finite(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _assert_all_finite(v, f"{path}[{i}]")


def test_foreign_forensic_bbca_60d():
    resp = client.get("/api/foreign-flow/BBCA?lookback_days=60")
    assert resp.status_code == 200
    data = resp.json()

    expected_top = {
        "ticker",
        "company",
        "lookback_days",
        "latest_date",
        "features",
        "timeseries",
        "models",
        "cost_basis",
        "impact_divergence",
        "counterparty",
        "ksei_reality",
    }
    assert expected_top.issubset(data.keys())
    assert data["ticker"] == "BBCA"
    assert data["lookback_days"] == 60

    # Backward-compatible features & timeseries
    assert "foreign_hhi" in data["features"]
    assert "foreign_zscore" in data["features"]
    assert len(data["timeseries"]["dates"]) == 60
    assert len(data["timeseries"]["close_prices"]) == 60
    assert len(data["timeseries"]["foreign_vwap"]) == 60
    assert "broker_heatmap" in data["models"]

    # Module 1: Cost Basis
    cb = data["cost_basis"]
    assert cb["avg_buy_price"] >= 0
    assert 0.0 <= cb["inventory_retention_pct"] <= 100.0
    assert isinstance(cb["top_holders"], list)
    assert isinstance(cb["top_sellers"], list)

    # Module 2: Impact & Divergence
    imp = data["impact_divergence"]
    assert imp["divergence_state"] in {
        "SILENT_ABSORPTION",
        "MARKUP_CONFIRMATION",
        "HIDDEN_DISTRIBUTION",
        "EXODUS_CAPITULATION",
        "NEUTRAL",
    }
    assert imp["foreign_power_badge"] in {"HFP", "MFP", "LFP"}
    assert imp["total_days"] == 60

    # Module 3: Counterparty
    cp = data["counterparty"]
    assert len(cp["dates"]) == 60
    assert len(cp["cum_foreign"]) == 60
    assert len(cp["cum_local_inst"]) == 60
    assert len(cp["cum_retail"]) == 60
    assert {"foreign", "local_inst", "retail"}.issubset(cp["totals"].keys())

    # Module 4: KSEI Reality Check
    ksei = data["ksei_reality"]
    assert isinstance(ksei["history"], list)
    assert len(ksei["history"]) > 0
    assert ksei["latest_pct_asing"] is not None

    _assert_all_finite(data)


def test_foreign_forensic_20d_and_invalid_ticker():
    ok = client.get("/api/foreign-flow/BBRI?lookback_days=20")
    assert ok.status_code == 200
    assert ok.json()["lookback_days"] == 20
    _assert_all_finite(ok.json())

    bad = client.get("/api/foreign-flow/XXXXINVALID")
    assert bad.status_code == 404


def test_foreign_forensic_goto_t5_billions_and_ksei_gt1_fallback():
    from core.cache import invalidate_cache

    invalidate_cache("ff_forensic_v4:GOTO*")
    resp = client.get("/api/foreign-flow/GOTO?lookback_days=20")
    assert resp.status_code == 200
    data = resp.json()
    ksei = data["ksei_reality"]
    assert ksei["latest_period"] == "2026-10-30"
    assert ksei["pct_asing_gt1"] > 0.0
    for tx in ksei["t5_recent"]:
        if tx["price"] > 0 and tx["change_lot"] != 0 and tx["value_m"] > 0:
            expected_m = abs(tx["change_lot"]) * 100.0 * tx["price"] / 1e9
            assert abs(tx["value_m"] - expected_m) <= max(0.05, expected_m * 0.02)
