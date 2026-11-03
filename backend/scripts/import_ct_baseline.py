"""Import the Creative Trader snapshot into the quarantined ``ct_baseline`` schema.

This script is intentionally isolated from the signal tables. It only writes to
``ct_baseline`` and never touches ``prices``, ``broker_flow``, model outputs, or
any other production table.

The import is a baseline for ownership/parity features. The user stated in chat
on 2026-10-24 that they hold a license from the Creative Trader owner and that
the underlying IDX/KSEI data is public. That statement is recorded in
``ct_baseline.snapshot_meta`` as provenance, not as a legal verification.

Usage (from ``/root/investowl/backend``)::

    ./venv/bin/python scripts/import_ct_baseline.py

Optional::

    ./venv/bin/python scripts/import_ct_baseline.py --source /root/ct-recon
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import psycopg2
from psycopg2.extras import Json, execute_values

# Make ``config`` importable when this file is executed as a script.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from config import settings  # noqa: E402

SCHEMA = "ct_baseline"
MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "mei": 5,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "agu": 8,
    "ags": 8,
    "aug": 8,
    "sep": 9,
    "okt": 10,
    "oct": 10,
    "nov": 11,
    "des": 12,
    "dec": 12,
}

DDL = f"""
DROP SCHEMA IF EXISTS {SCHEMA} CASCADE;
CREATE SCHEMA {SCHEMA};

CREATE TABLE {SCHEMA}.snapshot_meta (
    key TEXT PRIMARY KEY,
    value JSONB NOT NULL
);

CREATE TABLE {SCHEMA}.ticker_meta (
    ticker TEXT PRIMARY KEY,
    issuer TEXT,
    konglo TEXT,
    badge TEXT,
    badges TEXT[],
    free_float DOUBLE PRECISION,
    mktcap_b DOUBLE PRECISION,
    sec_num DOUBLE PRECISION,
    price DOUBLE PRECISION,
    sl_ribu_lot DOUBLE PRECISION,
    pct_sl DOUBLE PRECISION,
    pie JSONB
);

CREATE TABLE {SCHEMA}.holders (
    ticker TEXT NOT NULL,
    name TEXT NOT NULL,
    lf TEXT,
    sl_mei DOUBLE PRECISION,
    pct_mei DOUBLE PRECISION,
    sl_jun DOUBLE PRECISION,
    pct_jun DOUBLE PRECISION,
    status TEXT,
    PRIMARY KEY (ticker, name)
);
CREATE INDEX holders_ticker_idx ON {SCHEMA}.holders (ticker);

CREATE TABLE {SCHEMA}.pct_history (
    ticker TEXT NOT NULL,
    month_key TEXT NOT NULL,
    month_index INTEGER,
    pct_asing DOUBLE PRECISION,
    pct_asing_lt1 DOUBLE PRECISION,
    pct_ritel DOUBLE PRECISION,
    PRIMARY KEY (ticker, month_key)
);

CREATE TABLE {SCHEMA}.investor_holdings (
    name TEXT NOT NULL,
    ticker TEXT NOT NULL,
    issuer TEXT,
    lf TEXT,
    sl_mei DOUBLE PRECISION,
    pct_mei DOUBLE PRECISION,
    sl_jun DOUBLE PRECISION,
    pct_jun DOUBLE PRECISION,
    status TEXT,
    PRIMARY KEY (name, ticker)
);
CREATE INDEX investor_holdings_name_idx ON {SCHEMA}.investor_holdings (name);

CREATE TABLE {SCHEMA}.investor_index (
    name TEXT PRIMARY KEY,
    total DOUBLE PRECISION
);

CREATE TABLE {SCHEMA}.t5_transactions (
    id BIGSERIAL PRIMARY KEY,
    ticker TEXT NOT NULL,
    sort_order INTEGER NOT NULL,
    date_label TEXT,
    day_num INTEGER,
    month_num INTEGER,
    broker TEXT,
    name TEXT,
    action TEXT,
    change_lot DOUBLE PRECISION,
    value_m DOUBLE PRECISION,
    lot_after DOUBLE PRECISION,
    pct_juli DOUBLE PRECISION
);
CREATE INDEX t5_transactions_ticker_idx ON {SCHEMA}.t5_transactions (ticker);
CREATE INDEX t5_transactions_date_idx ON {SCHEMA}.t5_transactions (month_num DESC, day_num DESC);

