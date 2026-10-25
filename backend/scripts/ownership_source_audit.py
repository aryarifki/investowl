#!/usr/bin/env python3
"""Read-only coverage audit for ownership data sources.

Usage:
    ./venv/bin/python scripts/ownership_source_audit.py
    ./venv/bin/python scripts/ownership_source_audit.py --json
    ./venv/bin/python scripts/ownership_source_audit.py --no-reference
    ./venv/bin/python scripts/ownership_source_audit.py --family prices --family shares

This script performs SELECT-only measurement. It does not ingest, mutate, or
touch the signal path.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from database import SessionLocal  # noqa: E402
from services.ownership_sources import measure_coverage  # noqa: E402

_COLUMNS = (
    ("family", 22),
    ("source", 22),
    ("status", 10),
    ("rows", 10),
    ("tickers", 8),
    ("max_as_of", 12),
    ("age_days", 8),
    ("ref", 4),
)


def _format(value) -> str:
    return "-" if value is None else str(value)


def _print_table(payload: dict) -> None:
    header = "  ".join(name.ljust(width) for name, width in _COLUMNS)
    print(f"reference_date: {payload['reference_date']}")
    print(header)
    print("-" * len(header))
    for row in payload["sources"]:
        cells = (
            row["family"][:22],
            str(row["source"])[:22],
            row["status"],
            _format(row["rows"]),
            _format(row["tickers"]),
            _format(row["max_as_of"]),
            _format(row["age_days"]),
            "yes" if row["reference_snapshot"] else "no",
        )
        print("  ".join(str(c).ljust(width) for c, (_, width) in zip(cells, _COLUMNS)))
        for field, rate in row["non_null_rates"].items():
            print(f"    non-null {field}: {rate:.1%}")
        for note in row["notes"]:
            print(f"    note: {note}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Cetak JSON mentah.")
    parser.add_argument(
        "--no-reference",
        action="store_true",
        help="Sembunyikan keluarga data snapshot referensi (ct_baseline).",
    )
    parser.add_argument(
        "--family",
        action="append",
        dest="families",
        help="Batasi ke satu keluarga data (boleh diulang).",
    )
    args = parser.parse_args()

    with SessionLocal() as db:
        payload = measure_coverage(
            db,
            families=args.families,
            include_reference=not args.no_reference,
        )

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    else:
        _print_table(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
