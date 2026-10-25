"""Read-only inventory, coverage measurement, and field provenance for ownership data.

This module never writes and is never imported by the signal path. It exists so
that the ownership read layer can say, per field, where a value came from and
how fresh it is, instead of presenting the reference snapshot as live data.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime
from typing import Any, Iterable, Sequence

from sqlalchemy import text
from sqlalchemy.orm import Session

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Field families behind the CT parity surface. `as_of` is a candidate column;
# the real column is resolved from information_schema so a missing column
# degrades to a reported gap instead of an exception.
SOURCE_SPECS: tuple[dict[str, Any], ...] = (
    {
        "family": "prices",
        "schema": "public",
        "table": "prices",
        "source": "idx_daily",
        "as_of": ("date",),
        "ticker": "ticker",
        "key_fields": ("close", "volume"),
        "reference": False,
    },
    {
        "family": "shares",
        "schema": "public",
        "table": "company_shares",
        "source": "idx_stock_summary",
        "as_of": ("as_of",),
        "ticker": "ticker",
        "key_fields": ("listed_shares", "tradeable_shares"),
        "reference": False,
    },
    {
        "family": "issuer_shareholders",
        "schema": "public",
        "table": "company_shareholders",
        "source": "idx_company_profile",
        "as_of": (),
        "ticker": "ticker",
        "key_fields": ("pct",),
        "reference": False,
    },
    {
        "family": "monthly_metrics",
        "schema": "public",
        "table": "monthly_ownership_metrics",
        "source": "unverified",
        "as_of": ("period_date",),
        "ticker": "ticker",
        "key_fields": ("total_sid", "foreign_named_pct", "retail_pct"),
        "reference": False,
    },
    {
        "family": "broker_activity",
        "schema": "public",
        "table": "broker_activity",
        "source": "broker_feed",
        "as_of": ("date",),
        "ticker": "ticker",
        "key_fields": (),
        "reference": False,
    },
    {
        "family": "ct_holders",
        "schema": "ct_baseline",
        "table": "holders",
        "source": "ct_reference_snapshot",
        "as_of": (),
        "ticker": "ticker",
        "key_fields": ("pct_jun",),
        "reference": True,
    },
    {
        "family": "ct_sid",
        "schema": "ct_baseline",
        "table": "sid_history",
        "source": "ct_reference_snapshot",
        "as_of": ("period",),
        "ticker": "ticker",
        "key_fields": (),
        "reference": True,
    },
    {
        "family": "ct_t5",
        "schema": "ct_baseline",
        "table": "t5_transactions",
        "source": "ct_reference_snapshot",
        "as_of": (),
        "ticker": "ticker",
        "key_fields": (),
        "reference": True,
    },
    {
        "family": "ct_groups",
        "schema": "ct_baseline",
        "table": "group_members",
        "source": "ct_reference_snapshot",
        "as_of": (),
        "ticker": "ticker",
        "key_fields": (),
        "reference": True,
    },
)


def _ident(value: str) -> str:
    if not _IDENT.match(value or ""):
        raise ValueError(f"Nama identifier tidak valid: {value!r}")
    return value


def _table_columns(db: Session, schema: str, table: str) -> set[str]:
    rows = db.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = :schema AND table_name = :table
            """
        ),
        {"schema": schema, "table": table},
    ).fetchall()
    return {str(row[0]) for row in rows}


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _granularity(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return "day"
    text_value = str(value)
    if re.fullmatch(r"\d{4}-\d{2}", text_value):
        return "month"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text_value):
        return "day"
    return "text"


def _age_days(value: Any, granularity: str | None, today: date) -> int | None:
    """Age in days. A `YYYY-MM` period is measured from its last day."""
    if value is None or granularity not in {"day", "month"}:
        return None
    if isinstance(value, (date, datetime)):
        observed = value.date() if isinstance(value, datetime) else value
    else:
        parts = str(value).split("-")
        try:
            year, month = int(parts[0]), int(parts[1])
            if granularity == "month":
                observed = date(year, month, calendar.monthrange(year, month)[1])
            else:
                observed = date(year, month, int(parts[2]))
        except (ValueError, IndexError):
            return None
    return max(0, (today - observed).days)


