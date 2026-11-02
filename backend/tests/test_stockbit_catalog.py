"""Tests for Stockbit conglomerate catalog integration and metadata endpoints."""
from __future__ import annotations

import pytest
from unittest.mock import patch
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)
TEST_IP = "127.0.0.1"


def test_ownership_groups_have_catalog_fields():
    """Verify /api/v1/ownership/groups returns logo_url and catalog_code."""
    resp = client.get("/api/v1/ownership/groups", headers={"x-forwarded-for": TEST_IP})
    assert resp.status_code == 200
    data = resp.json()
    assert "groups" in data
    assert len(data["groups"]) >= 33

    # Look for known catalog group (danantara or barito-group)
    danantara = next((g for g in data["groups"] if g["id"] == "danantara"), None)
    assert danantara is not None
    assert danantara.get("catalog_code") == "DANANTARA"
    assert danantara.get("logo_url") is not None
    assert "stockbit" in danantara["logo_url"] or danantara["logo_url"].startswith("http")


def test_ownership_group_detail_has_catalog_fields():
    """Verify /api/v1/ownership/groups/{group_id} includes logo_url and catalog_code."""
    resp = client.get("/api/v1/ownership/groups/danantara", headers={"x-forwarded-for": TEST_IP})
    assert resp.status_code == 200
    data = resp.json()
    assert "group" in data
    group = data["group"]
    assert group["id"] == "danantara"
    assert group.get("catalog_code") == "DANANTARA"
    assert group.get("logo_url") is not None
    assert "constituents" in data
    assert len(data["constituents"]) > 0


def test_shareholders_groups_endpoint_has_catalog_fields():
    """Verify /api/bandar/shareholders/groups includes logo_url and catalog_code."""
    resp = client.get("/api/bandar/shareholders/groups", headers={"x-forwarded-for": TEST_IP})
    assert resp.status_code == 200
    data = resp.json()
    assert "groups" in data
    assert len(data["groups"]) >= 8
    # Check that groups have logo_url populated
    groups_with_logo = [g for g in data["groups"] if g.get("logo_url")]
    assert len(groups_with_logo) > 0


def test_sync_catalog_endpoint_mocked():
    """Verify POST /api/v1/ownership/groups/sync-catalog triggers sync routine."""
    mock_result = {
        "status": "success",
        "catalogs_synced": 33,
        "members_synced": 339,
        "unique_tickers": 273,
    }
    with patch("services.stockbit_catalog.sync_conglomerate_catalogs", return_value=mock_result) as mock_sync:
        resp = client.post("/api/v1/ownership/groups/sync-catalog", headers={"x-forwarded-for": TEST_IP})
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "success"
        assert data["catalogs_synced"] == 33
        assert data["unique_tickers"] == 273
        mock_sync.assert_called_once()
