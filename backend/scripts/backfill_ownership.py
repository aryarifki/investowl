#!/usr/bin/env python3
"""Backfill the source-backed Creative Trader ownership families.

This is the single entry point for the independent ownership backfill. It
fetches only from the documented Stockbit Exodus endpoints, normalizes the
payloads through ``services.ownership_staging``, and writes exclusively to the
isolated ``ownership_staging`` schema.

What is covered
---------------
* company_meta  — ``/emitten/{symbol}/info`` (ticker -> company_id, issuer, sector)
* holders       — ``/insider/shareholding/companies/{company_id}?report_date=``
* composition   — ``/insider/shareholding/composition/companies/{symbol}``
* chart         — ``/emitten-metadata/shareholders/{symbol}/chart`` (Local/Foreign)
* majorholder   — ``/insider/company/majorholder`` (movements, not T5)
* ubo           — ``/insider/shareholding/ubo/companies/{symbol}``

What is deliberately not synthesized
------------------------------------
* T5 investor transactions: the major-holder feed has no broker/intraday tape.
* SID unique-investor history: no per-period investor-count series.
* CT foreign <1% and retail splits: the chart reports Local/Foreign only.
* The curated 29-group map: UBO/network is a different concept.

The script is resumable and idempotent. It never touches ``ct_baseline``,
production signal tables, routers, models, or thresholds.

Usage
-----
    # Daily incremental (latest report period + recent movements)
    ./venv/bin/python scripts/backfill_ownership.py \
        --universe ct --periods latest \
        --families company_meta,holders,chart,majorholder,ubo \
        --majorholder-start 2026-09-01

    # Full CT history (Feb-Sep 2026), resumable
    ./venv/bin/python scripts/backfill_ownership.py \
        --universe ct --periods all --families all

    # One ticker smoke test
    ./venv/bin/python scripts/backfill_ownership.py \
        --tickers BBCA,BBRI --periods latest --families all --dry-run

The daily/monthly/fundamentals hooks call this script through
``SMtracker/src/idx_bandarmology/ownership_hook.py``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import psycopg2
import requests

# Make the InvestOwl backend importable when this file is executed as a script.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# The Exodus client, token renewal, and rate limiter live in SMtracker.
SMTRACKER_SRC = Path(os.environ.get("SMTRACKER_SRC", "/root/SMtracker/src"))
if str(SMTRACKER_SRC) not in sys.path:
    sys.path.insert(0, str(SMTRACKER_SRC))

from config import settings  # noqa: E402
from services.ownership_staging import (  # noqa: E402
    SCHEMA,
    SOURCE,
    backfill_done,
    ensure_schema,
    ingest_chart,
    ingest_company_meta,
    ingest_composition,
    ingest_majorholder,
    ingest_records,
    ingest_ubo,
    parse_chart_payload,
    parse_company_info,
    parse_composition_payload,
    parse_majorholder_payload,
    parse_payload,
    parse_ubo_payload,
    set_backfill_state,
    staging_counts,
)

EXODUS_BASE = "https://exodus.stockbit.com"
ALL_FAMILIES = (
    "company_meta",
    "holders",
    "composition",
    "chart",
    "majorholder",
    "ubo",
)
DEFAULT_PERIOD_START = date(2026, 2, 1)

# Honest source status for the CT parity surface. This is printed by
# ``--report`` and at the end of every run.
FAMILY_STATUS: dict[str, tuple[str, str]] = {
    "company_meta": (
        "available",
        "Issuer, company_id, sector/subsector from /emitten/{symbol}/info.",
    ),
    "holders": (
        "available",
        "Named >1% holder snapshots with shares, percentage, scrip/scripless, "
        "previous values, and change fields.",
    ),
    "composition": (
        "available_partial",
        "Category + named-holder composition history. The labels are the "
        "endpoint's own buckets; they are not CT's foreign <1% / retail split.",
    ),
    "chart": (
        "available_partial",
        "Local/Foreign monthly series. Foreign matches CT pct_asing on the "
        "verified sample; foreign <1% and retail cannot be derived from it.",
    ),
    "majorholder": (
        "available_not_t5",
        "Dated holder movements with previous/current/change values. It has no "
        "broker tape, intraday grain, or investor transaction identity, so it "
        "must not be served as CT T5.",
    ),
    "ubo": (
        "available_not_groups",
        "Ultimate beneficial owners and subholdings. This is not the curated "
        "29-group membership map.",
    ),
    "investor_holdings": (
        "derived",
        "Read-only view over staged holder snapshots; useful as a reverse "
        "index, not an independent investor portfolio feed.",
    ),
    "sid_history": (
        "unavailable",
        "No per-period unique-investor-count series in the documented Exodus "
        "endpoints. Never derive SID from the >1% holder rows.",
    ),
    "t5_transactions": (
        "unavailable",
        "No authorized T5 investor transaction tape. Majorholder is not T5.",
    ),
    "groups": (
        "unavailable",
        "No validated 29-group map with effective dates. UBO/network is not "
        "the same dataset.",
    ),
}

NO_DATA_MARKERS = (
    "tidak memiliki holders",
    "tidak memiliki periods",
    "tidak memiliki periods valid",
    "tidak memiliki legend",
    "tidak memiliki titik data",
    "tidak memiliki objek data",
    # The UBO endpoint returns an empty object for some small/no-UBO issuers.
    # That is absence of data, not a transport or parser failure.
    "tidak memiliki from_report_date",
    "tidak memiliki to_report_date",
)


class ExodusOwnershipClient:
    """Small read-only client around the shared Stockbit transport.

    The normal JSON GETs go through ``broker_api.api_get`` so they reuse the
    existing token, retry, and rate-limit behavior. The shareholder chart needs
    a short-lived special token and a raw Authorization header, so those two
    requests are made here with the same rate limiter.
    """

    def __init__(self, *, rate_limit: float) -> None:
        from idx_bandarmology import broker_api

        self._broker = broker_api
        self._broker.set_rate_limit(rate_limit)
        self._special_token: str | None = None
        self._special_at: float = 0.0

    def _bearer(self) -> str:
        from idx_bandarmology import config as sm_config

        token = sm_config.get_broker_api_token()
        if not token:
            raise RuntimeError("BROKER_API_TOKEN tidak ditemukan di SMtracker/.env")
        return token

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": token,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept": "application/json",
            "Referer": "https://stockbit.com/",
            "Origin": "https://stockbit.com",
        }

    def get(self, path: str) -> Any:
        return self._broker.api_get(path)

    def _refresh_special_token(self) -> str:
        self._broker.acquire_rate_token()
        response = requests.post(
            f"{EXODUS_BASE}/emitten-metadata/shareholders/token",
            headers=self._headers(f"Bearer {self._bearer()}"),
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        token = (payload.get("data") or {}).get("value")
        if not token:
            raise RuntimeError("Respons token chart tidak memiliki data.value")
        self._special_token = str(token)
        self._special_at = time.time()
        return self._special_token

    def chart(self, ticker: str, *, value_year: int) -> Any:
        if not self._special_token or (time.time() - self._special_at) > 600:
            self._refresh_special_token()

        for attempt in range(2):
            self._broker.acquire_rate_token()
            response = requests.get(
                f"{EXODUS_BASE}/emitten-metadata/shareholders/{ticker}/chart",
                params={"value_year": value_year, "shareholder_type": "all"},
                headers=self._headers(self._special_token or ""),
                timeout=30,
            )
            if response.status_code in (401, 403) and attempt == 0:
                self._refresh_special_token()
                continue
            response.raise_for_status()
            return response.json()

        raise RuntimeError("Chart ditolak setelah refresh token khusus")


def _split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _parse_families(value: str | None) -> list[str]:
    if not value or value.strip().lower() in {"all", "*"}:
        return list(ALL_FAMILIES)
    requested = [item.lower() for item in _split_csv(value)]
    unknown = sorted(set(requested) - set(ALL_FAMILIES))
    if unknown:
        raise SystemExit(f"Family tidak dikenal: {', '.join(unknown)}")
    return [family for family in ALL_FAMILIES if family in requested]


def _query(conn, sql: str, params: tuple[Any, ...] = ()) -> list[Any]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _latest_report_period(conn) -> date | None:
    rows = _query(
        conn,
        """
        SELECT max(date)
        FROM prices
        WHERE date < date_trunc('month', CURRENT_DATE)::date
        """,
    )
    return rows[0][0] if rows and rows[0][0] else None


def _month_end_dates(conn, start: date, end: date) -> list[date]:
    rows = _query(
        conn,
        """
        SELECT max(date) AS month_end
        FROM prices
        WHERE date >= %s AND date <= %s
        GROUP BY date_trunc('month', date)
        ORDER BY month_end
        """,
        (start, end),
    )
    return [row[0] for row in rows if row[0]]


def _month_end_for(conn, year: int, month: int) -> date | None:
    if month == 12:
        start = date(year, 12, 1)
        end = date(year + 1, 1, 1)
    else:
        start = date(year, month, 1)
        end = date(year, month + 1, 1)
    rows = _query(
        conn,
        "SELECT max(date) FROM prices WHERE date >= %s AND date < %s",
        (start, end),
    )
    return rows[0][0] if rows and rows[0][0] else None


def _resolve_periods(
    conn,
    spec: str,
    *,
    start: date | None,
    end: date | None,
) -> list[date]:
    latest = _latest_report_period(conn)
    if latest is None:
        raise SystemExit(
            "Tidak ada tanggal laporan yang bisa diturunkan dari tabel prices. "
            "Jalankan backfill harga terlebih dahulu."
        )
    end = end or latest
    start = start or DEFAULT_PERIOD_START

    text = (spec or "latest").strip().lower()
    if text in {"latest", "current"}:
        return [latest]
    if text == "all":
        periods = _month_end_dates(conn, start, min(end, latest))
    elif text.startswith("last") and text[4:].isdigit():
        count = max(1, int(text[4:]))
        periods = _month_end_dates(conn, start, min(end, latest))[-count:]
    else:
        periods = []
        for item in _split_csv(spec):
            if len(item) == 7 and item[4] == "-":
                year, month = int(item[:4]), int(item[5:7])
                period = _month_end_for(conn, year, month)
                if period is None:
                    raise SystemExit(f"Tidak ada hari bursa untuk bulan {item}")
                periods.append(period)
            else:
                try:
                    periods.append(date.fromisoformat(item))
                except ValueError as exc:
                    raise SystemExit(
                        f"Format periode tidak valid: {item!r} (pakai YYYY-MM atau YYYY-MM-DD)"
                    ) from exc

    unique = sorted(set(periods))
    if not unique:
        raise SystemExit("Tidak ada periode yang dipilih.")
    return unique


def _resolve_universe(
    conn,
    mode: str,
    *,
    tickers_arg: str | None,
    limit: int,
) -> list[str]:
    explicit = _split_csv(tickers_arg)
    if explicit:
        tickers = explicit
    elif mode in {"ct", "all"}:
        try:
            rows = _query(conn, "SELECT ticker FROM ct_baseline.ticker_meta ORDER BY ticker")
            tickers = [row[0] for row in rows if row[0]]
        except Exception:
            tickers = []
        if not tickers:
            rows = _query(
                conn,
                "SELECT DISTINCT ticker FROM prices WHERE ticker IS NOT NULL ORDER BY ticker",
            )
            tickers = [row[0] for row in rows if row[0]]
    elif mode == "prices":
        rows = _query(
            conn,
            "SELECT DISTINCT ticker FROM prices WHERE ticker IS NOT NULL ORDER BY ticker",
        )
        tickers = [row[0] for row in rows if row[0]]
    elif mode == "watchlist":
        from idx_bandarmology import config as sm_config

        tickers = list(sm_config.WATCHLIST)
    elif mode in {"idx30", "lq45", "idx80"}:
        from idx_bandarmology import universe as sm_universe

        tickers = sm_universe.get_universe(mode)
    else:
        raise SystemExit(f"Universe tidak dikenal: {mode}")

    cleaned = sorted({str(ticker).strip().upper() for ticker in tickers if str(ticker).strip()})
    return cleaned[:limit] if limit and limit > 0 else cleaned


def _read_company(conn, ticker: str) -> dict[str, Any] | None:
    rows = _query(
        conn,
        f"""
        SELECT ticker, company_id, name, exchange, sector, sub_sector, status,
               country, source_updated_at, fetched_at
        FROM {SCHEMA}.company_meta
        WHERE ticker = %s
        """,
        (ticker.upper(),),
    )
    if not rows:
        return None
    columns = (
        "ticker",
        "company_id",
        "name",
        "exchange",
        "sector",
        "sub_sector",
        "status",
        "country",
        "source_updated_at",
        "fetched_at",
    )
    return dict(zip(columns, rows[0]))


def _is_no_data(exc: Exception) -> bool:
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        if exc.response.status_code == 404:
            return True
    message = str(exc).lower()
    return any(marker in message for marker in NO_DATA_MARKERS)


def _skip(
    conn,
    family: str,
    ticker: str,
    period_key: str,
    *,
    force: bool,
    max_age_hours: float,
) -> bool:
    if force:
        return False
    age = None if max_age_hours < 0 else max_age_hours
    return backfill_done(
        conn,
        family=family,
        ticker=ticker,
        period_key=period_key,
        max_age_hours=age,
    )


def _count(
    stats: dict[str, Counter],
    family: str,
    status: str,
    *,
    rows: int = 0,
) -> None:
    stats[family][status] += 1
    stats[family]["rows"] += rows


def _fail(
    conn,
    stats: dict[str, Counter],
    *,
    family: str,
    ticker: str,
    period_key: str,
    exc: Exception,
) -> None:
    set_backfill_state(
        conn,
        family=family,
        ticker=ticker,
        period_key=period_key,
        status="failed",
        error=f"{type(exc).__name__}: {exc}",
    )
    _count(stats, family, "failed")
    print(f"   ❌ {family} {ticker} {period_key or '-'}: {type(exc).__name__}: {exc}")


def _no_data(
    conn,
    stats: dict[str, Counter],
    *,
    family: str,
    ticker: str,
    period_key: str,
    exc: Exception | None = None,
) -> None:
    set_backfill_state(
        conn,
        family=family,
        ticker=ticker,
        period_key=period_key,
        status="no_data",
        error=str(exc)[:1000] if exc else None,
    )
    _count(stats, family, "no_data")


def _ensure_company_meta(
    conn,
    client: ExodusOwnershipClient,
    stats: dict[str, Counter],
    ticker: str,
    *,
    force: bool,
    max_age_hours: float,
    count_family: bool,
) -> dict[str, Any] | None:
    cached = _read_company(conn, ticker)
    if cached and _skip(
        conn,
        "company_meta",
        ticker,
        "",
        force=force,
        max_age_hours=max_age_hours,
    ):
        if count_family:
            _count(stats, "company_meta", "skipped")
        return cached

    try:
        payload = client.get(f"/emitten/{ticker}/info")
        meta = parse_company_info(payload, ticker=ticker)
        ingest_company_meta(conn, meta, ensure=False)
        set_backfill_state(
            conn, family="company_meta", ticker=ticker, period_key="", status="ok"
        )
        if count_family:
            _count(stats, "company_meta", "ok", rows=1)
        return {**meta, "fetched_at": datetime.now(timezone.utc)}
    except Exception as exc:  # noqa: BLE001
        if _is_no_data(exc):
            _no_data(
                conn,
                stats,
                family="company_meta",
                ticker=ticker,
                period_key="",
                exc=exc,
            )
        else:
            _fail(
                conn,
                stats,
                family="company_meta",
                ticker=ticker,
                period_key="",
                exc=exc,
            )
        return cached


def _run_holders(
    conn,
    client: ExodusOwnershipClient,
    stats: dict[str, Counter],
    ticker: str,
    company_id: int,
    periods: list[date],
    *,
    force: bool,
    max_age_hours: float,
) -> None:
    for period in periods:
        key = period.isoformat()
        if _skip(
            conn,
            "holders",
            ticker,
            key,
            force=force,
            max_age_hours=max_age_hours,
        ):
            _count(stats, "holders", "skipped")
            continue
        try:
            payload = client.get(
                f"/insider/shareholding/companies/{company_id}?report_date={key}"
            )
            parsed = parse_payload(payload, ticker=ticker, report_date=period)
            parsed["fetched_at"] = datetime.now(timezone.utc)
            ingest_records(conn, [parsed], ensure=False)
            set_backfill_state(
                conn, family="holders", ticker=ticker, period_key=key, status="ok"
            )
            _count(stats, "holders", "ok", rows=len(parsed["holders"]))
        except Exception as exc:  # noqa: BLE001
            if _is_no_data(exc):
                _no_data(
                    conn,
                    stats,
                    family="holders",
                    ticker=ticker,
                    period_key=key,
                    exc=exc,
                )
            else:
                _fail(
                    conn,
                    stats,
                    family="holders",
                    ticker=ticker,
                    period_key=key,
                    exc=exc,
                )


def _run_composition(
    conn,
    client: ExodusOwnershipClient,
    stats: dict[str, Counter],
    ticker: str,
    *,
    force: bool,
    max_age_hours: float,
) -> None:
    key = "all"
    if _skip(
        conn,
        "composition",
        ticker,
        key,
        force=force,
        max_age_hours=max_age_hours,
    ):
        _count(stats, "composition", "skipped")
        return
    try:
        payload = client.get(
            f"/insider/shareholding/composition/companies/{ticker}"
            f"?period_start={DEFAULT_PERIOD_START.isoformat()}"
            f"&period_end={date.today().isoformat()}"
            "&view=SHAREHOLDERS_COMPOSITION_VIEW_ALL"
        )
        parsed = parse_composition_payload(payload, ticker=ticker)
        skipped = parsed.get("skipped_periods") or []
        notes = None
        if skipped:
            notes = "; ".join(
                f"{item['report_date']}: {item['reason']}" for item in skipped
            )
            print(f"   ⚠️ composition {ticker}: {len(skipped)} periode invalid dilewati")
        ingest_composition(conn, parsed, ensure=False, notes=notes)
        rows = sum(len(entry["items"]) for entry in parsed["periods"])
        # A partial response leaves the family retryable: upstream may repair a
        # period, and a single composition request covers every period.
        set_backfill_state(
            conn,
            family="composition",
            ticker=ticker,
            period_key=key,
            status="partial" if skipped else "ok",
        )
        _count(stats, "composition", "ok", rows=rows)
    except Exception as exc:  # noqa: BLE001
        if _is_no_data(exc):
            _no_data(
                conn,
                stats,
                family="composition",
                ticker=ticker,
                period_key=key,
                exc=exc,
            )
        else:
            _fail(
                conn,
                stats,
                family="composition",
                ticker=ticker,
                period_key=key,
                exc=exc,
            )


def _run_chart(
    conn,
    client: ExodusOwnershipClient,
    stats: dict[str, Counter],
    ticker: str,
    *,
    value_year: int,
    force: bool,
    max_age_hours: float,
) -> None:
    key = str(value_year)
    if _skip(
        conn, "chart", ticker, key, force=force, max_age_hours=max_age_hours
    ):
        _count(stats, "chart", "skipped")
        return
    try:
        payload = client.chart(ticker, value_year=value_year)
        parsed = parse_chart_payload(payload, ticker=ticker, value_year=value_year)
        ingest_chart(conn, parsed, ensure=False)
        set_backfill_state(
            conn, family="chart", ticker=ticker, period_key=key, status="ok"
        )
        _count(stats, "chart", "ok", rows=len(parsed["points"]))
    except Exception as exc:  # noqa: BLE001
        if _is_no_data(exc):
            _no_data(
                conn,
                stats,
                family="chart",
                ticker=ticker,
                period_key=key,
                exc=exc,
            )
        else:
            _fail(
                conn,
                stats,
                family="chart",
                ticker=ticker,
                period_key=key,
                exc=exc,
            )


def _run_majorholder(
    conn,
    client: ExodusOwnershipClient,
    stats: dict[str, Counter],
    ticker: str,
    *,
    start: date | None,
    end: date | None,
    max_pages: int,
    force: bool,
    max_age_hours: float,
) -> None:
    if max_age_hours >= 0:
        key = "latest"
    else:
        key = f"full:{start}:{end}:{max_pages}"
    if _skip(
        conn,
        "majorholder",
        ticker,
        key,
        force=force,
        max_age_hours=max_age_hours,
    ):
        _count(stats, "majorholder", "skipped")
        return

    movements: list[dict[str, Any]] = []
    is_more = True
    page = 1
    try:
        while is_more:
            path = f"/insider/company/majorholder?symbol={ticker}&page={page}"
            if start:
                path += f"&date_start={start.isoformat()}"
            if end:
                path += f"&date_end={end.isoformat()}"
            payload = client.get(path)
            parsed = parse_majorholder_payload(payload, ticker=ticker)
            page_rows = parsed["movements"]
            movements.extend(page_rows)
            is_more = bool(parsed["is_more"]) and bool(page_rows)
            page += 1
            if max_pages and page > max_pages:
                break

        if not movements:
            _no_data(
                conn,
                stats,
                family="majorholder",
                ticker=ticker,
                period_key=key,
            )
            return

        ingest_majorholder(
            conn,
            {"ticker": ticker, "movements": movements},
            ensure=False,
        )
        set_backfill_state(
            conn, family="majorholder", ticker=ticker, period_key=key, status="ok"
        )
        _count(stats, "majorholder", "ok", rows=len(movements))
    except Exception as exc:  # noqa: BLE001
        _fail(
            conn,
            stats,
            family="majorholder",
            ticker=ticker,
            period_key=key,
            exc=exc,
        )


def _run_ubo(
    conn,
    client: ExodusOwnershipClient,
    stats: dict[str, Counter],
    ticker: str,
    *,
    force: bool,
    max_age_hours: float,
) -> None:
    key = "latest"
    if _skip(conn, "ubo", ticker, key, force=force, max_age_hours=max_age_hours):
        _count(stats, "ubo", "skipped")
        return
    try:
        payload = client.get(f"/insider/shareholding/ubo/companies/{ticker}")
        parsed = parse_ubo_payload(payload, ticker=ticker)
        ingest_ubo(conn, parsed, ensure=False)
        set_backfill_state(
            conn, family="ubo", ticker=ticker, period_key=key, status="ok"
        )
        _count(stats, "ubo", "ok", rows=len(parsed["owners"]))
    except Exception as exc:  # noqa: BLE001
        if _is_no_data(exc):
            _no_data(
                conn,
                stats,
                family="ubo",
                ticker=ticker,
                period_key=key,
                exc=exc,
            )
        else:
            _fail(
                conn,
                stats,
                family="ubo",
                ticker=ticker,
                period_key=key,
                exc=exc,
            )


def _process_ticker(
    conn,
    client: ExodusOwnershipClient,
    stats: dict[str, Counter],
    ticker: str,
    families: list[str],
    periods: list[date],
    args: argparse.Namespace,
) -> None:
    company: dict[str, Any] | None = None
    if "company_meta" in families or "holders" in families:
        company = _ensure_company_meta(
            conn,
            client,
            stats,
            ticker,
            force=args.force,
            max_age_hours=args.max_age_hours,
            count_family="company_meta" in families,
        )

    if "holders" in families:
        company_id = (company or {}).get("company_id")
        if company_id:
            _run_holders(
                conn,
                client,
                stats,
                ticker,
                int(company_id),
                periods,
                force=args.force,
                max_age_hours=args.max_age_hours,
            )
        else:
            for period in periods:
                _fail(
                    conn,
                    stats,
                    family="holders",
                    ticker=ticker,
                    period_key=period.isoformat(),
                    exc=RuntimeError("company_id tidak tersedia"),
                )

    if "composition" in families:
        _run_composition(
            conn,
            client,
            stats,
            ticker,
            force=args.force,
            max_age_hours=args.max_age_hours,
        )
    if "chart" in families:
        _run_chart(
            conn,
            client,
            stats,
            ticker,
            value_year=args.value_year,
            force=args.force,
            max_age_hours=args.max_age_hours,
        )
    if "majorholder" in families:
        _run_majorholder(
            conn,
            client,
            stats,
            ticker,
            start=args.majorholder_start_date,
            end=args.majorholder_end_date,
            max_pages=args.majorholder_pages,
            force=args.force,
            max_age_hours=args.max_age_hours,
        )
    if "ubo" in families:
        _run_ubo(
            conn,
            client,
            stats,
            ticker,
            force=args.force,
            max_age_hours=args.max_age_hours,
        )


def _print_status(conn) -> None:
    print("\n=== STATUS FAMILY DATA CT ===")
    for family, (status, note) in FAMILY_STATUS.items():
        print(f"{family:20s} {status:20s} {note}")
    counts = staging_counts(conn)
    print("\n=== ROW COUNT STAGING ===")
    for label, count in counts.items():
        print(f"{label:24s} {count:>12,}")


def _print_summary(
    conn,
    stats: dict[str, Counter],
    *,
    tickers: int,
    periods: list[date],
    started: float,
    json_output: bool,
) -> None:
    elapsed = time.monotonic() - started
    print("\n=== RINGKASAN BACKFILL OWNERSHIP ===")
    print(f"Ticker: {tickers} | Periode holder: {len(periods)} | Waktu: {elapsed/60:.1f} menit")
    print(
        f"{'family':16s} {'ok':>6s} {'skip':>6s} {'no_data':>8s} "
        f"{'failed':>7s} {'rows':>10s}"
    )
    for family in ALL_FAMILIES:
        row = stats[family]
        print(
            f"{family:16s} {row['ok']:>6d} {row['skipped']:>6d} "
            f"{row['no_data']:>8d} {row['failed']:>7d} {row['rows']:>10d}"
        )
    _print_status(conn)

    if json_output:
        payload = {
            "tickers": tickers,
            "periods": [period.isoformat() for period in periods],
            "elapsed_seconds": round(elapsed, 2),
            "families": {family: dict(stats[family]) for family in ALL_FAMILIES},
            "staging": staging_counts(conn),
            "status": FAMILY_STATUS,
        }
        print("\n=== JSON ===")
        print(json.dumps(payload, indent=2, default=str))


def _default_majorholder_start(args: argparse.Namespace, periods: list[date]) -> date | None:
    if args.majorholder_start:
        return date.fromisoformat(args.majorholder_start)
    if args.periods.strip().lower() in {"latest", "current"}:
        return date.today() - timedelta(days=45)
    if periods:
        return min(periods) - timedelta(days=7)
    return None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Backfill source-backed Creative Trader ownership data into ownership_staging"
    )
    parser.add_argument("--universe", default="ct", help="ct, all, prices, watchlist, idx80, lq45, idx30")
    parser.add_argument("--tickers", help="Comma-separated ticker override")
    parser.add_argument("--limit", type=int, default=0, help="Batasi jumlah ticker (uji coba)")
    parser.add_argument(
        "--periods",
        default="latest",
        help="latest, all, last3/last6, atau daftar YYYY-MM / YYYY-MM-DD",
    )
    parser.add_argument("--start", help="Awal periode (YYYY-MM-DD), default 2026-02-01")
    parser.add_argument("--end", help="Akhir periode (YYYY-MM-DD)")
    parser.add_argument(
        "--families",
        default="all",
        help="all atau comma list: company_meta,holders,composition,chart,majorholder,ubo",
    )
    parser.add_argument("--value-year", type=int, default=12, help="Chart lookback: 6/12/24/36")
    parser.add_argument("--majorholder-start", help="Filter awal majorholder (YYYY-MM-DD)")
    parser.add_argument("--majorholder-end", help="Filter akhir majorholder (YYYY-MM-DD)")
    parser.add_argument(
        "--majorholder-pages",
        type=int,
        default=0,
        help="0 = semua halaman; N = batasi N halaman",
    )
    parser.add_argument(
        "--rate-limit",
        type=float,
        default=float(os.environ.get("BROKER_RATE_LIMIT", "60")),
        help="Request per menit (default 60)",
    )
    parser.add_argument(
        "--max-age-hours",
        type=float,
        default=-1,
        help="-1 = skip state ok; 0 = selalu ambil ulang; N = refetch jika lebih lama dari N jam",
    )
    parser.add_argument("--force", action="store_true", help="Abaikan state dan ambil ulang")
    parser.add_argument("--dry-run", action="store_true", help="Tampilkan rencana tanpa menulis")
    parser.add_argument("--report", action="store_true", help="Tampilkan coverage yang sudah ada")
    parser.add_argument("--json", action="store_true", help="Cetak ringkasan JSON di akhir")
    parser.add_argument("--skip-token-check", action="store_true", help="Lewati pre-check token")
    parser.add_argument("--script-name", default="backfill_ownership", help="Nama pemanggil untuk log")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        args.families_list = _parse_families(args.families)
    except SystemExit as exc:
        parser.error(str(exc))

    conn = psycopg2.connect(settings.DATABASE_URL)
    try:
        ensure_schema(conn)
        if args.report:
            _print_status(conn)
            return 0

        tickers = _resolve_universe(
            conn,
            args.universe,
            tickers_arg=args.tickers,
            limit=args.limit,
        )
        if not tickers:
            print("Tidak ada ticker yang dipilih.")
            return 1

        start = date.fromisoformat(args.start) if args.start else None
        end = date.fromisoformat(args.end) if args.end else None
        periods = _resolve_periods(conn, args.periods, start=start, end=end)

        args.majorholder_start_date = _default_majorholder_start(args, periods)
        args.majorholder_end_date = (
            date.fromisoformat(args.majorholder_end) if args.majorholder_end else date.today()
        )

        print("=== RENCANA BACKFILL OWNERSHIP ===")
        print(f"Script       : {args.script_name}")
        print(f"Universe     : {args.universe} ({len(tickers)} ticker)")
        print(f"Periode      : {', '.join(p.isoformat() for p in periods)}")
        print(f"Families     : {', '.join(args.families_list)}")
        print(f"Rate limit   : {args.rate_limit:.1f} req/menit")
        print(
            "Majorholder  : "
            f"{args.majorholder_start_date} .. {args.majorholder_end_date} "
            f"({'semua' if args.majorholder_pages == 0 else args.majorholder_pages} halaman)"
        )
        print(f"Force        : {args.force} | Max age: {args.max_age_hours} jam")

        if args.dry_run:
            estimated = 0
            if "company_meta" in args.families_list or "holders" in args.families_list:
                estimated += len(tickers)
            if "holders" in args.families_list:
                estimated += len(tickers) * len(periods)
            if "composition" in args.families_list:
                estimated += len(tickers)
            if "chart" in args.families_list:
                estimated += len(tickers) + 1
            if "majorholder" in args.families_list:
                estimated += len(tickers) * (args.majorholder_pages or 3)
            if "ubo" in args.families_list:
                estimated += len(tickers)
            minutes = estimated / max(args.rate_limit, 1.0)
            print(
                f"Estimasi     : ~{estimated:,} request, "
                f"~{minutes:.0f} menit pada {args.rate_limit:.0f} req/menit"
            )
            print("Dry-run: tidak ada request API atau tulisan database.")
            return 0

        if not args.skip_token_check:
            from idx_bandarmology import broker_api

            print("\n🔐 Memeriksa token Stockbit...")
            if not broker_api.ensure_token_valid():
                print("🛑 Token Stockbit tidak valid dan gagal diperbarui.")
                return 1

        client = ExodusOwnershipClient(rate_limit=args.rate_limit)
        stats: dict[str, Counter] = {
            family: Counter({"ok": 0, "skipped": 0, "no_data": 0, "failed": 0, "rows": 0})
            for family in ALL_FAMILIES
        }
        started = time.monotonic()

        for index, ticker in enumerate(tickers, start=1):
            try:
                _process_ticker(
                    conn,
                    client,
                    stats,
                    ticker,
                    args.families_list,
                    periods,
                    args,
                )
            except Exception as exc:  # noqa: BLE001
                print(f"   ❌ Ticker {ticker} gagal total: {type(exc).__name__}: {exc}")
                for family in args.families_list:
                    _count(stats, family, "failed")

            if index % 10 == 0 or index == len(tickers):
                elapsed = time.monotonic() - started
                rate = index / elapsed if elapsed > 0 else 0
                eta = (len(tickers) - index) / rate if rate > 0 else 0
                print(
                    f"[{index}/{len(tickers)}] {ticker} | "
                    f"{rate:.2f} ticker/dtk | ETA {eta/60:.1f} menit"
                )

        _print_summary(
            conn,
            stats,
            tickers=len(tickers),
            periods=periods,
            started=started,
            json_output=args.json,
        )
        failed = sum(stats[family]["failed"] for family in ALL_FAMILIES)
        return 0 if failed == 0 else 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
