"""Wave #2 regression tests for idx_bandarmology.analysis statistical rigor."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from idx_bandarmology import analysis


def test_newey_west_se_exceeds_iid_under_positive_autocorrelation():
    # Overlapping 5-day forward returns induce positive MA(4) autocorrelation
    rng = np.random.default_rng(42)
    innovations = rng.normal(0.0, 0.01, size=80)
    overlapping = np.convolve(innovations, np.ones(5), mode="valid")
    iid_se = np.std(overlapping, ddof=1) / np.sqrt(len(overlapping))
    hac_se = analysis._newey_west_se(overlapping, maxlags=4)
    assert np.isfinite(hac_se)
    assert hac_se > iid_se


def test_broker_alpha_scan_student_t_bh_fdr_and_zero_close_guard():
    dates = pd.bdate_range("2026-01-05", periods=45)
    # Include a zero-close row to ensure no inf/-inf propagation
    closes = [1000.0 * (1.004 ** i) for i in range(45)]
    closes[2] = 0.0
    price_df = pd.DataFrame({
        "ticker": ["ABCD"] * 45,
        "date": dates,
        "close": closes,
    })

    rows = []
    rng = np.random.default_rng(7)
    # 29 noise brokers + 1 consistent alpha broker ('BK') on non-zero-close dates
    valid_dates = [d for i, d in enumerate(dates) if i not in (2, 1, 0) and i < 38]
    for d in valid_dates[:10]:
        rows.append({
            "ticker": "ABCD",
            "date": d,
            "broker_code": "BK",
            "participant_type": "Asing",
            "net_value": 5_000_000_000.0,
        })
    for b_idx in range(29):
        code = f"N{b_idx:02d}"
        # Alternate or random subset of dates with zero net alpha after detrending
        chosen = rng.choice(len(valid_dates), size=6, replace=False)
        for idx in chosen:
            rows.append({
                "ticker": "ABCD",
                "date": valid_dates[idx],
                "broker_code": code,
                "participant_type": "Lokal",
                "net_value": 1_000_000_000.0,
            })

    activity_df = pd.DataFrame(rows)
    res = analysis.broker_alpha_scan(
        ["ABCD"],
        horizon=5,
        min_events=5,
        group_by=("ticker", "broker_code"),
        activity=activity_df,
        price_df=price_df,
    )
    assert not res.empty
    assert "se_hac" in res.columns
    assert "p_value_fdr" in res.columns
    assert np.all(np.isfinite(res["mean_fwd_return"]))
    # Verify Student-t conservatism vs normal for small sample (n=10)
    bk_row = res[res["broker_code"] == "BK"].iloc[0]
    from math import erfc, sqrt
    normal_p = 0.5 * erfc(float(bk_row["t_stat"]) / sqrt(2.0))
    assert float(bk_row["p_value_one_sided"]) > normal_p
    assert bool(bk_row["p_value_fdr"] >= bk_row["p_value_one_sided"])

    # Noise dataset: 30 random brokers on noisy zero-mean returns should yield minimal/zero FDR false positives
    noisy_prices = pd.DataFrame({
        "ticker": ["NOISE"] * 80,
        "date": pd.bdate_range("2026-01-05", periods=80),
        "close": 1000.0 * np.exp(np.cumsum(rng.normal(0.0, 0.015, size=80))),
    })
    noise_act = []
    for b_idx in range(30):
        chosen = rng.choice(70, size=10, replace=False)
        for idx in chosen:
            noise_act.append({
                "ticker": "NOISE",
                "date": noisy_prices.loc[idx, "date"],
                "broker_code": f"R{b_idx:02d}",
                "participant_type": "Lokal",
                "net_value": 500_000_000.0,
            })
    noise_res = analysis.broker_alpha_scan(
        ["NOISE"],
        horizon=5,
        min_events=5,
        group_by=("ticker", "broker_code"),
        activity=pd.DataFrame(noise_act),
        price_df=noisy_prices,
    )
    if not noise_res.empty:
        # FDR-adjusted significance must never trigger where p_value_fdr >= 0.05
        sig_rows = noise_res[noise_res["significant"]]
        assert (sig_rows["p_value_fdr"] < 0.05).all()
        assert int(noise_res["significant"].sum()) <= 1


def test_event_study_table_deduplication_and_end_date_cutoff():
    dates = pd.bdate_range("2026-01-05", periods=25)
    price_df = pd.DataFrame({
        "ticker": ["BBCA"] * 25,
        "date": dates,
        "close": [1000.0 + i * 10.0 for i in range(25)],
    })
    # 5 consecutive AKUMULASI days + 1 spaced event later (after end_date cutoff if truncated)
    broker_rows = []
    for idx in [1, 2, 3, 4, 5, 10, 18]:
        broker_rows.append({
            "ticker": "BBCA",
            "date": dates[idx],
            "bandar_signal": "AKUMULASI",
            "bandar_signal_score": 1,
            "foreign_net_broker": 1e9,
        })
    broker_df = pd.DataFrame(broker_rows)

    dedup = analysis.event_study_table(
        tickers=["BBCA"],
        horizons=(1, 3, 5),
        lookback_days=90,
        signals=["AKUMULASI"],
        price_df=price_df,
        broker_df=broker_df,
        end_date=dates[14],
        min_event_spacing=5,
    )
    # Consecutive days 1..5 collapse to index 1; index 10 is >= 5 days apart -> 2 events total; index 18 excluded by end_date
    assert len(dedup) == 2
    assert list(pd.to_datetime(dedup["signal_date"])) == [dates[1], dates[10]]
    # Verify t_plus_5d from index 10 cannot see dates after end_date (dates[14]) -> NaN
    assert pd.isna(dedup.iloc[1]["t_plus_5d"])


def test_causality_sparse_broker_calendar_alignment_and_holm_fdr():
    rng = np.random.default_rng(123)
    dates = pd.bdate_range("2026-01-05", periods=90)
    # Broker 'AK' leads returns by 1 trading day but is completely absent on ~35% of days (0 net value)
    ak_flow = np.where(np.arange(90) % 3 == 0, 0.0, rng.normal(0.0, 1.0, size=90))
    ret = np.zeros(90)
    for t in range(1, 90):
        ret[t] = 0.008 * ak_flow[t - 1] + rng.normal(0.0, 0.002)
    closes = 1000.0 * np.exp(np.cumsum(ret))

    prices = pd.DataFrame({"ticker": ["BMRI"] * 90, "date": dates, "close": closes})
    flow = pd.DataFrame({"ticker": ["BMRI"] * 90, "date": dates, "foreign_net_broker": ak_flow})

    # Omit zero-flow days for 'AK' in activity to test left-join calendar alignment
    act_rows = []
    for i, d in enumerate(dates):
        if ak_flow[i] != 0.0:
            act_rows.append({
                "ticker": "BMRI",
                "date": d,
                "broker_code": "AK",
                "participant_type": "Asing",
                "net_value": ak_flow[i] * 1e9,
            })
        # Add an uninformative sparse broker 'ZP'
        if i % 2 == 0:
            act_rows.append({
                "ticker": "BMRI",
                "date": d,
                "broker_code": "ZP",
                "participant_type": "Lokal",
                "net_value": float(rng.normal(0.0, 1e8)),
            })
    activity = pd.DataFrame(act_rows)

    res_f = analysis.causality_foreign_vs_price("BMRI", max_lags=4, lookback_days=90, prices=prices, flow=flow)
    assert res_f is not None
    assert "raw_min_p_value" in res_f
    assert res_f["min_p_value"] >= res_f["raw_min_p_value"]
    assert res_f["is_significant"] is True

    res_b = analysis.causality_by_broker("BMRI", top_n=5, max_lags=4, lookback_days=90, prices=prices, activity=activity)
    assert not res_b.empty
    assert "p_value_fdr" in res_b.columns
    ak_row = res_b[res_b["broker_code"] == "AK"].iloc[0]
    assert bool(ak_row["significant"]) is True
    assert float(ak_row["p_value_fdr"]) < 0.05
