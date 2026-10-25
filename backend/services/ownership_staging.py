"""Staging ingest for Stockbit Exodus shareholding payloads.

This module writes only to the isolated ``ownership_staging`` schema. It is not
imported by the signal path, the routers, or the model code. Raw responses stay
outside the repository; only normalized fields needed for parity checks are
stored.

The schema is intentionally separate from ``ct_baseline`` (read-only reference)
and from the production tables owned by the cron pipeline.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from psycopg2.extras import Json, execute_values, register_uuid

SCHEMA = "ownership_staging"
SOURCE = "stockbit_exodus"
ENDPOINT = "/insider/shareholding/companies/{company_id}?report_date={report_date}"
JAKARTA = ZoneInfo("Asia/Jakarta")

# Allow Python UUID objects to be used as bind parameters.
register_uuid()

_FILE_RE = re.compile(r"^(?P<ticker>[A-Z0-9]+)_(?P<date>\d{4}-\d{2}-\d{2})\.json$")

DDL = f"""
CREATE SCHEMA IF NOT EXISTS {SCHEMA};

CREATE TABLE IF NOT EXISTS {SCHEMA}.ingest_runs (
    batch_id UUID PRIMARY KEY,
    source TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    tickers INTEGER NOT NULL DEFAULT 0,
    periods INTEGER NOT NULL DEFAULT 0,
    holders INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',
    notes TEXT
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.periods (
    ticker TEXT NOT NULL,
    company_id BIGINT NOT NULL,
    report_date DATE NOT NULL,
    report_date_label TEXT,
    holder_total_shares NUMERIC(24, 0),
    holder_total_pct NUMERIC(12, 6),
    holder_count INTEGER NOT NULL,
    first_available_date DATE,
    last_available_date DATE,
    source TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, report_date)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.holders (
    ticker TEXT NOT NULL,
    report_date DATE NOT NULL,
    investor_id BIGINT NOT NULL,
    name TEXT NOT NULL,
    investor_type TEXT,
    classification TEXT,
    location TEXT,
    nationality TEXT,
    domicile TEXT,
    pct NUMERIC(12, 6),
    total_shares NUMERIC(24, 0),
    scrip NUMERIC(24, 0),
    scripless NUMERIC(24, 0),
    previous_total_shares NUMERIC(24, 0),
    previous_pct NUMERIC(12, 6),
    change_shares NUMERIC(24, 0),
    change_pct NUMERIC(12, 6),
    change_scrip NUMERIC(24, 0),
    change_scripless NUMERIC(24, 0),
    source TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, report_date, investor_id),
    FOREIGN KEY (ticker, report_date)
        REFERENCES {SCHEMA}.periods (ticker, report_date) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.holder_aliases (
    alias_norm TEXT PRIMARY KEY,
    canonical_norm TEXT NOT NULL,
    confidence NUMERIC(4, 3) NOT NULL DEFAULT 1.000
        CHECK (confidence > 0 AND confidence <= 1),
    reviewed_by TEXT NOT NULL,
    notes TEXT,
    source TEXT NOT NULL DEFAULT 'manual_review',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS holders_investor_idx
    ON {SCHEMA}.holders (investor_id);
CREATE INDEX IF NOT EXISTS holders_name_idx
    ON {SCHEMA}.holders (name);
CREATE INDEX IF NOT EXISTS holder_aliases_canonical_idx
    ON {SCHEMA}.holder_aliases (canonical_norm);
CREATE INDEX IF NOT EXISTS periods_report_date_idx
    ON {SCHEMA}.periods (report_date);

-- Family/provenance fields for the widened backfill. Existing holder runs keep
-- the default family so the original ingest remains backward compatible.
ALTER TABLE {SCHEMA}.ingest_runs
    ADD COLUMN IF NOT EXISTS family TEXT NOT NULL DEFAULT 'holders';
ALTER TABLE {SCHEMA}.ingest_runs
    ADD COLUMN IF NOT EXISTS rows_written INTEGER NOT NULL DEFAULT 0;
ALTER TABLE {SCHEMA}.ingest_runs
    ADD COLUMN IF NOT EXISTS args JSONB;

CREATE TABLE IF NOT EXISTS {SCHEMA}.company_meta (
    ticker TEXT PRIMARY KEY,
    company_id BIGINT,
    name TEXT,
    exchange TEXT,
    sector TEXT,
    sub_sector TEXT,
    status TEXT,
    country TEXT,
    source_updated_at TEXT,
    source TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.composition_periods (
    ticker TEXT NOT NULL,
    report_date DATE NOT NULL,
    total_shares NUMERIC(24, 0),
    total_scrip NUMERIC(24, 0),
    total_scripless NUMERIC(24, 0),
    scrip_pct NUMERIC(12, 6),
    scripless_pct NUMERIC(12, 6),
    previous_report_date DATE,
    first_available_date DATE,
    last_available_date DATE,
    source TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, report_date)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.composition_items (
    ticker TEXT NOT NULL,
    report_date DATE NOT NULL,
    position INTEGER NOT NULL,
    label TEXT NOT NULL,
    item_kind TEXT NOT NULL,
    shares NUMERIC(24, 0),
    pct NUMERIC(12, 6),
    previous_shares NUMERIC(24, 0),
    previous_pct NUMERIC(12, 6),
    color_light TEXT,
    color_dark TEXT,
    source TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (ticker, report_date, position),
    FOREIGN KEY (ticker, report_date)
        REFERENCES {SCHEMA}.composition_periods (ticker, report_date)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.ownership_chart_snapshots (
    ticker TEXT NOT NULL,
    value_year INTEGER NOT NULL,
    shareholder_type TEXT NOT NULL DEFAULT 'all',
    last_update TEXT,
    first_available_date DATE,
    last_available_date DATE,
    source TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, value_year)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.ownership_chart_points (
    ticker TEXT NOT NULL,
    value_year INTEGER NOT NULL,
    point_date DATE NOT NULL,
    label TEXT,
    category TEXT NOT NULL,
    pct NUMERIC(12, 6),
    shares NUMERIC(24, 0),
    total_shares NUMERIC(24, 0),
    total_pct NUMERIC(12, 6),
    source TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (ticker, value_year, point_date, category),
    FOREIGN KEY (ticker, value_year)
        REFERENCES {SCHEMA}.ownership_chart_snapshots (ticker, value_year)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.majorholder_movements (
    ticker TEXT NOT NULL,
    movement_id TEXT NOT NULL,
    movement_date DATE NOT NULL,
    name TEXT NOT NULL,
    symbol TEXT,
    previous_shares NUMERIC(24, 0),
    previous_pct NUMERIC(12, 6),
    current_shares NUMERIC(24, 0),
    current_pct NUMERIC(12, 6),
    change_shares NUMERIC(24, 0),
    change_pct NUMERIC(12, 6),
    action_type TEXT,
    nationality TEXT,
    broker_code TEXT,
    broker_group TEXT,
    price NUMERIC(24, 6),
    value NUMERIC(24, 0),
    is_estimated_price BOOLEAN,
    data_source_label TEXT,
    data_source_type TEXT,
    badges JSONB,
    source TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, movement_id, movement_date)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.ubo_snapshots (
    ticker TEXT NOT NULL,
    from_report_date DATE NOT NULL,
    to_report_date DATE NOT NULL,
    source TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, from_report_date, to_report_date)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.ubo_owners (
    ticker TEXT NOT NULL,
    from_report_date DATE NOT NULL,
    to_report_date DATE NOT NULL,
    name TEXT NOT NULL,
    pct_to NUMERIC(12, 6),
    pct_from NUMERIC(12, 6),
    subholdings JSONB,
    source TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (ticker, from_report_date, to_report_date, name),
    FOREIGN KEY (ticker, from_report_date, to_report_date)
        REFERENCES {SCHEMA}.ubo_snapshots (ticker, from_report_date, to_report_date)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.backfill_state (
    family TEXT NOT NULL,
    ticker TEXT NOT NULL,
    period_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (family, ticker, period_key)
);

CREATE INDEX IF NOT EXISTS composition_items_label_idx
    ON {SCHEMA}.composition_items (label);
CREATE INDEX IF NOT EXISTS chart_points_date_idx
    ON {SCHEMA}.ownership_chart_points (point_date);
CREATE INDEX IF NOT EXISTS majorholder_date_idx
    ON {SCHEMA}.majorholder_movements (movement_date);
CREATE INDEX IF NOT EXISTS backfill_state_status_idx
    ON {SCHEMA}.backfill_state (family, status);

-- Reverse index over the source-backed holder snapshots. Derived, not synthesized:
-- it exposes exactly the staged holder rows, with period provenance.
CREATE OR REPLACE VIEW {SCHEMA}.investor_holdings AS
SELECT
    h.name,
    h.ticker,
    p.report_date,
    h.pct,
    h.total_shares,
    h.scrip,
    h.scripless,
    h.classification,
    h.nationality,
    h.source,
    h.fetched_at
FROM {SCHEMA}.holders h
JOIN {SCHEMA}.periods p
  ON p.ticker = h.ticker AND p.report_date = h.report_date;

CREATE OR REPLACE VIEW {SCHEMA}.investor_index AS
SELECT name, COUNT(DISTINCT ticker) AS ticker_count, SUM(total_shares) AS total_shares
FROM {SCHEMA}.investor_holdings
GROUP BY name;
"""


def _raw(node: Any) -> Any:
    """Unwrap the API's ``{"raw": ..., "formatted": ...}`` envelopes."""
    if isinstance(node, dict):
        return node.get("raw")
    return node


def _raw_value(node: Any) -> Any:
    """Unwrap nested ``{"raw": {"value": ...}}`` price/value envelopes."""
    if isinstance(node, dict):
        if "raw" in node:
            return _raw_value(node.get("raw"))
        if "value" in node:
            return _raw_value(node.get("value"))
        return None
    return node


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        value = value.strip().replace(",", "")
        if not value or value == "-":
            return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def label_date(value: Any) -> date | None:
    """Parse the display label used by the API, e.g. ``30 Jun 26``."""
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%d %b %y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _month_date(value: Any) -> date | None:
    """Parse ``YYYY-MM`` from the chart metadata into the first day of the month."""
    if value is None or value == "":
        return None
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:7] + "-01")
    except ValueError:
        return _date(text)


def _chart_date(unix_value: Any, label: Any) -> date | None:
    """Resolve chart points to the Jakarta calendar date.

    The API's epoch timestamps are midnight Jakarta time; converting in UTC
    would shift every point one day earlier and break CT month parity.
    """
    if unix_value not in (None, ""):
        try:
            stamp = int(str(unix_value).strip())
            return datetime.fromtimestamp(stamp, tz=timezone.utc).astimezone(JAKARTA).date()
        except (TypeError, ValueError, OSError):
            pass
    if label:
        try:
            return datetime.strptime(str(label).strip(), "%b %y").date()
        except ValueError:
            return None
    return None


def _bool(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


# Category labels observed on the Exodus composition view. Anything else is a
# named holder row (for example ``DWIMURIA INVESTAMA ANDALAN`` or ``TOYOTA MOTOR``).
_COMPOSITION_CATEGORIES = frozenset(
    {
        "ASSOC/SOCIAL ORG",
        "BANK",
        "BROKERAGE FIRMS",
        "CAPITAL MARKET INST.",
        "CENTRAL BANK",
        "COOPERATIVES",
        "CORPORATE",
        "CV / LIMITED PARTNERSHIP",
        "EDUCATIONAL INSTITUTION",
        "EXCHANGE TRADED FUNDS",
        "FINANCIAL INSTITUTIONAL",
        "FIRM",
        "FOUNDATION",
        "GOVERNMENT",
        "HEDGE FUND",
        "INDIVIDUAL",
        "INSURANCE",
        "INTERNATIONAL ORGANIZATION",
        "INVESTMENT ADVISORS",
        "INVESTMENT MANAGER",
        "MUTUAL FUNDS",
        "PARTNERSHIP",
        "PENSION FUNDS",
        "PRIVATE BANK",
        "PRIVATE EQUITY",
        "SECURITIES COMPANY",
        "SOVEREIGN WEALTH FUND",
        "STATE OWNED COMPANY",
        "STATE OWNED ENTERPRISES",
        "TRUST",
        "TRUSTEE BANK",
        "VENTURE CAPITAL",
    }
)


def composition_item_kind(label: str) -> str:
    text = " ".join(str(label or "").upper().split())
    return "category" if text in _COMPOSITION_CATEGORIES else "named_holder"


def composition_period_issue(
    period: Mapping[str, Any], items: Sequence[Mapping[str, Any]]
) -> str | None:
    """Return a reason when a source composition period is internally invalid.

    Exodus occasionally returns a broken period (observed on BBCA 2026-08-31:
    ``total_shares=1`` and percentages equal to ``shares * 100``). Writing that
    row would poison parity checks, so the period is skipped rather than
    repaired or synthesized. The valid periods from the same response are kept.
    """
    total = period.get("total_shares")
    if total is None or total <= 0:
        return f"total_shares tidak valid: {total!r}"

    item_shares = [item.get("shares") for item in items]
    if not item_shares or any(value is None for value in item_shares):
        return "shares item tidak lengkap"
    item_sum = sum(item_shares)
    if item_sum <= 0:
        return "jumlah shares item nol"

    pcts = [item.get("pct") for item in items]
    if not pcts or any(value is None for value in pcts):
        return "percentage item tidak lengkap"
    if any(value < 0 or value > Decimal("100.0001") for value in pcts):
        return "percentage item di luar 0..100"
    pct_sum = sum(pcts)
    if not (Decimal("99") <= pct_sum <= Decimal("101")):
        return f"total percentage {pct_sum:.4f} bukan ~100"

    if abs(item_sum - total) / total > Decimal("0.05"):
        return f"total_shares {total} tidak cocok dengan jumlah item {item_sum}"

    scrip = period.get("scrip_pct")
    scripless = period.get("scripless_pct")
    if scrip is not None and scripless is not None:
        combined = scrip + scripless
        if not (Decimal("99") <= combined <= Decimal("101")):
            return f"scrip+scripless {combined:.4f} bukan ~100"
    return None


def parse_payload(payload: dict[str, Any], *, ticker: str, report_date: date) -> dict[str, Any]:
    """Validate one API payload and return normalized period/holder rows."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload tidak memiliki objek data")

    symbol = str(data.get("symbol") or "").strip().upper()
    if symbol != ticker.upper():
        raise ValueError(f"Symbol payload {symbol!r} tidak cocok dengan {ticker!r}")

    label = data.get("report_date")
    parsed_label = label_date(label)
    if parsed_label and parsed_label != report_date:
        raise ValueError(
            f"report_date payload {label!r} ({parsed_label}) tidak cocok dengan {report_date}"
        )

    holders = data.get("holders")
    if not isinstance(holders, list) or not holders:
        raise ValueError("Payload tidak memiliki holders")

    company_id = data.get("id")
    if company_id is None:
        raise ValueError("Payload tidak memiliki company id")
    try:
        company_id = int(company_id)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"company id tidak valid: {company_id!r}") from exc

    seen: set[int] = set()
    holder_rows: list[dict[str, Any]] = []
    for holder in holders:
        investor = holder.get("investor") or {}
        investor_id = investor.get("id")
        if investor_id is None:
            raise ValueError(f"Holder tanpa investor.id: {investor.get('name')!r}")
        try:
            investor_id = int(investor_id)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"investor.id tidak valid: {investor_id!r}") from exc
        if investor_id in seen:
            raise ValueError(f"investor.id duplikat dalam satu periode: {investor_id}")
        seen.add(investor_id)

        holding = holder.get("shareholding") or {}
        previous = holder.get("previous_shareholding") or {}
        change = holder.get("change") or {}

        holder_rows.append(
            {
                "ticker": ticker.upper(),
                "report_date": report_date,
                "investor_id": investor_id,
                "name": str(investor.get("name") or "").strip(),
                "investor_type": _raw(investor.get("investor_type")),
                "classification": _raw(investor.get("investor_classification")),
                "location": _raw(investor.get("location")),
                "nationality": _raw(investor.get("nationality")),
                "domicile": _raw(investor.get("domicile")),
                "pct": _dec(_raw(holding.get("percentage"))),
                "total_shares": _dec(_raw(holding.get("total_shares"))),
                "scrip": _dec(_raw(holding.get("scrip"))),
                "scripless": _dec(_raw(holding.get("scripless"))),
                "previous_total_shares": _dec(_raw(previous.get("total_shares"))),
                "previous_pct": _dec(_raw(previous.get("percentage"))),
                "change_shares": _dec(_raw(change.get("total_shares"))),
                "change_pct": _dec(_raw(change.get("percentage"))),
                "change_scrip": _dec(_raw((change.get("scrip") or {}).get("absolute"))),
                "change_scripless": _dec(_raw((change.get("scripless") or {}).get("absolute"))),
                "source": SOURCE,
            }
        )

    grand_total = data.get("grand_total") or {}
    period = {
        "ticker": ticker.upper(),
        "company_id": company_id,
        "report_date": report_date,
        "report_date_label": label,
        "holder_total_shares": _dec(_raw(grand_total.get("total_shares"))),
        "holder_total_pct": _dec(_raw(grand_total.get("percentage"))),
        "holder_count": len(holder_rows),
        "first_available_date": _date(data.get("first_available_date")),
        "last_available_date": _date(data.get("last_available_date")),
        "source": SOURCE,
        "source_endpoint": ENDPOINT.format(company_id=company_id, report_date=report_date),
    }
    return {"period": period, "holders": holder_rows}


def parse_company_info(payload: dict[str, Any], *, ticker: str) -> dict[str, Any]:
    """Normalize ``GET /emitten/{symbol}/info`` into the company metadata row."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload company info tidak memiliki objek data")

    symbol = str(data.get("symbol") or "").strip().upper()
    if symbol != ticker.upper():
        raise ValueError(f"Symbol company info {symbol!r} tidak cocok dengan {ticker!r}")

    company_id = data.get("id")
    if company_id in (None, ""):
        raise ValueError("Company info tidak memiliki id")
    try:
        company_id = int(company_id)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Company info id tidak valid: {company_id!r}") from exc

    return {
        "ticker": ticker.upper(),
        "company_id": company_id,
        "name": str(data.get("name") or "").strip() or None,
        "exchange": str(data.get("exchange") or "").strip() or None,
        "sector": str(data.get("sector") or "").strip() or None,
        "sub_sector": str(data.get("sub_sector") or "").strip() or None,
        "status": str(data.get("status") or "").strip() or None,
        "country": str(data.get("country") or "").strip() or None,
        "source_updated_at": str(data.get("updated") or "").strip() or None,
        "source": SOURCE,
        "source_endpoint": f"/emitten/{ticker.upper()}/info",
    }


def parse_composition_payload(payload: dict[str, Any], *, ticker: str) -> dict[str, Any]:
    """Normalize the composition endpoint (named holders + category buckets)."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload composition tidak memiliki objek data")

    periods = data.get("periods")
    if not isinstance(periods, list) or not periods:
        raise ValueError("Payload composition tidak memiliki periods")

    parsed_periods: list[dict[str, Any]] = []
    skipped_periods: list[dict[str, Any]] = []
    seen_dates: set[date] = set()
    for period in periods:
        if not isinstance(period, dict):
            raise ValueError("Item periods composition bukan objek")
        report_date = _date(period.get("report_date"))
        if report_date is None:
            raise ValueError(f"Composition period tanpa report_date: {period!r}")
        if report_date in seen_dates:
            raise ValueError(f"Composition period duplikat: {report_date}")
        seen_dates.add(report_date)

        compositions = period.get("compositions")
        if not isinstance(compositions, list):
            raise ValueError(f"Composition {report_date} tidak memiliki compositions")
        items: list[dict[str, Any]] = []
        for position, item in enumerate(compositions):
            if not isinstance(item, dict):
                raise ValueError(f"Composition item {report_date}/{position} bukan objek")
            label = str(item.get("label") or "").strip()
            if not label:
                raise ValueError(f"Composition item {report_date}/{position} tanpa label")
            colors = item.get("colors") or {}
            items.append(
                {
                    "position": position,
                    "label": label,
                    "item_kind": composition_item_kind(label),
                    "shares": _dec(_raw(item.get("shares"))),
                    "pct": _dec(_raw(item.get("percentage"))),
                    "previous_shares": _dec(_raw(item.get("previous_shares"))),
                    "previous_pct": _dec(_raw(item.get("previous_percentage"))),
                    "color_light": colors.get("light") if isinstance(colors, dict) else None,
                    "color_dark": colors.get("dark") if isinstance(colors, dict) else None,
                }
            )

        normalized_period = {
            "ticker": ticker.upper(),
            "report_date": report_date,
            "total_shares": _dec(_raw(period.get("total_shares"))),
            "total_scrip": _dec(_raw(period.get("total_scrip"))),
            "total_scripless": _dec(_raw(period.get("total_scripless"))),
            "scrip_pct": _dec(_raw(period.get("scrip_percentage"))),
            "scripless_pct": _dec(_raw(period.get("scripless_percentage"))),
            "previous_report_date": _date(period.get("previous_report_date")),
            "first_available_date": _date(data.get("first_available_date")),
            "last_available_date": _date(data.get("last_available_date")),
            "source": SOURCE,
            "source_endpoint": f"/insider/shareholding/composition/companies/{ticker.upper()}",
        }
        issue = composition_period_issue(normalized_period, items)
        if issue:
            skipped_periods.append(
                {"report_date": report_date, "reason": issue}
            )
            continue
        parsed_periods.append({"period": normalized_period, "items": items})

    if not parsed_periods:
        reasons = "; ".join(
            f"{item['report_date']}: {item['reason']}" for item in skipped_periods
        )
        raise ValueError(f"Payload composition tidak memiliki periods valid ({reasons})")

    return {
        "ticker": ticker.upper(),
        "first_available_date": _date(data.get("first_available_date")),
        "last_available_date": _date(data.get("last_available_date")),
        "periods": parsed_periods,
        "skipped_periods": skipped_periods,
    }


def parse_chart_payload(
    payload: dict[str, Any], *, ticker: str, value_year: int
) -> dict[str, Any]:
    """Normalize the shareholder chart (Local/Foreign monthly points)."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload chart tidak memiliki objek data")

    legend = data.get("legend")
    if not isinstance(legend, list) or not legend:
        raise ValueError("Payload chart tidak memiliki legend")
    summary = data.get("summary")
    summary_by_date: dict[date, dict[str, Any]] = {}
    if isinstance(summary, list):
        for row in summary:
            if not isinstance(row, dict):
                continue
            point_date = _chart_date(row.get("unix_date"), row.get("date"))
            if point_date:
                summary_by_date[point_date] = row

    points: list[dict[str, Any]] = []
    seen: set[tuple[date, str]] = set()
    for series in legend:
        if not isinstance(series, dict):
            raise ValueError("Chart legend item bukan objek")
        category = str(series.get("item_name") or "").strip()
        if not category:
            raise ValueError("Chart legend item tanpa item_name")
        chart_data = series.get("chart_data")
        if not isinstance(chart_data, list):
            raise ValueError(f"Chart legend {category!r} tidak memiliki chart_data")
        for point in chart_data:
            if not isinstance(point, dict):
                raise ValueError(f"Chart point {category!r} bukan objek")
            point_date = _chart_date(point.get("unix_date"), point.get("date"))
            if point_date is None:
                raise ValueError(f"Chart point {category!r} tanpa tanggal valid")
            key = (point_date, category.upper())
            if key in seen:
                continue
            seen.add(key)
            total = summary_by_date.get(point_date) or {}
            points.append(
                {
                    "point_date": point_date,
                    "label": str(point.get("date") or "").strip() or None,
                    "category": category,
                    "pct": _dec(point.get("value")),
                    "shares": _dec(_raw(point.get("shares"))),
                    "total_shares": _dec(_raw(total.get("shares"))),
                    "total_pct": _dec(_raw(total.get("percentage"))),
                }
            )

    if not points:
        raise ValueError("Payload chart tidak memiliki titik data")

    return {
        "ticker": ticker.upper(),
        "value_year": int(value_year),
        "shareholder_type": "all",
        "last_update": str(data.get("last_update") or "").strip() or None,
        "first_available_date": _month_date(data.get("first_available_date")),
        "last_available_date": _month_date(data.get("last_available_date")),
        "points": points,
    }


def parse_majorholder_payload(payload: dict[str, Any], *, ticker: str) -> dict[str, Any]:
    """Normalize one page of major-holder movements. This is not T5."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload majorholder tidak memiliki objek data")

    movements = data.get("movement")
    if movements is None:
        movements = []
    if not isinstance(movements, list):
        raise ValueError("Payload majorholder movement bukan list")

    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, date]] = set()
    for movement in movements:
        if not isinstance(movement, dict):
            raise ValueError("Majorholder movement bukan objek")
        movement_id = str(movement.get("id") or "").strip()
        if not movement_id:
            raise ValueError("Majorholder movement tanpa id")
        movement_date = label_date(movement.get("date"))
        if movement_date is None:
            raise ValueError(f"Majorholder movement {movement_id} tanpa tanggal valid")
        symbol = str(movement.get("symbol") or "").strip().upper()
        if symbol and symbol != ticker.upper():
            raise ValueError(f"Majorholder symbol {symbol!r} tidak cocok dengan {ticker!r}")
        key = (movement_id, movement_date)
        if key in seen:
            continue
        seen.add(key)

        previous = movement.get("previous") or {}
        current = movement.get("current") or {}
        changes = movement.get("changes") or {}
        broker = movement.get("broker_detail") or {}
        data_source = movement.get("data_source") or {}
        action = str(movement.get("action_type") or "").strip()
        if action.startswith("ACTION_TYPE_"):
            action = action[len("ACTION_TYPE_") :]

        rows.append(
            {
                "ticker": ticker.upper(),
                "movement_id": movement_id,
                "movement_date": movement_date,
                "name": str(movement.get("name") or "").strip(),
                "symbol": symbol or ticker.upper(),
                "previous_shares": _dec(previous.get("value")),
                "previous_pct": _dec(previous.get("percentage")),
                "current_shares": _dec(current.get("value")),
                "current_pct": _dec(current.get("percentage")),
                "change_shares": _dec(changes.get("value")),
                "change_pct": _dec(changes.get("percentage")),
                "action_type": action or None,
                "nationality": str(movement.get("nationality") or "").strip() or None,
                "broker_code": str(broker.get("code") or "").strip() or None,
                "broker_group": str(broker.get("group") or "").strip() or None,
                "price": _dec(_raw_value(movement.get("price"))),
                "value": _dec(_raw_value(movement.get("value"))),
                "is_estimated_price": _bool(movement.get("is_estimated_price")),
                "data_source_label": str(data_source.get("label") or "").strip() or None,
                "data_source_type": str(data_source.get("type") or "").strip() or None,
                "badges": movement.get("badges") if isinstance(movement.get("badges"), list) else [],
            }
        )

    return {
        "ticker": ticker.upper(),
        "is_more": bool(data.get("is_more")),
        "movements": rows,
    }


def parse_ubo_payload(payload: dict[str, Any], *, ticker: str) -> dict[str, Any]:
    """Normalize the UBO endpoint. UBO is not the CT 29-group mapping."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload UBO tidak memiliki objek data")

    symbol = str(data.get("company_symbol") or "").strip().upper()
    if symbol and symbol != ticker.upper():
        raise ValueError(f"UBO company_symbol {symbol!r} tidak cocok dengan {ticker!r}")

    to_report_date = _date(data.get("to_report_date"))
    from_report_date = _date(data.get("from_report_date"))
    if from_report_date is None or to_report_date is None:
        raise ValueError("UBO tidak memiliki from_report_date/to_report_date")

    owners = data.get("owners")
    if owners is None:
        owners = []
    if not isinstance(owners, list):
        raise ValueError("UBO owners bukan list")

    owner_rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for owner in owners:
        if not isinstance(owner, dict):
            raise ValueError("UBO owner bukan objek")
        name = str(owner.get("name") or "").strip()
        if not name:
            raise ValueError("UBO owner tanpa name")
        if name in seen:
            raise ValueError(f"UBO owner duplikat: {name}")
        seen.add(name)

        pct = owner.get("ownership_percentage") or {}
        pct_to = (pct.get("to") or {}) if isinstance(pct, dict) else {}
        pct_from = (pct.get("from") or {}) if isinstance(pct, dict) else {}
        subholdings = []
        for sub in owner.get("subholdings") or []:
            if not isinstance(sub, dict):
                continue
            sub_pct = sub.get("ownership_percentage") or {}
            sub_to = (sub_pct.get("to") or {}) if isinstance(sub_pct, dict) else {}
            sub_pct_value = _dec(_raw(sub_to))
            subholdings.append(
                {
                    "name": str(sub.get("name") or "").strip(),
                    "pct_to": float(sub_pct_value) if sub_pct_value is not None else None,
                }
            )

        owner_rows.append(
            {
                "name": name,
                "pct_to": _dec(_raw(pct_to)),
                "pct_from": _dec(_raw(pct_from)),
                "subholdings": subholdings,
            }
        )

    return {
        "ticker": ticker.upper(),
        "from_report_date": from_report_date,
        "to_report_date": to_report_date,
        "owners": owner_rows,
        "source": SOURCE,
        "source_endpoint": f"/insider/shareholding/ubo/companies/{ticker.upper()}",
    }


def load_payload_files(
    directory: str | Path,
    *,
    tickers: Iterable[str] | None = None,
    periods: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Read ``TICKER_YYYY-MM-DD.json`` files and return parsed records."""
    root = Path(directory)
    wanted_tickers = {t.upper() for t in tickers} if tickers else None
    wanted_periods = set(periods) if periods else None
    records: list[dict[str, Any]] = []

    for path in sorted(root.glob("*.json")):
        match = _FILE_RE.match(path.name)
        if not match:
            continue
        ticker = match.group("ticker")
        period_text = match.group("date")
        if wanted_tickers and ticker not in wanted_tickers:
            continue
        if wanted_periods and period_text not in wanted_periods:
            continue
        report_date = date.fromisoformat(period_text)
        payload = json.loads(path.read_text())
        parsed = parse_payload(payload, ticker=ticker, report_date=report_date)
        parsed["fetched_at"] = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        records.append(parsed)

    return records


_LEGAL_PHRASES = (
    re.compile(r"\bB\s+V\b"),
    re.compile(r"\bS\s+A\b"),
)
_LEGAL_TOKENS = frozenset(
    {
        "PT",
        "TBK",
        "PERSERO",
        "PERSEROAN",
        "LTD",
        "LIMITED",
        "PTE",
        "SDN",
        "BHD",
        "LLC",
        "INC",
        "INCORPORATED",
        "CORP",
        "CORPORATION",
        "COMPANY",
        "CO",
        "PLC",
        "AG",
        "NV",
        "BV",
        "SA",
        "IR",
        "DR",
    }
)


def normalize_holder_name(name: str) -> str:
    """Normalize a holder name for CT/Exodus matching.

    Legal forms and titles are removed because the two sources abbreviate them
    differently. Substantive differences (custodian prefixes, short names,
    former names) are handled explicitly in ``ALIAS_SEEDS``.
    """
    text = unicodedata.normalize("NFKD", str(name or ""))
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.upper().replace("&", " AND ")
    text = re.sub(r"[^A-Z0-9]+", " ", text)
    for pattern in _LEGAL_PHRASES:
        text = pattern.sub(" ", text)
    return " ".join(token for token in text.split() if token not in _LEGAL_TOKENS)


# Reviewed name aliases from the Aug/Sep 2026 probe. Keep this list small and
# evidence-based; normalization already removes legal forms and titles.
#
# ``alias_raw -> canonical_raw``. The table stores normalized keys, but raw
# names are kept here so the mapping remains auditable.
ALIAS_SEEDS: tuple[tuple[str, str, float, str], ...] = (
    (
        "SVF GT SUBCO SINGAPORE PTE LTD",
        "SVF GT SUBCO",
        1.0,
        "GOTO: CT legal/country suffix vs Exodus short name; Aug/Sep 7.65 exact.",
    ),
    (
        "UBS AG HONGKONG",
        "UBS AG HONGKONG NON-TREATY OMNIBUS ACCOUNT",
        0.95,
        "GOTO: CT short custodian vs Exodus omnibus account; Aug/Sep 2.68 exact.",
    ),
    (
        "TELEKOMUNIKASI SELULAR TELKOMSEL",
        "TELEKOMUNIKASI SELULAR",
        1.0,
        "GOTO: CT adds the Telkomsel brand; Aug/Sep 1.99 exact.",
    ),
    (
        "CAPRET SG PTE LTD",
        "CAPRET",
        1.0,
        "GOTO: CT legal/country suffix vs Exodus short name; Aug/Sep 1.98 exact.",
    ),
    (
        "ASTRA",
        "ASTRA INTERNATIONAL TBK",
        1.0,
        "ASII/GOTO/HEAL: Exodus short name vs CT legal name; Exodus investor_id 1000000759.",
    ),
    (
        "CITIBANK HONG KONG S A BHINNEKA HOLDINGS 22 LIMITED",
        "BHINNEKA HOLDINGS",
        0.95,
        "GOTO: CT custodian string vs Exodus fund; Aug/Sep 1.43 exact.",
    ),
    (
        "MORGAN STANLEY",
        "MORGAN STANLEY AND CO LLC CLIENT ACCOUNT",
        0.95,
        "GOTO: Exodus investor_id 8832 vs CT client-account name; Sep 1.35 exact.",
    ),
    (
        "CITIBANK NEW YORK S A ORBIS SICAV",
        "ORBIS SICAV",
        0.95,
        "ASII: CT custodian string vs Exodus fund; Aug/Sep exact.",
    ),
    (
        "BOS LTD S A ANBO HOLDINGS LIMITED",
        "ANBO HOLDINGS",
        0.95,
        "BRPT: CT custodian string vs Exodus fund; Aug/Sep 1.31 exact.",
    ),
    (
        "PERUSAHAAN PERSEROAN (PERSERO) PT DANANTARA ASSET MANAGEMENT",
        "DANANTARA ASSET MANAGEMENT",
        1.0,
        "BBRI/BMRI/TLKM: Exodus legal name vs CT short name; exact. "
        "Exodus investor_id differs by company (1000000286/1000004007).",
    ),
    (
        "UNILEVER INDONESIA",
        "UNILEVER INDONESIA HOLDING B V",
        1.0,
        "UNVR: Exodus short name vs CT legal name; Aug/Sep 84.99 exact.",
    ),
    (
        "MEDCO ENERGI",
        "MEDCO ENERGI INTERNASIONAL TBK",
        1.0,
        "AMMN: Exodus short name vs CT legal name; Aug/Sep 20.92 exact.",
    ),
    (
        "SAJIR",
        "SAJIR 9 LLC",
        1.0,
        "AMMN: Exodus short name vs CT 'Sajir 9 LLC'; Aug/Sep 5.10 exact.",
    ),
    (
        "YULISAR K",
        "YULISAR KHIAT",
        1.0,
        "HEAL: former name; Aug 993,800,666 and Sep 994,961,466 match CT/Exodus.",
    ),
    (
        "B P SIMORANGKIR SPOG",
        "BINSAR PARASIAN SIMORANGKIR",
        1.0,
        "HEAL: former/clinical name; 789,863,411 shares match.",
    ),
    (
        "CS SG TRUST ACC CLIENT BINSAR PARASIAN SIMORANGKIR",
        "BINSAR PARASIAN SIMORANGKIR",
        1.0,
        "HEAL: custodian prefix for the same beneficial holder; Sep 5.14 exact.",
    ),
    (
        "MORGAN STANLEY SMITH BARNEY LLC S A MSSB LLC SECURITIES CLEARANCE",
        "MSSB LLC SECURITIES CLEARANCE",
        1.0,
        "SSIA: CT long custodian string vs Exodus short name; Aug/Sep 3.28 exact.",
    ),
    # Full-universe residuals found by one-to-one reconciliation on the
    # Aug/Sep slots. Each pair is the only unmatched row in its slot and has
    # identical percentage and scripless shares, so the mapping is auditable.
    (
        "KAIROS EKSPRES INTERNASIONAL",
        "KAIROS EKSPRES",
        1.0,
        "ABBA: CT full name vs Exodus short name; Aug/Sep 1.33 exact.",
    ),
    (
        "NOBLE INVESTMENT CORPORATION SPC LTD",
        "NOBLE INVESTMENT",
        1.0,
        "ABMM: CT legal suffix vs Exodus short name; Aug/Sep 3.50 exact.",
    ),
    (
        "NT TST CO S A EDGBASTON ASIAN EQUITY JERSEY TRUST",
        "EDGBASTON ASIAN EQUITY (JERSEY) TRUST",
        0.95,
        "ACES: CT custodian prefix vs Exodus fund; Aug/Sep 1.37 exact.",
    ),
    (
        "ZICO TRUST S LTD",
        "ZICO TRUST",
        1.0,
        "AGII: CT legal suffix vs Exodus short name; Aug/Sep 2.99 exact.",
    ),
    (
        "KOREA INVESTMENT AND SEKURITAS INDONESIA",
        "KOREA INVESTMENT AND SEKURITAS INDONESIA - REGISTRAR",
        1.0,
        "AGRS: CT name vs Exodus registrar suffix; Aug/Sep 2.96 exact.",
    ),
    (
        "THE NT TST CO S A CIM INVESTMENT FUND ICAV",
        "CIM INVESTMENT FUND ICAV",
        0.95,
        "AKRA: CT custodian prefix vs Exodus fund; Aug/Sep 1.74 exact.",
    ),
    (
        "GOLDEN ARISTA INTERNATIONAL",
        "GOLDEN ARISTA",
        1.0,
        "ALDO: CT full name vs Exodus short name; Aug/Sep 67.04 exact.",
    ),
    (
        "DANAREKSA A C SPECIAL",
        "SPECIAL",
        0.95,
        "ALTO: CT broker/account prefix vs Exodus short name; Aug/Sep 6.82 exact.",
    ),
    (
        "GRIYA PRIMA AMANDA GPA",
        "GRIYA PRIMA AMANDA",
        1.0,
        "AMAN: CT legal suffix vs Exodus short name; Aug/Sep 81.54 exact.",
    ),
    (
        "KGI SECURITIES SINGAPORE PTE LTD",
        "KGI SECURITIES",
        1.0,
        "AMFG: CT country/legal suffix vs Exodus short name; Aug/Sep 1.90 exact.",
    ),
    (
        "YSW CO LTD",
        "YSW&CO",
        1.0,
        "AMRT: CT legal suffix vs Exodus ampersand form; Aug/Sep 4.14 exact.",
    ),
    (
        "REKSA DANA SUCORINVEST CITRA DANA BERIMBANG",
        "TRADA",
        0.95,
        "ANDI: CT fund name vs Exodus short code; Aug/Sep 1.92 exact.",
    ),
    (
        "DANIEL BUDI SETIAWAN",
        "DANIEL BUDI SETIAWAN, MM.IR",
        1.0,
        "ASDM: CT name vs Exodus title suffix; Aug/Sep 3.00 exact.",
    ),
    (
        "INTI SUKSES INTERNATIONAL",
        "INTI SUKSES",
        1.0,
        "ASHA: CT full name vs Exodus short name; Aug/Sep 11.00 exact.",
    ),
)


def alias_rows(
    reviewed_by: str = "manual",
) -> list[tuple[str, str, Decimal, str, str, str]]:
    """Return normalized, validated alias rows for the staging table."""
    rows: list[tuple[str, str, Decimal, str, str, str]] = []
    seen: dict[str, str] = {}
    for alias_raw, canonical_raw, confidence, notes in ALIAS_SEEDS:
        alias_norm = normalize_holder_name(alias_raw)
        canonical_norm = normalize_holder_name(canonical_raw)
        if not alias_norm or not canonical_norm:
            raise ValueError(f"Alias/canonical kosong: {alias_raw!r} -> {canonical_raw!r}")
        if alias_norm == canonical_norm:
            # Normalization already handles this variant.
            continue
        if alias_norm in seen:
            if seen[alias_norm] != canonical_norm:
                raise ValueError(
                    f"Alias {alias_norm!r} memiliki dua canonical: "
                    f"{seen[alias_norm]!r} dan {canonical_norm!r}"
                )
            continue
        seen[alias_norm] = canonical_norm
        rows.append(
            (
                alias_norm,
                canonical_norm,
                Decimal(str(confidence)),
                reviewed_by,
                notes,
                "manual_review",
            )
        )
    for alias_norm, canonical_norm in seen.items():
        if canonical_norm in seen:
            raise ValueError(
                f"Alias chain tidak didukung: {alias_norm} -> {canonical_norm} "
                f"-> {seen[canonical_norm]}"
            )
    return rows


def seed_holder_aliases(conn, *, reviewed_by: str = "manual") -> int:
    """Upsert the reviewed alias seeds into ``ownership_staging``."""
    ensure_schema(conn)
    rows = alias_rows(reviewed_by)
    if not rows:
        return 0
    with conn.cursor() as cur:
        execute_values(
            cur,
            f"""
            INSERT INTO {SCHEMA}.holder_aliases (
                alias_norm, canonical_norm, confidence,
                reviewed_by, notes, source
            ) VALUES %s
            ON CONFLICT (alias_norm) DO UPDATE SET
                canonical_norm = EXCLUDED.canonical_norm,
                confidence = EXCLUDED.confidence,
                reviewed_by = EXCLUDED.reviewed_by,
                notes = EXCLUDED.notes,
                source = EXCLUDED.source,
                updated_at = now()
            """,
            rows,
            page_size=100,
        )
    conn.commit()
    return len(rows)


def load_alias_map(conn) -> dict[str, str]:
    """Load ``alias_norm -> canonical_norm`` once for bulk reconciliation."""
    with conn.cursor() as cur:
        cur.execute(f"SELECT alias_norm, canonical_norm FROM {SCHEMA}.holder_aliases")
        return dict(cur.fetchall())


def canonical_holder_name(
    name: str, alias_map: Mapping[str, str] | None = None
) -> str:
    """Normalize ``name`` and apply one reviewed alias hop, if present."""
    normalized = normalize_holder_name(name)
    if alias_map:
        return alias_map.get(normalized, normalized)
    return normalized


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(DDL)
    conn.commit()


def _upsert_period(cur, period: dict[str, Any], batch_id: UUID, fetched_at: datetime) -> None:
    cur.execute(
        f"""
        INSERT INTO {SCHEMA}.periods (
            ticker, company_id, report_date, report_date_label,
            holder_total_shares, holder_total_pct, holder_count,
            first_available_date, last_available_date,
            source, source_endpoint, batch_id, fetched_at
        ) VALUES (
            %(ticker)s, %(company_id)s, %(report_date)s, %(report_date_label)s,
            %(holder_total_shares)s, %(holder_total_pct)s, %(holder_count)s,
            %(first_available_date)s, %(last_available_date)s,
            %(source)s, %(source_endpoint)s, %(batch_id)s, %(fetched_at)s
        )
        ON CONFLICT (ticker, report_date) DO UPDATE SET
            company_id = EXCLUDED.company_id,
            report_date_label = EXCLUDED.report_date_label,
            holder_total_shares = EXCLUDED.holder_total_shares,
            holder_total_pct = EXCLUDED.holder_total_pct,
            holder_count = EXCLUDED.holder_count,
            first_available_date = EXCLUDED.first_available_date,
            last_available_date = EXCLUDED.last_available_date,
            source = EXCLUDED.source,
            source_endpoint = EXCLUDED.source_endpoint,
            batch_id = EXCLUDED.batch_id,
            fetched_at = EXCLUDED.fetched_at,
            ingested_at = now()
        """,
        {**period, "batch_id": batch_id, "fetched_at": fetched_at},
    )


HOLDER_COLUMNS = (
    "ticker",
    "report_date",
    "investor_id",
    "name",
    "investor_type",
    "classification",
    "location",
    "nationality",
    "domicile",
    "pct",
    "total_shares",
    "scrip",
    "scripless",
    "previous_total_shares",
    "previous_pct",
    "change_shares",
    "change_pct",
    "change_scrip",
    "change_scripless",
    "source",
    "batch_id",
    "fetched_at",
)


def _replace_holders(
    cur,
    *,
    ticker: str,
    report_date: date,
    holders: Sequence[dict[str, Any]],
    batch_id: UUID,
    fetched_at: datetime,
) -> None:
    # The payload is the authoritative full snapshot for this ticker/period.
    cur.execute(
        f"DELETE FROM {SCHEMA}.holders WHERE ticker = %s AND report_date = %s",
        (ticker, report_date),
    )
    values = [
        tuple(
            batch_id
            if column == "batch_id"
            else fetched_at
            if column == "fetched_at"
            else holder.get(column)
            for column in HOLDER_COLUMNS
        )
        for holder in holders
    ]

    execute_values(
        cur,
        f"""
        INSERT INTO {SCHEMA}.holders ({", ".join(HOLDER_COLUMNS)})
        VALUES %s
        """,
        values,
        page_size=500,
    )


def ingest_records(
    conn,
    records: Sequence[dict[str, Any]],
    *,
    source: str = SOURCE,
    ensure: bool = True,
) -> UUID:
    """Upsert parsed holder records into staging. Returns the batch id."""
    if not records:
        raise ValueError("Tidak ada record untuk di-ingest")

    if ensure:
        ensure_schema(conn)
    batch_id = uuid4()
    tickers = sorted({record["period"]["ticker"] for record in records})
    holder_count = sum(len(record["holders"]) for record in records)

    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.ingest_runs (
                batch_id, source, family, tickers, periods, holders,
                rows_written, status
            ) VALUES (%s, %s, 'holders', %s, %s, %s, %s, 'running')
            """,
            (batch_id, source, len(tickers), len(records), holder_count, holder_count),
        )
    conn.commit()

    try:
        with conn.cursor() as cur:
            for record in records:
                period = record["period"]
                fetched_at = record["fetched_at"]
                _upsert_period(cur, period, batch_id, fetched_at)
                _replace_holders(
                    cur,
                    ticker=period["ticker"],
                    report_date=period["report_date"],
                    holders=record["holders"],
                    batch_id=batch_id,
                    fetched_at=fetched_at,
                )
        conn.commit()
    except Exception:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE {SCHEMA}.ingest_runs
                SET finished_at = now(), status = 'failed', notes = %s
                WHERE batch_id = %s
                """,
                ("ingest gagal; transaksi di-rollback", batch_id),
            )
        conn.commit()
        raise

    with conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE {SCHEMA}.ingest_runs
            SET finished_at = now(), status = 'completed',
                tickers = %s, periods = %s, holders = %s,
                rows_written = %s
            WHERE batch_id = %s
            """,
            (len(tickers), len(records), holder_count, holder_count, batch_id),
        )
    conn.commit()
    return batch_id


def _new_run(
    conn,
    *,
    family: str,
    tickers: int = 0,
    periods: int = 0,
    rows: int = 0,
    args: Mapping[str, Any] | None = None,
    notes: str | None = None,
) -> UUID:
    batch_id = uuid4()
    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.ingest_runs (
                batch_id, source, family, tickers, periods, holders,
                rows_written, status, args, notes
            ) VALUES (%s, %s, %s, %s, %s, 0, %s, 'running', %s, %s)
            """,
            (
                batch_id,
                SOURCE,
                family,
                tickers,
                periods,
                rows,
                Json(dict(args)) if args else None,
                notes,
            ),
        )
    conn.commit()
    return batch_id


def _finish_run(
    conn,
    batch_id: UUID,
    *,
    status: str,
    tickers: int,
    periods: int,
    rows: int,
    notes: str | None = None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE {SCHEMA}.ingest_runs
            SET finished_at = now(), status = %s, tickers = %s,
                periods = %s, rows_written = %s, notes = COALESCE(%s, notes)
            WHERE batch_id = %s
            """,
            (status, tickers, periods, rows, notes, batch_id),
        )
    conn.commit()


