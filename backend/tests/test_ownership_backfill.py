"""Parser tests for the widened ownership backfill (no database required)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from services.ownership_staging import (
    composition_period_issue,
    parse_chart_payload,
    parse_company_info,
    parse_composition_payload,
    parse_majorholder_payload,
    parse_ubo_payload,
)


def _company_payload() -> dict:
    return {
        "data": {
            "id": "54",
            "symbol": "BBCA",
            "name": "Bank Central Asia Tbk.",
            "exchange": "IDX",
            "sector": "Keuangan",
            "sub_sector": "Bank",
            "status": "STATUS_ACTIVE",
            "country": "ID",
            "updated": "2026-10-23T00:00:00Z",
        }
    }


def _composition_payload() -> dict:
    return {
        "data": {
            "first_available_date": "2026-03-31",
            "last_available_date": "2026-09-30",
            "periods": [
                {
                    "report_date": "2026-09-30",
                    "total_shares": {"raw": "1000"},
                    "total_scrip": {"raw": "600"},
                    "total_scripless": {"raw": "400"},
                    "scrip_percentage": {"raw": 60},
                    "scripless_percentage": {"raw": 40},
                    "previous_report_date": "2026-08-31",
                    "compositions": [
                        {
                            "label": "DWIMURIA INVESTAMA ANDALAN",
                            "shares": {"raw": "600"},
                            "percentage": {"raw": 60},
                            "previous_shares": {"raw": "500"},
                            "previous_percentage": {"raw": 50},
                            "colors": {"light": "#111", "dark": "#222"},
                        },
                        {
                            "label": "Mutual Funds",
                            "shares": {"raw": "400"},
                            "percentage": {"raw": 40},
                            "previous_shares": {"raw": "500"},
                            "previous_percentage": {"raw": 50},
                            "colors": {"light": "#333", "dark": "#444"},
                        },
                    ],
                },
                {
                    "report_date": "2026-08-31",
                    "total_shares": {"raw": "1"},
                    "total_scrip": {"raw": "-1"},
                    "total_scripless": {"raw": "2"},
                    "scrip_percentage": {"raw": -100},
                    "scripless_percentage": {"raw": 200},
                    "compositions": [
                        {
                            "label": "DWIMURIA INVESTAMA ANDALAN",
                            "shares": {"raw": "600"},
                            "percentage": {"raw": 60000},
                            "previous_shares": {"raw": "500"},
                            "previous_percentage": {"raw": 50},
                        }
                    ],
                },
            ],
        }
    }


def _chart_payload() -> dict:
    return {
        "data": {
            "last_update": "5 Oct 26",
            "first_available_date": "2025-09",
            "last_available_date": "2026-09",
            "legend": [
                {
                    "item_name": "Local",
                    "chart_data": [
                        {
                            "date": "Sep 26",
                            "value": 31.110622,
                            "unix_date": "1790701200",
                            "shares": {"raw": "16318669340"},
                        }
                    ],
                },
                {
                    "item_name": "Foreign",
                    "chart_data": [
                        {
                            "date": "Sep 26",
                            "value": 68.88938,
                            "unix_date": "1790701200",
                            "shares": {"raw": "36135021780"},
                        }
                    ],
                },
            ],
            "summary": [
                {
                    "date": "Sep 26",
                    "unix_date": "1790701200",
                    "shares": {"raw": "52453691120"},
                    "percentage": {"raw": 100},
                }
            ],
        }
    }


def _majorholder_payload() -> dict:
    return {
        "data": {
            "is_more": False,
            "movement": [
                {
                    "id": "1000000439",
                    "name": "HENDRA TANUMIHARDJA",
                    "symbol": "BBCA",
                    "date": "25 Mar 26",
                    "previous": {"value": "193,206", "percentage": "0.0002"},
                    "current": {"value": "341,139", "percentage": "0.0003"},
                    "changes": {"value": "+147,933", "percentage": "+0.0001"},
                    "nationality": "NATIONALITY_TYPE_LOCAL",
                    "action_type": "ACTION_TYPE_BUY",
                    "data_source": {"label": "Sumber: IDX", "type": "SOURCE_TYPE_IDX"},
                    "broker_detail": {"code": "KI", "group": "BROKER_GROUP_LOCAL"},
                    "badges": ["SHAREHOLDER_BADGE_DIREKTUR"],
                    "is_estimated_price": False,
                    "price": {"raw": {"value": "6982"}},
                    "value": {"raw": {"value": "1032868206"}},
                }
            ],
        }
    }


def _ubo_payload() -> dict:
    return {
        "data": {
            "company_symbol": "BBCA",
            "from_report_date": "2026-08-31",
            "to_report_date": "2026-09-30",
            "owners": [
                {
                    "name": "ROBERT BUDI HARTONO",
                    "ownership_percentage": {
                        "to": {"raw": 55},
                        "from": {"raw": 55},
                    },
                    "subholdings": [
                        {
                            "name": "PT DWIMURIA INVESTAMA ANDALAN",
                            "ownership_percentage": {"to": {"raw": 55}},
                        }
                    ],
                }
            ],
        }
    }


def test_parse_company_info() -> None:
    meta = parse_company_info(_company_payload(), ticker="BBCA")
    assert meta["company_id"] == 54
    assert meta["ticker"] == "BBCA"
    assert meta["name"] == "Bank Central Asia Tbk."
    assert meta["source_endpoint"] == "/emitten/BBCA/info"


def test_parse_composition_keeps_valid_and_skips_corrupt_period() -> None:
    parsed = parse_composition_payload(_composition_payload(), ticker="BBCA")
    assert [item["period"]["report_date"] for item in parsed["periods"]] == [
        date(2026, 9, 30)
    ]
    assert parsed["skipped_periods"][0]["report_date"] == date(2026, 8, 31)
    assert "percentage" in parsed["skipped_periods"][0]["reason"]

    period = parsed["periods"][0]["period"]
    assert period["total_shares"] == Decimal("1000")
    assert period["scrip_pct"] == Decimal("60")
    items = parsed["periods"][0]["items"]
    assert items[0]["item_kind"] == "named_holder"
    assert items[1]["item_kind"] == "category"
    assert items[0]["pct"] == Decimal("60")


def test_composition_all_invalid_raises() -> None:
    payload = _composition_payload()
    payload["data"]["periods"] = payload["data"]["periods"][1:]
    with pytest.raises(ValueError, match="periods valid"):
        parse_composition_payload(payload, ticker="BBCA")


def test_composition_period_issue_detects_share_total_mismatch() -> None:
    issue = composition_period_issue(
        {"total_shares": Decimal("1000"), "scrip_pct": Decimal("50"), "scripless_pct": Decimal("50")},
        [
            {"shares": Decimal("600"), "pct": Decimal("60")},
            {"shares": Decimal("400"), "pct": Decimal("40")},
        ],
    )
    assert issue is None
    mismatch = composition_period_issue(
        {"total_shares": Decimal("1"), "scrip_pct": Decimal("50"), "scripless_pct": Decimal("50")},
        [{"shares": Decimal("600"), "pct": Decimal("60000")}],
    )
    assert mismatch is not None


def test_parse_chart_uses_jakarta_month_end() -> None:
    parsed = parse_chart_payload(_chart_payload(), ticker="BBCA", value_year=12)
    assert parsed["first_available_date"] == date(2025, 9, 1)
    assert parsed["last_available_date"] == date(2026, 9, 1)
    assert len(parsed["points"]) == 2
    foreign = next(point for point in parsed["points"] if point["category"] == "Foreign")
    assert foreign["point_date"] == date(2026, 9, 30)
    assert foreign["pct"] == Decimal("68.88938")
    assert foreign["total_shares"] == Decimal("52453691120")


def test_parse_majorholder() -> None:
    parsed = parse_majorholder_payload(_majorholder_payload(), ticker="BBCA")
    assert parsed["is_more"] is False
    assert len(parsed["movements"]) == 1
    row = parsed["movements"][0]
    assert row["movement_date"] == date(2026, 3, 25)
    assert row["previous_shares"] == Decimal("193206")
    assert row["change_shares"] == Decimal("147933")
    assert row["action_type"] == "BUY"
    assert row["broker_code"] == "KI"
    assert row["price"] == Decimal("6982")
    assert row["value"] == Decimal("1032868206")


def test_parse_ubo() -> None:
    parsed = parse_ubo_payload(_ubo_payload(), ticker="BBCA")
    assert parsed["from_report_date"] == date(2026, 8, 31)
    assert parsed["to_report_date"] == date(2026, 9, 30)
    assert parsed["owners"][0]["name"] == "ROBERT BUDI HARTONO"
    assert parsed["owners"][0]["pct_to"] == Decimal("55")
    assert parsed["owners"][0]["subholdings"][0]["pct_to"] == 55.0


def test_ubo_missing_dates_is_treated_as_no_data() -> None:
    from scripts import backfill_ownership as backfill

    assert backfill._is_no_data(
        ValueError("UBO tidak memiliki from_report_date/to_report_date")
    )