def measure_source(
    db: Session,
    spec: dict[str, Any],
    *,
    today: date | None = None,
) -> dict[str, Any]:
    """Measure one field family. Returns availability, coverage, and freshness."""
    today = today or date.today()
    schema = _ident(str(spec["schema"]))
    table = _ident(str(spec["table"]))
    result: dict[str, Any] = {
        "family": spec["family"],
        "schema": schema,
        "table": table,
        "source": spec["source"],
        "reference_snapshot": bool(spec.get("reference")),
        "status": "unavailable",
        "rows": None,
        "tickers": None,
        "min_as_of": None,
        "max_as_of": None,
        "granularity": None,
        "age_days": None,
        "as_of_column": None,
        "non_null_rates": {},
        "notes": [],
    }

    columns = _table_columns(db, schema, table)
    if not columns:
        result["notes"].append("Tabel tidak ditemukan pada database ini.")
        return result

    ticker_column = spec.get("ticker")
    ticker_column = ticker_column if ticker_column in columns else None
    as_of_column = next((c for c in spec.get("as_of", ()) if c in columns), None)
    key_fields = [c for c in spec.get("key_fields", ()) if c in columns]

    select_parts = ["COUNT(*) AS rows"]
    if ticker_column:
        select_parts.append(f"COUNT(DISTINCT {_ident(ticker_column)}) AS tickers")
    if as_of_column:
        select_parts.append(f"MIN({_ident(as_of_column)}) AS min_as_of")
        select_parts.append(f"MAX({_ident(as_of_column)}) AS max_as_of")
    for field in key_fields:
        select_parts.append(f"COUNT({_ident(field)}) AS nn_{field}")

    row = db.execute(
        text(f"SELECT {', '.join(select_parts)} FROM {schema}.{table}")
    ).mappings().one()

    result["status"] = "available"
    result["rows"] = int(row["rows"] or 0)
    result["tickers"] = int(row["tickers"]) if "tickers" in row and row["tickers"] is not None else None
    result["as_of_column"] = as_of_column
    if as_of_column:
        max_as_of = row["max_as_of"]
        result["min_as_of"] = _iso(row["min_as_of"])
        result["max_as_of"] = _iso(max_as_of)
        result["granularity"] = _granularity(max_as_of)
        result["age_days"] = _age_days(max_as_of, result["granularity"], today)
    if result["rows"]:
        for field in key_fields:
            count = row.get(f"nn_{field}")
            result["non_null_rates"][field] = round(float(count or 0) / result["rows"], 4)
    if not as_of_column:
        result["notes"].append("Tidak ada kolom periode/as-of; snapshot tanpa tanggal.")
    if spec["source"] == "unverified":
        result["notes"].append(
            "Provenance belum terverifikasi: tidak ada job/DDL SMtracker yang tercatat."
        )
    if result["reference_snapshot"]:
        result["notes"].append(
            "Snapshot referensi quarantined; bukan sumber independen dan bukan input sinyal."
        )
    return result


def measure_coverage(
    db: Session,
    *,
    today: date | None = None,
    families: Iterable[str] | None = None,
    include_reference: bool = True,
    specs: Sequence[dict[str, Any]] = SOURCE_SPECS,
) -> dict[str, Any]:
    """Measure all (or selected) field families in one read-only pass."""
    today = today or date.today()
    wanted = {f for f in families} if families else None
    selected = [
        spec
        for spec in specs
        if (wanted is None or spec["family"] in wanted)
        and (include_reference or not spec.get("reference"))
    ]
    sources = []
    for spec in selected:
        try:
            sources.append(measure_source(db, spec, today=today))
        except Exception as exc:  # pragma: no cover - defensive, surfaced in output
            db.rollback()
            sources.append(
                {
                    "family": spec["family"],
                    "schema": spec["schema"],
                    "table": spec["table"],
                    "source": spec["source"],
                    "reference_snapshot": bool(spec.get("reference")),
                    "status": "error",
                    "rows": None,
                    "tickers": None,
                    "min_as_of": None,
                    "max_as_of": None,
                    "granularity": None,
                    "age_days": None,
                    "as_of_column": None,
                    "non_null_rates": {},
                    "notes": [f"{type(exc).__name__}: {exc}"],
                }
            )
    return {
        "reference_date": today.isoformat(),
        "sources": sources,
    }


def market_cap_provenance(
    *,
    price_close: float | None,
    price_date: str | None,
    price_source: str | None,
    listed_shares: float | None,
    shares_as_of: str | None,
    shares_source: str | None,
    ct_market_cap_b: float | None = None,
) -> dict[str, Any]:
    """Describe how a market cap was obtained, without inventing a value.

    `basis` is one of: `computed` (price x shares from independent tables),
    `reported` (reference snapshot value), `unavailable`.
    """
    if price_close and listed_shares:
        return {
            "value": float(price_close) * float(listed_shares),
            "source": f"{price_source or 'unknown'} x {shares_source or 'unknown'}",
            "basis": "computed",
            "as_of": price_date,
            "price_as_of": price_date,
            "shares_as_of": shares_as_of,
            "independent": bool(
                price_source
                and shares_source
                and "ct_baseline" not in f"{price_source}{shares_source}"
            ),
        }
    if ct_market_cap_b is not None:
        return {
            "value": float(ct_market_cap_b) * 1_000_000_000.0,
            "source": "ct_baseline.ticker_meta",
            "basis": "reported",
            "as_of": None,
            "price_as_of": None,
            "shares_as_of": None,
            "independent": False,
        }
    return {
        "value": None,
        "source": None,
        "basis": "unavailable",
        "as_of": None,
        "price_as_of": price_date,
        "shares_as_of": shares_as_of,
        "independent": False,
    }
