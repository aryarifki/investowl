"""Tests for ownership source coverage and field provenance."""
from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from database import SessionLocal
from main import app
from services.ownership_sources import (
    SOURCE_SPECS,
    market_cap_provenance,
    measure_coverage,
)

client = TestClient(app)


def test_reference_families_are_flagged():
    families = {spec["family"]: spec for spec in SOURCE_SPECS}
    for name in ("ct_holders", "ct_sid", "ct_t5", "ct_groups"):
        assert families[name]["reference"] is True
    for name in ("prices", "shares", "issuer_shareholders", "broker_activity"):
        assert families[name]["reference"] is False


def test_market_cap_prefers_independent_inputs():
    cap = market_cap_provenance(
        price_close=1000.0,
        price_date="2026-10-23",
        price_source="prices",
        listed_shares=1_000_000.0,
        shares_as_of="2026-10-23",
        shares_source="company_shares",
        ct_market_cap_b=500.0,
    )
    assert cap["basis"] == "computed"
    assert cap["value"] == 1_000_000_000.0
    assert cap["independent"] is True
    assert cap["shares_as_of"] == "2026-10-23"


def test_market_cap_marks_ct_fallback_as_reported():
    cap = market_cap_provenance(
        price_close=None,
        price_date=None,
        price_source=None,
        listed_shares=None,
        shares_as_of=None,
        shares_source=None,
        ct_market_cap_b=12.5,
    )
    assert cap["basis"] == "reported"
    assert cap["value"] == 12_500_000_000.0
    assert cap["independent"] is False
    assert cap["source"] == "ct_baseline.ticker_meta"


def test_market_cap_is_unavailable_without_inputs():
    cap = market_cap_provenance(
        price_close=None,
        price_date=None,
        price_source=None,
        listed_shares=None,
        shares_as_of=None,
        shares_source=None,
    )
    assert cap["basis"] == "unavailable"
    assert cap["value"] is None
    assert cap["source"] is None


def test_measure_coverage_reports_real_tables_and_provenance():
    with SessionLocal() as db:
        payload = measure_coverage(db, include_reference=False, today=date(2026, 10, 25))
    by_family = {row["family"]: row for row in payload["sources"]}

    assert payload["reference_date"] == "2026-10-25"
    assert by_family["prices"]["status"] == "available"
    assert by_family["prices"]["rows"] > 0
    assert by_family["prices"]["tickers"] > 0
    assert by_family["prices"]["age_days"] is not None
    assert by_family["shares"]["status"] == "available"
    assert by_family["issuer_shareholders"]["as_of_column"] is None
    assert "Provenance belum terverifikasi" in " ".join(
        by_family["monthly_metrics"]["notes"]
    )
    assert all(row["reference_snapshot"] is False for row in payload["sources"])


def test_reference_family_labels_are_quarantined():
    with SessionLocal() as db:
        payload = measure_coverage(db, families=["ct_sid"], today=date(2026, 10, 25))
    row = payload["sources"][0]
    assert row["reference_snapshot"] is True
    assert row["granularity"] == "month"
    assert any("quarantined" in note for note in row["notes"])


def test_stock_response_exposes_field_level_sources():
    resp = client.get("/api/v1/ownership/stock/BBCA", headers={"x-forwarded-for": "10.10.0.11"})
    assert resp.status_code == 200
    data = resp.json()

    sources = data["profile"]["sources"]
    assert sources["price"] in {"prices", "ct_baseline"}
    assert sources["shares"] in {"company_shares", "ct_baseline.ticker_meta"}
    assert data["profile"]["market_cap_basis"] in {"computed", "reported", "unavailable"}
    assert "shares" in data["as_of"]
    assert "market_cap" in data["as_of"]
    assert data["data_quality"]["reference_snapshot"] == data["data_quality"]["ct_baseline"]
    if data["profile"]["market_cap_basis"] == "computed":
        assert sources["price"] == "prices"
        assert sources["shares"] == "company_shares"
