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
    assert {"foreign", "local_inst", "retail", "unreported_residual"}.issubset(cp["totals"].keys())
    pma_retail = {"YP", "KK", "CP", "HD"}
    assert not ({b["broker_code"] for b in cb["top_holders"]} & pma_retail)
    assert not ({b["broker_code"] for b in cb["top_sellers"]} & pma_retail)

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

    invalidate_cache("ff_forensic_v5:GOTO*")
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


def test_foreign_forensic_wave2_unit_invariants():
    from datetime import date, timedelta
    from types import SimpleNamespace
    from services.foreign_forensic import (
        _classify_counterparty,
        _evaluate_counterparty_verdict,
        _evaluate_divergence,
        compute_foreign_forensic,
    )

    # 1. PMA retail classification prioritizes retail/semi_ritel over participant_type == Asing
    assert _classify_counterparty("Asing", "retail") == "retail"
    assert _classify_counterparty("Asing", "semi_ritel") == "retail"
    assert _classify_counterparty("Asing", "institusi") == "foreign"
    assert _classify_counterparty("Lokal", "institusi") == "local_inst"

    # 2. Big Money joint alignment Checked BEFORE abs(retail) >= abs(local_inst)
    verdict, tone = _evaluate_counterparty_verdict(
        foreign_total=10e9, local_inst_total=5e9, retail_total=-15e9
    )
    assert verdict == "Big Money Kompak Akumulasi ← Ritel"
    assert tone == "positive"

    verdict_out, tone_out = _evaluate_counterparty_verdict(
        foreign_total=-10e9, local_inst_total=-5e9, retail_total=15e9
    )
    assert verdict_out == "Big Money Kompak Keluar → Ritel"
    assert tone_out == "negative"

    # 3. Divergence materiality deadband
    state, _, _, _ = _evaluate_divergence(
        price_change_pct=5.0, net_flow_window=10_000_000.0, total_turnover_window=20_000_000_000.0
    )
    assert state == "NEUTRAL"

    # 4. Synthetic DB check: buy_lot=0 VWAP guard, net-sell floating_pnl_pct=None,
    #    stationary corr vs monotone trend, crossing floor, KSEI delta=0.02 -> Stabil
    start = date(2026, 10, 1)
    macro_rows = []
    act_rows = []
    # 12 days monotone up close + constant negative foreign net flow (total_net_value < 0)
    # Wait: if close trends up and cum_foreign_net trends down linearly, old I(1) corr was ~ -1.0!
    # With stationary normalized daily flow vs daily return, constant daily flow / growing price has mild or near-zero corr.
    for i in range(12):
        d = start + timedelta(days=i)
        macro_rows.append(
            SimpleNamespace(
                date=d,
                foreign_net_broker=-200_000_000.0,
                total_value=500_000_000.0 + i * 10_000_000.0,
                close=1000.0 + i * 50.0,
                price_value=1_000_000_000.0,
            )
        )
        # Include an Asing retail broker YP (must stay out of foreign holders/sellers)
        act_rows.append(
            SimpleNamespace(
                date=d,
                broker_code="YP",
                participant_type="Asing",
                buy_value=50_000_000.0,
                sell_value=10_000_000.0,
                net_value=40_000_000.0,
                buy_lot=500.0,
                sell_lot=100.0,
                broker_name="Mirae",
                tax_category="retail",
            )
        )
        # Valid institutional foreign broker AK selling net, plus a corrupt buy_lot=0 row on day 0
        act_rows.append(
            SimpleNamespace(
                date=d,
                broker_code="AK",
                participant_type="Asing",
                buy_value=100_000_000.0 if i > 0 else 900_000_000_000.0,
                sell_value=300_000_000.0,
                net_value=-200_000_000.0,
                buy_lot=1000.0 if i > 0 else 0.0,
                sell_lot=3000.0,
                broker_name="UBS",
                tax_category="institusi",
            )
        )
    macro_desc = list(reversed(macro_rows))
    ksei_rows = [
        SimpleNamespace(period_date=date(2026, 9, 30), pct_asing=50.02, pct_asing_gt1=40.0, pct_asing_lt1=10.02, pct_ritel_pure=20.0, pct_local_institution=29.98),
        SimpleNamespace(period_date=date(2026, 8, 31), pct_asing=50.00, pct_asing_gt1=40.0, pct_asing_lt1=10.00, pct_ritel_pure=20.0, pct_local_institution=30.00),
    ]

    class _MockResult:
        def __init__(self, row=None, rows=None):
            self._row = row
            self._rows = rows or []
        def fetchone(self):
            return self._row
        def fetchall(self):
            return self._rows

    class _MockDB:
        def execute(self, stmt, params=None):
            sql = str(stmt)
            if "FROM public.tickers" in sql:
                return _MockResult(row=SimpleNamespace(name="Test Co", sector="Financials", groups=None))
            if "FROM public.broker_flow bf" in sql:
                return _MockResult(rows=macro_desc)
            if "FROM public.broker_activity ba" in sql:
                return _MockResult(rows=act_rows)
            if "FROM terminal_engine.foreign_flow_screener" in sql:
                return _MockResult(row=None)
            if "FROM terminal_engine.foreign_flow_daily" in sql:
                return _MockResult(rows=[])
            if "v_composition_ksei_normalized" in sql:
                return _MockResult(rows=ksei_rows)
            if "v_t5_transactions" in sql:
                return _MockResult(rows=[])
            return _MockResult()

    out = compute_foreign_forensic(_MockDB(), "TEST", lookback_days=12)
    assert out["cost_basis"]["avg_buy_price"] == 1000.0  # NOT inflated by 900B with buy_lot=0
    assert out["cost_basis"]["floating_pnl_pct"] is None  # net sell
    assert all(b["broker_code"] != "YP" for b in out["cost_basis"]["top_holders"] + out["cost_basis"]["top_sellers"])
    assert out["ksei_reality"]["alignment_status"] == "KSEI Relatif Stabil"
    assert -1.0 <= out["impact_divergence"]["foreign_price_corr"] <= 1.0
    assert abs(out["impact_divergence"]["foreign_price_corr"]) < 0.99  # not spurious I(1) = -1.0
    assert "unreported_residual" in out["counterparty"]["totals"]
    _assert_all_finite(out)
