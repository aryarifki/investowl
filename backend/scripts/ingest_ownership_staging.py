"""Ingest normalized Stockbit Exodus payloads into ``ownership_staging``.

This script writes only to the isolated staging schema. It does not touch
``public``, ``ct_baseline``, the signal tables, the routers, or the scheduler.

Usage (from ``/root/investowl/backend``)::

    ./venv/bin/python scripts/ingest_ownership_staging.py \
        --dir /tmp/opencode/ownership_probe/holders

Optional::

    --tickers BBCA,BBRI --periods 2026-06-30,2026-09-30 --dry-run
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import psycopg2

# Make ``config`` and ``services`` importable when this file is executed as a script.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from config import settings  # noqa: E402
from services.ownership_staging import (  # noqa: E402
    SCHEMA,
    ingest_records,
    load_payload_files,
)


def _split(value: str | None) -> list[str] | None:
    if not value:
        return None
    items = [item.strip() for item in value.split(",") if item.strip()]
    return items or None


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest Exodus shareholding payloads into staging")
    parser.add_argument(
        "--dir",
        default="/tmp/opencode/ownership_probe/holders",
        help="Directory containing TICKER_YYYY-MM-DD.json files",
    )
    parser.add_argument("--tickers", help="Comma-separated ticker filter")
    parser.add_argument("--periods", help="Comma-separated YYYY-MM-DD filter")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print without writing")
    args = parser.parse_args()

    records = load_payload_files(
        args.dir,
        tickers=_split(args.tickers),
        periods=_split(args.periods),
    )
    if not records:
        print(f"Tidak ada payload yang cocok di {args.dir}")
        return 1

    per_ticker: dict[str, list] = {}
    for record in records:
        per_ticker.setdefault(record["period"]["ticker"], []).append(record)

    print(f"Payload: {len(records)} periode, {len(per_ticker)} ticker")
    for ticker in sorted(per_ticker):
        items = per_ticker[ticker]
        dates = sorted(item["period"]["report_date"] for item in items)
        holders = sum(item["period"]["holder_count"] for item in items)
        print(
            f"  {ticker}: {len(items)} periode "
            f"({dates[0]}..{dates[-1]}), {holders} baris holder"
        )

    if args.dry_run:
        print("Dry-run: tidak ada yang ditulis.")
        return 0

    conn = psycopg2.connect(settings.DATABASE_URL)
    conn.autocommit = False
    try:
        batch_id = ingest_records(conn, records)
    finally:
        conn.close()

    print(f"Batch {batch_id} selesai -> schema {SCHEMA}")
    print(f"  periode: {len(records)}, ticker: {len(per_ticker)}, holder: {sum(len(r['holders']) for r in records)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
