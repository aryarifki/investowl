"""Contract tests for the Ownership / Group / Explorer read layer."""
from __future__ import annotations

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
    assert data["data_quality"]["periodized_holdings"] is False
    assert data["data_quality"]["t5_transactions"] is False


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
    assert detail_data["data_quality"]["t5_transactions"] is False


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
