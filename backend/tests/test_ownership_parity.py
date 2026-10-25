"""Unit tests for CT/Exodus name normalization and CT slot dates."""
from __future__ import annotations

from datetime import date

import pytest

from services.ownership_parity import ct_holder_periods, parse_indonesian_date
from services.ownership_staging import (
    alias_rows,
    canonical_holder_name,
    normalize_holder_name,
)


def test_normalize_removes_legal_forms_and_titles():
    assert (
        normalize_holder_name(
            "Perusahaan Perseroan (Persero) PT Danantara Asset Management"
        )
        == "PERUSAHAAN DANANTARA ASSET MANAGEMENT"
    )
    assert normalize_holder_name("Astra International Tbk") == "ASTRA INTERNATIONAL"
    assert (
        normalize_holder_name("Arita Engineering Sdn Bhd")
        == "ARITA ENGINEERING"
    )
    assert (
        normalize_holder_name("Sphere Corporation Sdn Bhd")
        == "SPHERE"
    )
    assert normalize_holder_name("IR. T. PERMADI RACHMAT") == "T PERMADI RACHMAT"
    assert (
        normalize_holder_name("Bangkok Bank Public Company Limited")
        == "BANGKOK BANK PUBLIC"
    )
    assert (
        normalize_holder_name("Korea South-East Power Co Ltd")
        == "KOREA SOUTH EAST POWER"
    )
    assert (
        normalize_holder_name("Morgan Stanley And Co LLC Client Account")
        == "MORGAN STANLEY AND CLIENT ACCOUNT"
    )
    assert (
        normalize_holder_name("Citibank New York S A Orbis Sicav")
        == "CITIBANK NEW YORK ORBIS SICAV"
    )


def test_alias_rows_are_normalized_unique_and_chain_free():
    rows = alias_rows("tester")
    assert len(rows) >= 15

    aliases = [row[0] for row in rows]
    assert len(aliases) == len(set(aliases))
    assert all(row[0] != row[1] for row in rows)
    assert all(row[2] > 0 for row in rows)
    assert all(row[3] == "tester" for row in rows)

    alias_map = {row[0]: row[1] for row in rows}
    assert alias_map["ASTRA"] == "ASTRA INTERNATIONAL"
    assert alias_map["MORGAN STANLEY"] == "MORGAN STANLEY AND CLIENT ACCOUNT"
    assert alias_map["YULISAR K"] == "YULISAR KHIAT"
    assert alias_map["SAJIR"] == "SAJIR 9"
    assert alias_map["UNILEVER INDONESIA"] == "UNILEVER INDONESIA HOLDING"
    assert all(canonical not in alias_map for canonical in alias_map.values())


def test_canonical_holder_name_applies_alias_and_falls_back():
    alias_map = {
        "ASTRA": "ASTRA INTERNATIONAL",
        "MORGAN STANLEY": "MORGAN STANLEY AND CLIENT ACCOUNT",
    }
    assert (
        canonical_holder_name("Astra International Tbk", alias_map)
        == "ASTRA INTERNATIONAL"
    )
    assert canonical_holder_name("ASTRA", alias_map) == "ASTRA INTERNATIONAL"
    assert (
        canonical_holder_name("Bangkok Bank Public Company Limited", alias_map)
        == "BANGKOK BANK PUBLIC"
    )
    assert canonical_holder_name("Unknown Holder", alias_map) == "UNKNOWN HOLDER"


def test_parse_indonesian_date():
    assert parse_indonesian_date("31 Agustus 2026") == date(2026, 8, 31)
    assert parse_indonesian_date("30 September 2026") == date(2026, 9, 30)
    assert parse_indonesian_date("31 agustus 2026") == date(2026, 8, 31)
    with pytest.raises(ValueError):
        parse_indonesian_date("2026-08-31")


class _FakeCursor:
    def __init__(self, row):
        self._row = row

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, *args, **kwargs):
        return None

    def fetchone(self):
        return self._row


class _FakeConn:
    def __init__(self, row):
        self._row = row

    def cursor(self):
        return _FakeCursor(self._row)


def test_ct_holder_periods_uses_metadata_dates():
    conn = _FakeConn(
        (
            {
                "date_mei": "31 Agustus 2026",
                "date_jun": "30 September 2026",
                "month_prev": "Agustus",
                "month_curr": "September",
            },
        )
    )
    assert ct_holder_periods(conn) == {
        "mei": date(2026, 8, 31),
        "jun": date(2026, 9, 30),
    }


def test_ct_holder_periods_rejects_missing_metadata():
    with pytest.raises(ValueError):
        ct_holder_periods(_FakeConn(None))
