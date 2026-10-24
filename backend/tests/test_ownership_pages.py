"""Contract tests for the Ownership / Group / Explorer read layer."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_stock_ownership_returns_real_snapshot():
    resp = client.get("/api/v1/ownership/stock/BBCA")
    assert resp.status_code == 200
    data = resp.json()

    assert data["ticker"] == "BBCA"
    assert data["holders"]
    assert data["summary"]["controlling_pct"] > 50
    assert data["composition"]["basis"] in {
        "monthly_ownership_metrics",
        "company_shareholders_snapshot",
    }
    assert isinstance(data["data_quality"]["periodized_holdings"], bool)
    assert isinstance(data["data_quality"]["t5_transactions"], bool)
    if data["data_quality"]["periodized_holdings"]:
        assert data.get("ct_holders")
    assert data["profile"]["shares_outstanding"] is not None
    assert data["profile"]["market_cap"] is not None


def test_stock_ownership_unknown_ticker_returns_404():
    resp = client.get("/api/v1/ownership/stock/ZZZZ")
    assert resp.status_code == 404


def test_investor_search_and_detail():
    search = client.get("/api/v1/ownership/investors", params={"q": "Dwimuria"})
    assert search.status_code == 200
    results = search.json()["results"]
    assert results
    assert results[0]["ticker_count"] >= 1

    detail = client.get(
        "/api/v1/ownership/investors/detail",
        params={"name": results[0]["name"]},
    )
    assert detail.status_code == 200
    data = detail.json()
    assert data["summary"]["ticker_count"] >= 1
    assert data["data_quality"]["gl"] is False


def test_market_overview_uses_idx_index_summary():
    resp = client.get("/api/v1/ownership/market", params={"history_limit": 60})
    assert resp.status_code == 200
    data = resp.json()

    assert data["index"]["code"] == "COMPOSITE"
    assert data["index"]["close"] > 0
    assert data["history"]
    assert data["breadth"]["total"] > 0
    assert "foreign_flow" in data
    assert data["ownership_coverage"]["composition_available"] is False


def test_groups_and_detail():
    groups = client.get("/api/v1/ownership/groups")
    assert groups.status_code == 200
    data = groups.json()
    assert data["groups"]
    assert data["top_groups"]
    assert data["coverage"]["mapped_groups"] >= 1

    group_id = data["groups"][0]["id"]
    detail = client.get(f"/api/v1/ownership/groups/{group_id}")
    assert detail.status_code == 200
    detail_data = detail.json()
    assert detail_data["group"]["id"] == group_id
    assert detail_data["constituents"]
    assert isinstance(detail_data["data_quality"]["t5_transactions"], bool)
    assert isinstance(detail_data.get("transactions"), list)
    if data["coverage"].get("ct_baseline"):
        assert data["coverage"]["mapped_groups"] == 29
        assert data["coverage"]["market_cap_available"] is True


def test_stock_t5_and_sid_from_ct_baseline():
    resp = client.get("/api/v1/ownership/stock/ABDA")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data.get("transactions"), list)
    assert data.get("t5_summary") is not None
    assert data["t5_summary"]["count"] == len(data["transactions"])
    assert isinstance(data.get("ct_sid_history"), list)


def test_group_t5_from_ct_baseline():
    groups = client.get("/api/v1/ownership/groups").json()
    if not groups["coverage"].get("ct_baseline"):
        return
    if not any(group["id"] == "astra-group" for group in groups["groups"]):
        return
    detail = client.get("/api/v1/ownership/groups/astra-group")
    assert detail.status_code == 200
    data = detail.json()
    assert data.get("transactions")
    assert data["data_quality"]["t5_transactions"] is True
    assert data["t5_summary"]["count"] == len(data["transactions"])


def test_group_detail_unknown_returns_404():
    resp = client.get("/api/v1/ownership/groups/tidak-ada")
    assert resp.status_code == 404


def test_explorer_stocks_and_investors():
    stocks = client.get(
        "/api/v1/ownership/explorer",
        params={"mode": "stocks", "condition": "controlling_high", "limit": 5},
    )
    assert stocks.status_code == 200
    stock_data = stocks.json()
    assert stock_data["mode"] == "stocks"
    assert stock_data["results"]
    assert all(row["controlling_pct"] >= 50 for row in stock_data["results"])

    investors = client.get(
        "/api/v1/ownership/explorer",
        params={"mode": "investors", "condition": "multi_holding", "limit": 5},
    )
    assert investors.status_code == 200
    investor_data = investors.json()
    assert investor_data["mode"] == "investors"
    assert investor_data["results"]
    assert all(row["ticker_count"] >= 5 for row in investor_data["results"])


def test_explorer_stock_filters_and_sorting():
    resp = client.get(
        "/api/v1/ownership/explorer",
        params={
            "mode": "stocks",
            "condition": "all",
            "sector": "Barang Baku",
            "min_holders": 2,
            "sort": "holders",
            "order": "desc",
            "limit": 10,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "stocks"
    assert data["results"]
    assert all(row["sector"] == "Barang Baku" for row in data["results"])
    assert all(row["holder_count"] >= 2 for row in data["results"])
    counts = [row["holder_count"] for row in data["results"]]
    assert counts == sorted(counts, reverse=True)

    inflow = client.get(
        "/api/v1/ownership/explorer",
        params={"mode": "stocks", "foreign_flow": "inflow", "limit": 5},
    )
    assert inflow.status_code == 200
    assert all(
        row["foreign_5d"] is not None and row["foreign_5d"] > 0
        for row in inflow.json()["results"]
    )


def test_explorer_market_cap_filter_and_sort():
    resp = client.get(
        "/api/v1/ownership/explorer",
        params={
            "mode": "stocks",
            "min_market_cap_b": 100000,
            "sort": "market_cap",
            "order": "desc",
            "limit": 10,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["results"]
    assert data["data_quality"]["market_cap"] is True
    assert all(
        row["market_cap_b"] is not None and row["market_cap_b"] >= 100000
        for row in data["results"]
    )
    caps = [row["market_cap_b"] for row in data["results"]]
    assert caps == sorted(caps, reverse=True)


def test_explorer_stock_pagination_does_not_repeat_rows():
    first = client.get(
        "/api/v1/ownership/explorer",
        params={"mode": "stocks", "sort": "ticker", "order": "asc", "limit": 2, "offset": 0},
    )
    second = client.get(
        "/api/v1/ownership/explorer",
        params={"mode": "stocks", "sort": "ticker", "order": "asc", "limit": 2, "offset": 2},
    )
    assert first.status_code == 200
    assert second.status_code == 200
    first_data = first.json()
    second_data = second.json()
    assert first_data["total"] >= 4
    assert first_data["limit"] == 2
    assert first_data["offset"] == 0
    first_tickers = {row["ticker"] for row in first_data["results"]}
    second_tickers = {row["ticker"] for row in second_data["results"]}
    assert first_tickers.isdisjoint(second_tickers)


def test_explorer_investor_filters_and_sorting():
    resp = client.get(
        "/api/v1/ownership/explorer",
        params={
            "mode": "investors",
            "min_tickers": 5,
            "sort": "max_pct",
            "order": "desc",
            "limit": 10,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["results"]
    assert all(row["ticker_count"] >= 5 for row in data["results"])
    max_pcts = [row["max_pct"] for row in data["results"]]
    assert max_pcts == sorted(max_pcts, reverse=True)


def test_explorer_unknown_sort_returns_400():
    resp = client.get(
        "/api/v1/ownership/explorer",
        params={"mode": "stocks", "sort": "not_a_column"},
    )
    assert resp.status_code == 400

    resp = client.get(
        "/api/v1/ownership/explorer",
        params={"mode": "investors", "sort": "not_a_column"},
    )
    assert resp.status_code == 400


def test_ct_investor_search_includes_names_missing_from_index():
    resp = client.get(
        "/api/v1/ownership/investors/ct",
        params={"q": "Uob Kay Hian", "limit": 10},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["source"] == "ct_baseline"
    names = {row["name"]: row for row in data["results"]}
    assert "Uob Kay Hian Pte Ltd" in names
    missing = names.get("Uob Kay Hian Private Limited")
    assert missing is not None
    assert missing["in_index"] is False


def test_ct_investor_detail_peak_capital_gl_and_cross_stock_t5():
    resp = client.get(
        "/api/v1/ownership/investors/ct/detail",
        params={"name": "Bakrie Kalila Investment"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "Bakrie Kalila Investment"
    assert data["lf_label"] == "Local Corporate"
    assert data["summary"]["ticker_count"] == 1
    assert data["summary"]["gl_rp_m"] == pytest.approx(-729.1853, abs=0.01)
    assert data["summary"]["gl_pct"] == pytest.approx(-14.8203, abs=0.01)
    assert data["holdings"][0]["ticker"] == "ENRG"
    assert data["holdings"][0]["status"] == "both"
    assert data["transactions"]
    assert data["transactions"][0]["ticker"] == "ENRG"
    assert data["data_quality"]["periodized_holdings"] is True
    assert data["data_quality"]["t5_transactions"] is True
    assert data["data_quality"]["gl"] is True


def test_ct_investor_detail_unknown_returns_404():
    resp = client.get(
        "/api/v1/ownership/investors/ct/detail",
        params={"name": "Investor Tidak Ada"},
    )
    assert resp.status_code == 404


def test_ct_explorer_default_combination_and_advanced_counts():
    default = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "stocks",
            "category": "kepemilikan",
            "condition": "bertambah",
            "ranges": ">10",
            "mktcap_tier": "big",
        },
    )
    assert default.status_code == 200
    assert default.json()["total"] == 0

    retail = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "stocks",
            "category": "advanced",
            "condition": "retailRendah",
            "retail_ranges": "<1,1-3,3-5",
            "limit": 200,
        },
    )
    assert retail.status_code == 200
    retail_data = retail.json()
    assert retail_data["total"] == 264
    assert "ABDA" in {row["ticker"] for row in retail_data["results"]}

    investors = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "investors",
            "category": "advanced",
            "condition": "investorAktif",
            "limit": 200,
        },
    )
    assert investors.status_code == 200
    investor_data = investors.json()
    assert investor_data["total"] == 61
    assert all(row["count"] >= 5 for row in investor_data["results"])

    nambah = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "investors",
            "category": "advanced",
            "condition": "investorNambah",
            "investor_origin": "Local",
            "investor_types": "ID,CP,IB,OTHER",
            "limit": 200,
        },
    )
    assert nambah.status_code == 200
    assert nambah.json()["total"] == 66
    assert any(row["name"] == "Bakrie Kalila Investment" for row in nambah.json()["results"])

    for condition, expected in (("portofolioNaik", 639), ("portofolioTurun", 2436)):
        portfolio = client.get(
            "/api/v1/ownership/explorer/ct",
            params={
                "mode": "investors",
                "category": "advanced",
                "condition": condition,
                "investor_origin": "Local",
                "investor_types": "ID,CP,IB,OTHER",
                "portfolio_ranges": "<3,3-10,>10",
                "limit": 200,
            },
        )
        assert portfolio.status_code == 200
        assert portfolio.json()["total"] == expected


def test_ct_explorer_sort_keys():
    # sid_value / sid_amount / sid_pct need the SID stock view.
    sid_params = {
        "mode": "stocks",
        "category": "kepemilikan",
        "condition": "sidNaik",
        "ranges": ">10,3-10,1-3,<1",
        "mktcap_tier": "big",
        "limit": 50,
    }

    sid_value = client.get(
        "/api/v1/ownership/explorer/ct",
        params={**sid_params, "sort": "sid_value", "order": "desc"},
    )
    assert sid_value.status_code == 200
    sid_value_rows = sid_value.json()["results"]
    assert sid_value_rows
    sid_values = [row["sid"] for row in sid_value_rows]
    assert sid_values == sorted(sid_values, reverse=True)

    sid_amount = client.get(
        "/api/v1/ownership/explorer/ct",
        params={**sid_params, "sort": "sid_amount", "order": "desc"},
    )
    assert sid_amount.status_code == 200
    sid_amount_rows = sid_amount.json()["results"]
    assert sid_amount_rows
    sid_amounts = [abs(row["sid_change"]) for row in sid_amount_rows]
    assert sid_amounts == sorted(sid_amounts, reverse=True)

    sid_pct = client.get(
        "/api/v1/ownership/explorer/ct",
        params={**sid_params, "sort": "sid_pct", "order": "desc"},
    )
    assert sid_pct.status_code == 200
    sid_pct_rows = sid_pct.json()["results"]
    assert sid_pct_rows
    sid_pcts = [abs(row["net_pct"]) for row in sid_pct_rows]
    assert sid_pcts == sorted(sid_pcts, reverse=True)

    # sid_change is the SID trend column of the advanced stock view.
    sid_change = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "stocks",
            "category": "advanced",
            "condition": "sid3Naik",
            "mktcap_tier": "big",
            "sort": "sid_change",
            "order": "desc",
            "limit": 50,
        },
    )
    assert sid_change.status_code == 200
    sid_change_rows = sid_change.json()["results"]
    assert sid_change_rows
    sid_changes = [abs(row["sid_change"]) for row in sid_change_rows]
    assert sid_changes == sorted(sid_changes, reverse=True)

    # latest is the retail percentage column of retailRendah.
    latest = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "stocks",
            "category": "advanced",
            "condition": "retailRendah",
            "sort": "latest",
            "order": "desc",
            "limit": 50,
        },
    )
    assert latest.status_code == 200
    latest_rows = latest.json()["results"]
    assert latest_rows
    latest_values = [row["latest"] for row in latest_rows]
    assert latest_values == sorted(latest_values, reverse=True)

    # abs_value is the aggregate absolute T5 value of active investors.
    abs_value = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "investors",
            "category": "advanced",
            "condition": "investorAktif",
            "investor_origin": "Local",
            "investor_types": "ID,CP,IB,OTHER",
            "sort": "abs_value",
            "order": "desc",
            "limit": 50,
        },
    )
    assert abs_value.status_code == 200
    abs_value_rows = abs_value.json()["results"]
    assert abs_value_rows
    abs_values = [row["abs_value_m"] for row in abs_value_rows]
    assert abs_values == sorted(abs_values, reverse=True)


def test_ct_explorer_investor_ownership_and_types():
    resp = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "investors",
            "category": "kepemilikan",
            "condition": "bertambah",
            "ranges": ">10,5-10,1-5,<1",
            "investor_origin": "Local",
            "investor_types": "ID,CP,IB,OTHER",
            "limit": 200,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 387
    assert all(row["matches"] for row in data["results"])
    assert all(row["match_count"] == len(row["matches"]) for row in data["results"])

    foreign = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "investors",
            "category": "kepemilikan",
            "condition": "bertambah",
            "ranges": ">10,5-10,1-5,<1",
            "investor_origin": "Foreign",
            "investor_types": "CP,IB,ID,MF,OTHER",
            "limit": 200,
        },
    )
    assert foreign.status_code == 200
    assert foreign.json()["results"]


def test_ct_explorer_sort_pagination_and_validation():
    # Keep the contract test independent of Redis-backed per-IP limits shared
    # with other local/test-client traffic.
    test_ip = "198.51.100.42"
    first = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "stocks",
            "category": "kepemilikan",
            "condition": "sidNaik",
            "ranges": ">10,3-10,1-3,<1",
            "mktcap_tier": "big",
            "sort": "ticker",
            "order": "asc",
            "limit": 2,
            "offset": 0,
        },
        headers={"x-forwarded-for": test_ip},
    )
    second = client.get(
        "/api/v1/ownership/explorer/ct",
        params={
            "mode": "stocks",
            "category": "kepemilikan",
            "condition": "sidNaik",
            "ranges": ">10,3-10,1-3,<1",
            "mktcap_tier": "big",
            "sort": "ticker",
            "order": "asc",
            "limit": 2,
            "offset": 2,
        },
        headers={"x-forwarded-for": test_ip},
    )
    assert first.status_code == 200
    assert second.status_code == 200
    first_tickers = {row["ticker"] for row in first.json()["results"]}
    second_tickers = {row["ticker"] for row in second.json()["results"]}
    assert first_tickers.isdisjoint(second_tickers)

    bad_condition = client.get(
        "/api/v1/ownership/explorer/ct",
        params={"mode": "stocks", "category": "kepemilikan", "condition": "tidak_ada"},
        headers={"x-forwarded-for": test_ip},
    )
    assert bad_condition.status_code == 400

    bad_sort = client.get(
        "/api/v1/ownership/explorer/ct",
        params={"mode": "stocks", "category": "kepemilikan", "condition": "bertambah", "sort": "not_a_column"},
        headers={"x-forwarded-for": test_ip},
    )
    assert bad_sort.status_code == 400
