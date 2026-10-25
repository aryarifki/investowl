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
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Sequence
from uuid import UUID, uuid4

from psycopg2.extras import execute_values, register_uuid

SCHEMA = "ownership_staging"
SOURCE = "stockbit_exodus"
ENDPOINT = "/insider/shareholding/companies/{company_id}?report_date={report_date}"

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

CREATE INDEX IF NOT EXISTS holders_investor_idx
    ON {SCHEMA}.holders (investor_id);
CREATE INDEX IF NOT EXISTS holders_name_idx
    ON {SCHEMA}.holders (name);
CREATE INDEX IF NOT EXISTS periods_report_date_idx
    ON {SCHEMA}.periods (report_date);
"""


def _raw(node: Any) -> Any:
    """Unwrap the API's ``{"raw": ..., "formatted": ...}`` envelopes."""
    if isinstance(node, dict):
        return node.get("raw")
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


def ingest_records(conn, records: Sequence[dict[str, Any]], *, source: str = SOURCE) -> UUID:
    """Upsert parsed records into staging. Returns the batch id."""
    if not records:
        raise ValueError("Tidak ada record untuk di-ingest")

    ensure_schema(conn)
    batch_id = uuid4()
    tickers = sorted({record["period"]["ticker"] for record in records})
    holder_count = sum(len(record["holders"]) for record in records)

    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.ingest_runs (batch_id, source, tickers, periods, holders, status)
            VALUES (%s, %s, %s, %s, %s, 'running')
            """,
            (batch_id, source, len(tickers), len(records), holder_count),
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
                tickers = %s, periods = %s, holders = %s
            WHERE batch_id = %s
            """,
            (len(tickers), len(records), holder_count, batch_id),
        )
    conn.commit()
    return batch_id
