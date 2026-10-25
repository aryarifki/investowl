"""Unit tests for the isolated ownership staging parser."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from services.ownership_staging import _dec, label_date, parse_payload


def _payload() -> dict:
    return {
        "data": {
            "id": 54,
            "symbol": "BBCA",
            "name": "BANK CENTRAL ASIA Tbk",
            "report_date": "30 Jun 26",
            "first_available_date": "2026-02-27",
            "last_available_date": "2026-09-30",
            "grand_total": {
                "percentage": {"raw": 58.18, "formatted": "58.18%"},
                "total_shares": {"raw": "71721256835", "formatted": "71.72 B"},
            },
            "holders": [
                {
                    "investor": {
                        "id": 8911,
                        "name": "DWIMURIA INVESTAMA ANDALAN",
                        "investor_type": {"raw": "CP", "formatted": "CP"},
                        "location": {"raw": "L", "formatted": "Local"},
                        "nationality": {"raw": "", "formatted": "-"},
                        "domicile": {"raw": "INDONESIA", "formatted": "INDONESIA"},
                        "investor_classification": {"raw": "Corporate", "formatted": "Corporate"},
                    },
                    "shareholding": {
                        "scripless": {"raw": "0"},
                        "scrip": {"raw": "67729950000"},
                        "total_shares": {"raw": "67729950000"},
                        "percentage": {"raw": 54.94},
                    },
                    "previous_shareholding": {
                        "total_shares": {"raw": "67729950000"},
                        "percentage": {"raw": 54.94},
                    },
                    "change": {
                        "total_shares": {"raw": "0"},
                        "percentage": {"raw": 0},
                        "scrip": {"absolute": {"raw": "0"}},
                        "scripless": {"absolute": {"raw": "0"}},
                    },
                },
                {
                    "investor": {
                        "id": 11460,
                        "name": "ANTHONI SALIM",
                        "investor_type": {"raw": "I", "formatted": "Individual"},
                        "location": {"raw": "L", "formatted": "Local"},
                        "nationality": {"raw": "", "formatted": "-"},
                        "domicile": {"raw": "INDONESIA", "formatted": "INDONESIA"},
                        "investor_classification": {"raw": "Individual", "formatted": "Individual"},
                    },
                    "shareholding": {
                        "scripless": {"raw": "1416306835"},
                        "scrip": {"raw": "0"},
                        "total_shares": {"raw": "1416306835"},
                        "percentage": {"raw": 1.15},
                    },
                    "previous_shareholding": None,
                    "change": None,
                },
            ],
        }
    }


def test_parse_payload_normalizes_period_and_holders():
    parsed = parse_payload(_payload(), ticker="BBCA", report_date=date(2026, 6, 30))
    period = parsed["period"]
    assert period["company_id"] == 54
    assert period["holder_count"] == 2
    assert period["holder_total_pct"] == Decimal("58.18")
    assert period["first_available_date"] == date(2026, 2, 27)
    assert period["last_available_date"] == date(2026, 9, 30)

    first = parsed["holders"][0]
    assert first["investor_id"] == 8911
    assert first["pct"] == Decimal("54.94")
    assert first["scrip"] == Decimal("67729950000")
    assert first["scripless"] == Decimal("0")
    assert first["classification"] == "Corporate"
    assert first["source"] == "stockbit_exodus"

    second = parsed["holders"][1]
    assert second["previous_total_shares"] is None
    assert second["change_shares"] is None


def test_duplicate_investor_id_is_rejected():
    payload = _payload()
    payload["data"]["holders"].append(dict(payload["data"]["holders"][0]))
    with pytest.raises(ValueError, match="duplikat"):
        parse_payload(payload, ticker="BBCA", report_date=date(2026, 6, 30))


def test_symbol_mismatch_is_rejected():
    with pytest.raises(ValueError, match="tidak cocok"):
        parse_payload(_payload(), ticker="BBRI", report_date=date(2026, 6, 30))


def test_report_date_mismatch_is_rejected():
    with pytest.raises(ValueError, match="tidak cocok"):
        parse_payload(_payload(), ticker="BBCA", report_date=date(2026, 9, 30))


def test_missing_investor_id_is_rejected():
    payload = _payload()
    payload["data"]["holders"][0]["investor"].pop("id")
    with pytest.raises(ValueError, match="investor.id"):
        parse_payload(payload, ticker="BBCA", report_date=date(2026, 6, 30))


def test_empty_holders_is_rejected():
    payload = _payload()
    payload["data"]["holders"] = []
    with pytest.raises(ValueError, match="holders"):
        parse_payload(payload, ticker="BBCA", report_date=date(2026, 6, 30))


def test_helpers_handle_commas_and_labels():
    assert _dec("1,234,567") == Decimal("1234567")
    assert _dec("-") is None
    assert label_date("27 Feb 26") == date(2026, 2, 27)
    assert label_date("30 Jun 2026") == date(2026, 6, 30)