CREATE TABLE {SCHEMA}.sid_history (
    ticker TEXT NOT NULL,
    period TEXT NOT NULL,
    sid INTEGER NOT NULL,
    PRIMARY KEY (ticker, period)
);
CREATE INDEX sid_history_ticker_idx ON {SCHEMA}.sid_history (ticker);

CREATE TABLE {SCHEMA}.ohlc_latest (
    ticker TEXT PRIMARY KEY,
    date DATE,
    close DOUBLE PRECISION
);

CREATE TABLE {SCHEMA}.ihsg_month (
    month_key TEXT PRIMARY KEY,
    total_trn DOUBLE PRECISION,
    foreign_named_trn DOUBLE PRECISION,
    foreign_hidden_trn DOUBLE PRECISION,
    local_nonret_trn DOUBLE PRECISION,
    retail_trn DOUBLE PRECISION
);

CREATE TABLE {SCHEMA}.ihsg_payload (
    key TEXT PRIMARY KEY,
    value JSONB NOT NULL
);

CREATE TABLE {SCHEMA}.groups (
    group_name TEXT PRIMARY KEY,
    ticker_count INTEGER NOT NULL
);

CREATE TABLE {SCHEMA}.group_members (
    group_name TEXT NOT NULL,
    ticker TEXT NOT NULL,
    PRIMARY KEY (group_name, ticker)
);
CREATE INDEX group_members_group_idx ON {SCHEMA}.group_members (group_name);
"""


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _parse_date_label(label: str | None) -> tuple[int | None, int | None]:
    if not label:
        return None, None
    match = re.match(r"\s*(\d{1,2})\s+([A-Za-z]+)", label)
    if not match:
        return None, None
    day = int(match.group(1))
    month = MONTHS.get(match.group(2).lower())
    return day, month


def _iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _insert_many(
    cursor: Any,
    table: str,
    columns: Iterable[str],
    rows: Iterable[tuple[Any, ...]],
    *,
    page_size: int = 1000,
) -> int:
    values = list(rows)
    if not values:
        return 0
    sql = f"INSERT INTO {SCHEMA}.{table} ({', '.join(columns)}) VALUES %s"
    execute_values(cursor, sql, values, page_size=page_size)
    return len(values)


def _slug(value: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return clean or "group"


def import_snapshot(source: Path) -> None:
    db_path = source / "data" / "db.json"
    aux_path = source / "data" / "aux.json"
    if not db_path.exists() or not aux_path.exists():
        raise SystemExit(f"Snapshot tidak ditemukan di {source / 'data'}")

    db = _load_json(db_path)
    aux = _load_json(aux_path)

    by_ticker: dict[str, Any] = db.get("by_ticker") or {}
    by_investor: dict[str, Any] = db.get("by_investor") or {}
    investor_index: list[dict[str, Any]] = db.get("investor_index") or []
    pct_months = (db.get("meta") or {}).get("pct_months") or []
    month_index = {
        str(item.get("key")): index
        for index, item in enumerate(pct_months)
        if isinstance(item, dict) and item.get("key")
    }

    ticker_rows: list[tuple[Any, ...]] = []
    holder_rows: list[tuple[Any, ...]] = []
    pct_rows: list[tuple[Any, ...]] = []
    group_members: dict[str, list[str]] = defaultdict(list)

    for ticker, payload in by_ticker.items():
        ticker = str(ticker).upper().strip()
        meta = payload.get("meta") or {}
        konglo = (meta.get("konglo") or "").strip() or None
        badges = meta.get("badges") or []
        badge = meta.get("badge") or (badges[0] if badges else None)
        if isinstance(badge, list):
            badge = ",".join(str(item) for item in badge if item)
        ticker_rows.append(
            (
                ticker,
                payload.get("issuer"),
                konglo,
                badge,
                badges,
                meta.get("free_float"),
                meta.get("mktcap"),
                meta.get("sec_num"),
                meta.get("price"),
                meta.get("sl_ribu_lot"),
                meta.get("pct_sl"),
                Json(meta.get("pie") or {}),
            )
        )
        if konglo and konglo != "-":
            group_members[konglo].append(ticker)

        for row in payload.get("rows") or []:
            name = (row.get("name") or "").strip()
            if not name:
                continue
            holder_rows.append(
                (
                    ticker,
                    name,
                    row.get("lf"),
                    row.get("sl_mei"),
                    row.get("pct_mei"),
                    row.get("sl_jun"),
                    row.get("pct_jun"),
                    row.get("status"),
                )
            )

        for month_key, metrics in (payload.get("pct_history") or {}).items():
            metrics = metrics or {}
            pct_rows.append(
                (
                    ticker,
                    str(month_key),
                    month_index.get(str(month_key)),
                    metrics.get("pct_asing"),
                    metrics.get("pct_asing_lt1"),
                    metrics.get("pct_ritel"),
                )
            )

    investor_rows: dict[tuple[str, str], tuple[Any, ...]] = {}
    for name, holdings in by_investor.items():
        clean_name = (name or "").strip()
        if not clean_name:
            continue
        for row in holdings or []:
            ticker = str(row.get("ticker") or "").upper().strip()
            if not ticker:
                continue
            investor_rows[(clean_name, ticker)] = (
                clean_name,
                ticker,
                row.get("issuer"),
                row.get("lf"),
                row.get("sl_mei"),
                row.get("pct_mei"),
                row.get("sl_jun"),
                row.get("pct_jun"),
                row.get("status"),
            )

    t5_rows: list[tuple[Any, ...]] = []
    for ticker, transactions in (aux.get("T5_DATA") or {}).items():
        ticker = str(ticker).upper().strip()
        for order, item in enumerate(transactions or []):
            day_num, month_num = _parse_date_label(item.get("date"))
            t5_rows.append(
                (
                    ticker,
                    order,
                    item.get("date"),
                    day_num,
                    month_num,
                    item.get("broker"),
                    item.get("name"),
                    item.get("action"),
                    item.get("change_lot"),
                    item.get("value_m"),
                    item.get("lot_after"),
                    item.get("pct_juli"),
                )
            )

    sid_rows: list[tuple[Any, ...]] = []
    for ticker, periods in (aux.get("SID_HISTORY") or {}).items():
        ticker = str(ticker).upper().strip()
        for period, value in (periods or {}).items():
            if value is None:
                continue
            sid_rows.append((ticker, str(period), int(value)))

    ohlc_rows: list[tuple[Any, ...]] = []
    for ticker, item in (aux.get("OHLC_LATEST") or {}).items():
        ticker = str(ticker).upper().strip()
        ohlc_rows.append((ticker, _iso_date(item.get("date")), item.get("close")))

    ihsg_rows: list[tuple[Any, ...]] = []
    ihsg_payload: list[tuple[Any, ...]] = []
    for key, value in (aux.get("IHSG_DATA") or {}).items():
        if isinstance(value, dict) and any(
            field in value
            for field in ("total_trn", "foreign_named_trn", "foreign_hidden_trn", "local_nonret_trn", "retail_trn")
        ):
            ihsg_rows.append(
                (
                    str(key),
                    value.get("total_trn"),
                    value.get("foreign_named_trn"),
                    value.get("foreign_hidden_trn"),
                    value.get("local_nonret_trn"),
                    value.get("retail_trn"),
                )
            )
        else:
            ihsg_payload.append((str(key), Json(value)))

    group_rows = [(name, len(tickers)) for name, tickers in group_members.items()]
    group_member_rows = [
        (name, ticker)
        for name, tickers in group_members.items()
        for ticker in sorted(set(tickers))
    ]

    imported_at = datetime.now(timezone.utc).isoformat()
    meta_rows = [
        ("meta", Json(db.get("meta") or {})),
        ("pct_months", Json((db.get("meta") or {}).get("pct_months") or [])),
        (
            "import",
            Json(
                {
                    "source": str(source),
                    "imported_at": imported_at,
                    "record_counts": {
                        "tickers": len(ticker_rows),
                        "holders": len(holder_rows),
                        "pct_history": len(pct_rows),
                        "investors": len(investor_rows),
                        "t5_transactions": len(t5_rows),
                        "sid_history": len(sid_rows),
                        "ohlc_latest": len(ohlc_rows),
                        "groups": len(group_rows),
                        "group_members": len(group_member_rows),
                    },
                    "authorization_note": (
                        "User stated in chat on 2026-10-24 that they hold a license "
                        "from the Creative Trader owner and that the underlying IDX/KSEI "
                        "data is public. This baseline is quarantined under ct_baseline "
                        "and is not used in signal paths."
                    ),
                }
            ),
        ),
    ]

    conn = psycopg2.connect(settings.DATABASE_URL)
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            cur.execute(DDL)

            _insert_many(
                cur,
                "snapshot_meta",
                ("key", "value"),
                meta_rows,
            )
            _insert_many(
                cur,
                "ticker_meta",
                (
                    "ticker",
                    "issuer",
                    "konglo",
                    "badge",
                    "badges",
                    "free_float",
                    "mktcap_b",
                    "sec_num",
                    "price",
                    "sl_ribu_lot",
                    "pct_sl",
                    "pie",
                ),
                ticker_rows,
            )
            _insert_many(
                cur,
                "holders",
                ("ticker", "name", "lf", "sl_mei", "pct_mei", "sl_jun", "pct_jun", "status"),
                holder_rows,
            )
            _insert_many(
                cur,
                "pct_history",
                (
                    "ticker",
                    "month_key",
                    "month_index",
                    "pct_asing",
                    "pct_asing_lt1",
                    "pct_ritel",
                ),
                pct_rows,
            )
            _insert_many(
                cur,
                "investor_holdings",
                ("name", "ticker", "issuer", "lf", "sl_mei", "pct_mei", "sl_jun", "pct_jun", "status"),
                investor_rows.values(),
            )
            _insert_many(
                cur,
                "investor_index",
                ("name", "total"),
                [
                    ((item.get("name") or "").strip(), item.get("total"))
                    for item in investor_index
                    if (item.get("name") or "").strip()
                ],
            )
            _insert_many(
                cur,
                "t5_transactions",
                (
                    "ticker",
                    "sort_order",
                    "date_label",
                    "day_num",
                    "month_num",
                    "broker",
                    "name",
                    "action",
                    "change_lot",
                    "value_m",
                    "lot_after",
                    "pct_juli",
                ),
                t5_rows,
            )
            _insert_many(
                cur,
                "sid_history",
                ("ticker", "period", "sid"),
                sid_rows,
            )
            _insert_many(
                cur,
                "ohlc_latest",
                ("ticker", "date", "close"),
                ohlc_rows,
            )
            _insert_many(
                cur,
                "ihsg_month",
                ("month_key", "total_trn", "foreign_named_trn", "foreign_hidden_trn", "local_nonret_trn", "retail_trn"),
                ihsg_rows,
            )
            _insert_many(
                cur,
                "ihsg_payload",
                ("key", "value"),
                ihsg_payload,
            )
            _insert_many(
                cur,
                "groups",
                ("group_name", "ticker_count"),
                group_rows,
            )
            _insert_many(
                cur,
                "group_members",
                ("group_name", "ticker"),
                group_member_rows,
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    print("Imported CT baseline into schema ct_baseline")
    print(f"  tickers          : {len(ticker_rows)}")
    print(f"  holders          : {len(holder_rows)}")
    print(f"  pct_history      : {len(pct_rows)}")
    print(f"  investor_holdings: {len(investor_rows)}")
    print(f"  t5_transactions  : {len(t5_rows)}")
    print(f"  sid_history      : {len(sid_rows)}")
    print(f"  groups           : {len(group_rows)}")
    print(f"  group_members    : {len(group_member_rows)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=Path("/root/ct-recon"),
        help="Directory containing data/db.json and data/aux.json",
    )
    args = parser.parse_args()
    import_snapshot(args.source)


if __name__ == "__main__":
    main()