def _fail_run(conn, batch_id: UUID, exc: Exception) -> None:
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE {SCHEMA}.ingest_runs
            SET finished_at = now(), status = 'failed', notes = %s
            WHERE batch_id = %s
            """,
            (str(exc)[:1000], batch_id),
        )
    conn.commit()


def ingest_company_meta(
    conn, meta: Mapping[str, Any], *, ensure: bool = True
) -> UUID:
    """Upsert one company metadata row and its provenance batch."""
    if ensure:
        ensure_schema(conn)
    batch_id = _new_run(conn, family="company_meta", tickers=1, rows=1)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO {SCHEMA}.company_meta (
                    ticker, company_id, name, exchange, sector, sub_sector,
                    status, country, source_updated_at,
                    source, source_endpoint, batch_id, fetched_at
                ) VALUES (
                    %(ticker)s, %(company_id)s, %(name)s, %(exchange)s,
                    %(sector)s, %(sub_sector)s, %(status)s, %(country)s,
                    %(source_updated_at)s, %(source)s, %(source_endpoint)s,
                    %(batch_id)s, %(fetched_at)s
                )
                ON CONFLICT (ticker) DO UPDATE SET
                    company_id = EXCLUDED.company_id,
                    name = EXCLUDED.name,
                    exchange = EXCLUDED.exchange,
                    sector = EXCLUDED.sector,
                    sub_sector = EXCLUDED.sub_sector,
                    status = EXCLUDED.status,
                    country = EXCLUDED.country,
                    source_updated_at = EXCLUDED.source_updated_at,
                    source = EXCLUDED.source,
                    source_endpoint = EXCLUDED.source_endpoint,
                    batch_id = EXCLUDED.batch_id,
                    fetched_at = EXCLUDED.fetched_at,
                    ingested_at = now()
                """,
                {**dict(meta), "batch_id": batch_id, "fetched_at": datetime.now(timezone.utc)},
            )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _fail_run(conn, batch_id, exc)
        raise
    _finish_run(conn, batch_id, status="completed", tickers=1, periods=0, rows=1)
    return batch_id


