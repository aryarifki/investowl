"""Unit tests for staging ownership endpoints (KSEI & IDX BAE)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)
TEST_IP = "127.0.0.1"


def test_staging_overview():
    resp = client.get("/api/v1/ownership/staging/overview", headers={"x-forwarded-for": TEST_IP})
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ready"
    assert data["schema"] == "ownership_staging"
    assert "ksei" in data
    assert data["ksei"]["periods_count"] >= 1
    assert data["ksei"]["balancepos_items_count"] > 0
    assert "idx_bae" in data
    assert data["idx_bae"]["reports_count"] > 0


def test_staging_stock_profile():
    resp = client.get("/api/v1/ownership/staging/stock/BBRI", headers={"x-forwarded-for": TEST_IP})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ticker"] == "BBRI"
    assert len(data["composition_history"]) > 0
    latest = data["composition_history"][0]
    assert latest["total_shares"] is not None
    assert latest["pct_asing"] is not None
    assert latest["pct_ritel_pure"] is not None
    assert "local_breakdown" in latest
    assert "foreign_breakdown" in latest
    assert len(data["sid_history"]) > 0
    assert data["sid_history"][0]["total_shareholders"] > 0


def test_staging_parity_check():
    resp = client.get("/api/v1/ownership/staging/parity/BBRI", headers={"x-forwarded-for": TEST_IP})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ticker"] == "BBRI"
    assert data["months_compared"] > 0
    assert data["parity_status"] in ("EXCELLENT", "ACCEPTABLE")
    assert len(data["history"]) > 0
    first = data["history"][0]
    assert "retail_diff_pp" in first
    assert "foreign_diff_pp" in first


def test_staging_stock_not_found():
    resp = client.get("/api/v1/ownership/staging/stock/XYZFAKE", headers={"x-forwarded-for": TEST_IP})
    assert resp.status_code == 404
