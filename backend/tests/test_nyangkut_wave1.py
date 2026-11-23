"""Regression tests for Wave #1 Nyangkut Tracker KSEI integration and PBI/RAR math."""
from __future__ import annotations

from fastapi.testclient import TestClient

from main import app
from services.nyangkut_service import compute_pbi_rar_scores

client = TestClient(app)


def test_pbi_score_zero_when_not_underwater():
    rar, pbi = compute_pbi_rar_scores(
        retail_pct=25.0,
        retail_delta_mom=2.0,
        sid_change_pct=5.0,
        underwater_pct=15.0,
        estimated_nyangkut_pct=10.0,
    )
    assert rar > 0
    assert pbi == 0.0

    _, pbi_flat = compute_pbi_rar_scores(
        retail_pct=25.0,
        retail_delta_mom=0.0,
        sid_change_pct=0.0,
        underwater_pct=0.0,
        estimated_nyangkut_pct=0.0,
    )
    assert pbi_flat == 0.0


def test_nyangkut_summary_and_leaderboard_authentic_nonzero():
    client.post("/api/nyangkut/refresh")
    summary = client.get("/api/nyangkut/summary")
    assert summary.status_code == 200
    s_data = summary.json()
    assert s_data["totalStocksAnalyzed"] >= 1000
    assert s_data["totalTrackedSid"] > 15_000_000
    assert s_data["avgRetailNyangkutPct"] > 0.0
    assert s_data["heroStocksCount"] > 0

    lb = client.get("/api/nyangkut/leaderboard?limit=15")
    assert lb.status_code == 200
    lb_data = lb.json()
    assert len(lb_data) > 0
    scores = [row["pbiScore"] for row in lb_data]
    assert scores == sorted(scores, reverse=True)
    for row in lb_data:
        assert row["pbiScore"] > 0.0
        assert row["priceDropPct"] < 0.0


def test_nyangkut_stock_bbca_and_indf_authentic_ksei():
    bbca_resp = client.get("/api/nyangkut/stock/BBCA")
    assert bbca_resp.status_code == 200
    bbca = bbca_resp.json()
    assert bbca["totalSid"] > 500_000
    mcap_str = bbca["overviewStats"]["marketCap"]
    assert mcap_str.endswith(" M")
    mcap_m = int(mcap_str.replace(" M", "").replace(".", ""))
    assert 100_000 < mcap_m < 2_000_000
    assert len(bbca["trendCards"]) == 4

    indf_resp = client.get("/api/nyangkut/stock/INDF")
    assert indf_resp.status_code == 200
    indf = indf_resp.json()
    if indf["underwaterPct"] >= 0.0:
        assert indf["pbiScore"] == 0.0