def ingest_composition(
    conn,
    parsed: Mapping[str, Any],
    *,
    ensure: bool = True,
    notes: str | None = None,
) -> UUID:
    """Replace all valid composition periods/items returned for one ticker."""
    periods = list(parsed.get("periods") or [])
    if not periods:
        raise ValueError("Tidak ada composition period untuk di-ingest")
    if ensure:
        ensure_schema(conn)

    rows = sum(len(period.get("items") or []) for period in periods)
    batch_id = _new_run(
        conn,
        family="composition",
        tickers=1,
        periods=len(periods),
        rows=rows,
        notes=notes,
    )
    try:
        with conn.cursor() as cur:
            for entry in periods:
                period = entry["period"]
                cur.execute(
                    f"""
                    INSERT INTO {SCHEMA}.composition_periods (
                        ticker, report_date, total_shares, total_scrip,
                        total_scripless, scrip_pct, scripless_pct,
                        previous_report_date, first_available_date,
                        last_available_date, source, source_endpoint,
                        batch_id, fetched_at
                    ) VALUES (
                        %(ticker)s, %(report_date)s, %(total_shares)s,
                        %(total_scrip)s, %(total_scripless)s, %(scrip_pct)s,
                        %(scripless_pct)s, %(previous_report_date)s,
                        %(first_available_date)s, %(last_available_date)s,
                        %(source)s, %(source_endpoint)s, %(batch_id)s, %(fetched_at)s
                    )
                    ON CONFLICT (ticker, report_date) DO UPDATE SET
                        total_shares = EXCLUDED.total_shares,
                        total_scrip = EXCLUDED.total_scrip,
                        total_scripless = EXCLUDED.total_scripless,
                        scrip_pct = EXCLUDED.scrip_pct,
                        scripless_pct = EXCLUDED.scripless_pct,
                        previous_report_date = EXCLUDED.previous_report_date,
                        first_available_date = EXCLUDED.first_available_date,
                        last_available_date = EXCLUDED.last_available_date,
                        source = EXCLUDED.source,
                        source_endpoint = EXCLUDED.source_endpoint,
                        batch_id = EXCLUDED.batch_id,
                        fetched_at = EXCLUDED.fetched_at,
                        ingested_at = now()
                    """,
                    {
                        **period,
                        "batch_id": batch_id,
                        "fetched_at": datetime.now(timezone.utc),
                    },
                )
                cur.execute(
                    f"DELETE FROM {SCHEMA}.composition_items "
                    "WHERE ticker = %s AND report_date = %s",
                    (period["ticker"], period["report_date"]),
                )
                item_values = [
                    (
                        period["ticker"],
                        period["report_date"],
                        item["position"],
                        item["label"],
                        item["item_kind"],
                        item["shares"],
                        item["pct"],
                        item["previous_shares"],
                        item["previous_pct"],
                        item["color_light"],
                        item["color_dark"],
                        SOURCE,
                        batch_id,
                        datetime.now(timezone.utc),
                    )
                    for item in entry.get("items") or []
                ]
                if item_values:
                    execute_values(
                        cur,
                        f"""
                        INSERT INTO {SCHEMA}.composition_items (
                            ticker, report_date, position, label, item_kind,
                            shares, pct, previous_shares, previous_pct,
                            color_light, color_dark, source, batch_id, fetched_at
                        ) VALUES %s
                        """,
                        item_values,
                        page_size=500,
                    )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _fail_run(conn, batch_id, exc)
        raise
    _finish_run(
        conn,
        batch_id,
        status="completed",
        tickers=1,
        periods=len(periods),
        rows=rows,
        notes=notes,
    )
    return batch_id


def ingest_chart(
    conn, chart: Mapping[str, Any], *, ensure: bool = True
) -> UUID:
    """Replace the full chart series for one ticker/value_year."""
    points = list(chart.get("points") or [])
    if not points:
        raise ValueError("Tidak ada chart point untuk di-ingest")
    if ensure:
        ensure_schema(conn)

    ticker = chart["ticker"]
    value_year = int(chart["value_year"])
    batch_id = _new_run(
        conn, family="chart", tickers=1, periods=1, rows=len(points)
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO {SCHEMA}.ownership_chart_snapshots (
                    ticker, value_year, shareholder_type, last_update,
                    first_available_date, last_available_date,
                    source, source_endpoint, batch_id, fetched_at
                ) VALUES (
                    %(ticker)s, %(value_year)s, %(shareholder_type)s,
                    %(last_update)s, %(first_available_date)s,
                    %(last_available_date)s, %(source)s, %(source_endpoint)s,
                    %(batch_id)s, %(fetched_at)s
                )
                ON CONFLICT (ticker, value_year) DO UPDATE SET
                    shareholder_type = EXCLUDED.shareholder_type,
                    last_update = EXCLUDED.last_update,
                    first_available_date = EXCLUDED.first_available_date,
                    last_available_date = EXCLUDED.last_available_date,
                    source = EXCLUDED.source,
                    source_endpoint = EXCLUDED.source_endpoint,
                    batch_id = EXCLUDED.batch_id,
                    fetched_at = EXCLUDED.fetched_at,
                    ingested_at = now()
                """,
                {
                    **dict(chart),
                    "source": SOURCE,
                    "source_endpoint": (
                        f"/emitten-metadata/shareholders/{ticker}/chart"
                    ),
                    "batch_id": batch_id,
                    "fetched_at": datetime.now(timezone.utc),
                },
            )
            cur.execute(
                f"DELETE FROM {SCHEMA}.ownership_chart_points "
                "WHERE ticker = %s AND value_year = %s",
                (ticker, value_year),
            )
            point_values = [
                (
                    ticker,
                    value_year,
                    point["point_date"],
                    point["label"],
                    point["category"],
                    point["pct"],
                    point["shares"],
                    point["total_shares"],
                    point["total_pct"],
                    SOURCE,
                    batch_id,
                    datetime.now(timezone.utc),
                )
                for point in points
            ]
            execute_values(
                cur,
                f"""
                INSERT INTO {SCHEMA}.ownership_chart_points (
                    ticker, value_year, point_date, label, category,
                    pct, shares, total_shares, total_pct,
                    source, batch_id, fetched_at
                ) VALUES %s
                """,
                point_values,
                page_size=500,
            )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _fail_run(conn, batch_id, exc)
        raise
    _finish_run(
        conn, batch_id, status="completed", tickers=1, periods=1, rows=len(points)
    )
    return batch_id


def ingest_majorholder(
    conn, parsed: Mapping[str, Any], *, ensure: bool = True
) -> UUID:
    """Upsert major-holder movements. These rows are not T5 transactions."""
    movements = list(parsed.get("movements") or [])
    if ensure:
        ensure_schema(conn)

    batch_id = _new_run(
        conn, family="majorholder", tickers=1, periods=0, rows=len(movements)
    )
    try:
        with conn.cursor() as cur:
            for movement in movements:
                cur.execute(
                    f"""
                    INSERT INTO {SCHEMA}.majorholder_movements (
                        ticker, movement_id, movement_date, name, symbol,
                        previous_shares, previous_pct, current_shares,
                        current_pct, change_shares, change_pct, action_type,
                        nationality, broker_code, broker_group, price, value,
                        is_estimated_price, data_source_label, data_source_type,
                        badges, source, batch_id, fetched_at
                    ) VALUES (
                        %(ticker)s, %(movement_id)s, %(movement_date)s,
                        %(name)s, %(symbol)s, %(previous_shares)s,
                        %(previous_pct)s, %(current_shares)s, %(current_pct)s,
                        %(change_shares)s, %(change_pct)s, %(action_type)s,
                        %(nationality)s, %(broker_code)s, %(broker_group)s,
                        %(price)s, %(value)s, %(is_estimated_price)s,
                        %(data_source_label)s, %(data_source_type)s,
                        %(badges)s, %(source)s, %(batch_id)s, %(fetched_at)s
                    )
                    ON CONFLICT (ticker, movement_id, movement_date) DO UPDATE SET
                        name = EXCLUDED.name,
                        symbol = EXCLUDED.symbol,
                        previous_shares = EXCLUDED.previous_shares,
                        previous_pct = EXCLUDED.previous_pct,
                        current_shares = EXCLUDED.current_shares,
                        current_pct = EXCLUDED.current_pct,
                        change_shares = EXCLUDED.change_shares,
                        change_pct = EXCLUDED.change_pct,
                        action_type = EXCLUDED.action_type,
                        nationality = EXCLUDED.nationality,
                        broker_code = EXCLUDED.broker_code,
                        broker_group = EXCLUDED.broker_group,
                        price = EXCLUDED.price,
                        value = EXCLUDED.value,
                        is_estimated_price = EXCLUDED.is_estimated_price,
                        data_source_label = EXCLUDED.data_source_label,
                        data_source_type = EXCLUDED.data_source_type,
                        badges = EXCLUDED.badges,
                        source = EXCLUDED.source,
                        batch_id = EXCLUDED.batch_id,
                        fetched_at = EXCLUDED.fetched_at,
                        ingested_at = now()
                    """,
                    {
                        **movement,
                        "badges": Json(movement.get("badges") or []),
                        "source": SOURCE,
                        "batch_id": batch_id,
                        "fetched_at": datetime.now(timezone.utc),
                    },
                )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _fail_run(conn, batch_id, exc)
        raise
    _finish_run(
        conn,
        batch_id,
        status="completed",
        tickers=1,
        periods=0,
        rows=len(movements),
    )
    return batch_id


def ingest_ubo(
    conn, parsed: Mapping[str, Any], *, ensure: bool = True
) -> UUID:
    """Replace one UBO snapshot and its owners."""
    if ensure:
        ensure_schema(conn)
    ticker = parsed["ticker"]
    from_date = parsed["from_report_date"]
    to_date = parsed["to_report_date"]
    owners = list(parsed.get("owners") or [])
    batch_id = _new_run(
        conn, family="ubo", tickers=1, periods=1, rows=len(owners)
    )
    fetched_at = datetime.now(timezone.utc)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO {SCHEMA}.ubo_snapshots (
                    ticker, from_report_date, to_report_date,
                    source, source_endpoint, batch_id, fetched_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (ticker, from_report_date, to_report_date)
                DO UPDATE SET
                    source = EXCLUDED.source,
                    source_endpoint = EXCLUDED.source_endpoint,
                    batch_id = EXCLUDED.batch_id,
                    fetched_at = EXCLUDED.fetched_at,
                    ingested_at = now()
                """,
                (
                    ticker,
                    from_date,
                    to_date,
                    SOURCE,
                    parsed["source_endpoint"],
                    batch_id,
                    fetched_at,
                ),
            )
            cur.execute(
                f"DELETE FROM {SCHEMA}.ubo_owners "
                "WHERE ticker = %s AND from_report_date = %s AND to_report_date = %s",
                (ticker, from_date, to_date),
            )
            owner_values = [
                (
                    ticker,
                    from_date,
                    to_date,
                    owner["name"],
                    owner["pct_to"],
                    owner["pct_from"],
                    Json(owner.get("subholdings") or []),
                    SOURCE,
                    batch_id,
                    fetched_at,
                )
                for owner in owners
            ]
            if owner_values:
                execute_values(
                    cur,
                    f"""
                    INSERT INTO {SCHEMA}.ubo_owners (
                        ticker, from_report_date, to_report_date, name,
                        pct_to, pct_from, subholdings,
                        source, batch_id, fetched_at
                    ) VALUES %s
                    """,
                    owner_values,
                    page_size=500,
                )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _fail_run(conn, batch_id, exc)
        raise
    _finish_run(
        conn, batch_id, status="completed", tickers=1, periods=1, rows=len(owners)
    )
    return batch_id


def set_backfill_state(
    conn,
    *,
    family: str,
    ticker: str,
    period_key: str = "",
    status: str,
    error: str | None = None,
) -> None:
    """Record per-family/ticker/period progress for resumable backfills."""
    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.backfill_state (
                family, ticker, period_key, status, attempts, last_error, updated_at
            ) VALUES (%s, %s, %s, %s, 1, %s, now())
            ON CONFLICT (family, ticker, period_key) DO UPDATE SET
                status = EXCLUDED.status,
                attempts = {SCHEMA}.backfill_state.attempts + 1,
                last_error = EXCLUDED.last_error,
                updated_at = now()
            """,
            (family, ticker.upper(), period_key, status, (error or "")[:1000] or None),
        )
    conn.commit()


def get_backfill_state(
    conn, *, family: str, ticker: str, period_key: str = ""
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT status, attempts, last_error, updated_at
            FROM {SCHEMA}.backfill_state
            WHERE family = %s AND ticker = %s AND period_key = %s
            """,
            (family, ticker.upper(), period_key),
        )
        row = cur.fetchone()
    if not row:
        return None
    return {
        "status": row[0],
        "attempts": row[1],
        "last_error": row[2],
        "updated_at": row[3],
    }


def backfill_done(
    conn,
    *,
    family: str,
    ticker: str,
    period_key: str = "",
    max_age_hours: float | None = None,
) -> bool:
    state = get_backfill_state(
        conn, family=family, ticker=ticker, period_key=period_key
    )
    if not state or state["status"] != "ok":
        return False
    if max_age_hours is None:
        return True
    updated = state["updated_at"]
    if updated is None:
        return False
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return updated >= datetime.now(timezone.utc) - timedelta(hours=max_age_hours)


def staging_counts(conn) -> dict[str, int]:
    """Return row counts for the backfill report."""
    tables = {
        "company_meta": f"{SCHEMA}.company_meta",
        "periods": f"{SCHEMA}.periods",
        "holders": f"{SCHEMA}.holders",
        "composition_periods": f"{SCHEMA}.composition_periods",
        "composition_items": f"{SCHEMA}.composition_items",
        "chart_snapshots": f"{SCHEMA}.ownership_chart_snapshots",
        "chart_points": f"{SCHEMA}.ownership_chart_points",
        "majorholder_movements": f"{SCHEMA}.majorholder_movements",
        "ubo_snapshots": f"{SCHEMA}.ubo_snapshots",
        "ubo_owners": f"{SCHEMA}.ubo_owners",
        "holder_aliases": f"{SCHEMA}.holder_aliases",
    }
    counts: dict[str, int] = {}
    with conn.cursor() as cur:
        for label, table in tables.items():
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            counts[label] = int(cur.fetchone()[0])
    return counts
