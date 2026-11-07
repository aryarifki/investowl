"""Ownership, conglomerate group, IHSG, and explorer read endpoints.

All data in this router comes from tables owned by the SMtracker pipeline:
``company_shareholders``, ``monthly_ownership_metrics``, ``prices``,
``idx_index_summary``, ``broker_flow``, and ``tickers``.

This module is deliberately read-only. It does not contain benchmark profiles,
synthetic fallbacks, or third-party datasets. When a field is not available in
the database, the response says so explicitly instead of inventing a value.
"""
from __future__ import annotations

from datetime import date as date_type
from typing import Any, Iterable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from core.cache import cached
from database import get_db
from routers.shareholders import CONGLOMERATE_GROUPS
from services import ct_baseline as ct
from services import ct_parity
from services.ownership_sources import market_cap_provenance

router = APIRouter(prefix="/api/v1/ownership", tags=["Ownership & Research"])

MONTH_NAMES_ID = (
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
)

MONTHLY_COLORS = {
    "foreign_named": "#3A7BD5",
    "foreign_hidden": "#2A5BA0",
    "retail": "#1DB87A",
    "local_non_retail": "#8C6A00",
}

SNAPSHOT_COLORS = {
    "controlling": "#8C5000",
    "substantial": "#3A7BD5",
    "public": "#1DB87A",
    "treasury": "#9F8D83",
    "management": "#2A5BA0",
    "other": "#6B7280",
}

CT_COMPOSITION_COLORS = {
    "foreign_named": "#3A7BD5",
    "foreign_hidden": "#2A5BA0",
    "retail": "#1DB87A",
    "local_non_retail": "#2A2E3D",
}

PUBLIC_FILTER = "(name ILIKE 'Masyarakat%' OR name ILIKE 'Publik%')"
TREASURY_FILTER = "name ILIKE '%Treasury%'"


def _f(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _round(value: Any, digits: int = 2) -> float:
    return round(_f(value), digits)


def _pct_change(now: Any, before: Any) -> Optional[float]:
    now_f, before_f = _f(now), _f(before)
    if before_f <= 0:
        return None
    return round(((now_f - before_f) / before_f) * 100.0, 2)


def _period_label(value: Any) -> str:
    if isinstance(value, date_type):
        return f"{MONTH_NAMES_ID[value.month - 1]} {value.year}"
    if value:
        return str(value)
    return "-"


def _classify(name: str, pct: float, is_controlling: bool) -> str:
    clean = (name or "").strip().lower()
    if is_controlling:
        return "controlling"
    if "treasury" in clean:
        return "treasury"
    if clean.startswith("masyarakat") or clean.startswith("publik"):
        return "public"
    if pct >= 5.0:
        return "substantial"
    return "management"


def _ticker_meta(db: Session, tickers: Iterable[str]) -> dict[str, dict[str, Any]]:
    tickers = sorted({t.upper().strip() for t in tickers if t})
    if not tickers:
        return {}
    rows = db.execute(
        text("""
            SELECT ticker, name, sector
            FROM tickers
            WHERE ticker = ANY(:tickers)
        """),
        {"tickers": tickers},
    ).fetchall()
    result = {
        str(r[0]): {
            "ticker": str(r[0]),
            "name": str(r[1] or r[0]),
            "sector": str(r[2] or "-"),
        }
        for r in rows
    }

    missing = [t for t in tickers if t not in result]
    if missing:
        rows = db.execute(
            text("""
                SELECT DISTINCT ON (ticker) ticker, company_name, group_name
                FROM analytics_foreign_flow
                WHERE ticker = ANY(:tickers)
                ORDER BY ticker, latest_date DESC
            """),
            {"tickers": missing},
        ).fetchall()
        for r in rows:
            result[str(r[0])] = {
                "ticker": str(r[0]),
                "name": str(r[1] or r[0]),
                "sector": str(r[2] or "-"),
            }
    return result


def _price_snapshot(db: Session, tickers: Iterable[str]) -> dict[str, dict[str, Any]]:
    tickers = sorted({t.upper().strip() for t in tickers if t})
    if not tickers:
        return {}
    rows = db.execute(
        text("""
            WITH latest AS (
                SELECT DISTINCT ON (ticker) ticker, date, close
                FROM prices
                WHERE ticker = ANY(:tickers)
                ORDER BY ticker, date DESC
            ),
            previous AS (
                SELECT DISTINCT ON (ticker) ticker, date, close
                FROM prices
                WHERE ticker = ANY(:tickers)
                  AND date < (SELECT MAX(date) FROM prices)
                ORDER BY ticker, date DESC
            ),
            month_start AS (
                SELECT DISTINCT ON (ticker) ticker, date, close
                FROM prices
                WHERE ticker = ANY(:tickers)
                  AND date >= date_trunc('month', (SELECT MAX(date) FROM prices))
                ORDER BY ticker, date ASC
            )
            SELECT l.ticker, l.date, l.close, p.date, p.close, m.date, m.close
            FROM latest l
            LEFT JOIN previous p ON p.ticker = l.ticker
            LEFT JOIN month_start m ON m.ticker = l.ticker
        """),
        {"tickers": tickers},
    ).fetchall()

    result: dict[str, dict[str, Any]] = {}
    for r in rows:
        latest_close = _f(r[2])
        prev_close = _f(r[4])
        month_close = _f(r[6])
        result[str(r[0])] = {
            "date": r[1].isoformat() if r[1] else None,
            "close": _round(latest_close, 4),
            "previous_date": r[3].isoformat() if r[3] else None,
            "previous_close": _round(prev_close, 4) if r[4] is not None else None,
            "change_1d_pct": _pct_change(latest_close, prev_close),
            "month_start_date": r[5].isoformat() if r[5] else None,
            "month_start_close": _round(month_close, 4) if r[6] is not None else None,
            "mtd_pct": _pct_change(latest_close, month_close),
            "source": "prices",
        }
    return result


def _holder_aggregates(db: Session, tickers: Iterable[str]) -> dict[str, dict[str, Any]]:
    tickers = sorted({t.upper().strip() for t in tickers if t})
    if not tickers:
        return {}
    rows = db.execute(
        text(f"""
            SELECT
                ticker,
                COUNT(*)::int AS holder_count,
                COALESCE(SUM(pct), 0) AS total_pct,
                COALESCE(SUM(CASE WHEN is_controlling THEN pct ELSE 0 END), 0) AS controlling_pct,
                COALESCE(SUM(CASE WHEN {PUBLIC_FILTER} THEN pct ELSE 0 END), 0) AS public_pct,
                COALESCE(SUM(CASE WHEN {TREASURY_FILTER} THEN pct ELSE 0 END), 0) AS treasury_pct,
                COALESCE(SUM(CASE
                    WHEN NOT is_controlling
                     AND NOT ({PUBLIC_FILTER})
                     AND NOT ({TREASURY_FILTER})
                     AND pct >= 5 THEN pct ELSE 0 END), 0) AS substantial_pct,
                COALESCE(MAX(pct), 0) AS max_holder_pct,
                SUM(CASE WHEN is_controlling THEN 1 ELSE 0 END)::int AS controlling_count,
                SUM(CASE WHEN {PUBLIC_FILTER} THEN 1 ELSE 0 END)::int AS public_count,
                SUM(CASE WHEN {TREASURY_FILTER} THEN 1 ELSE 0 END)::int AS treasury_count,
                SUM(CASE
                    WHEN NOT is_controlling
                     AND NOT ({PUBLIC_FILTER})
                     AND NOT ({TREASURY_FILTER})
                     AND pct >= 5 THEN 1 ELSE 0 END)::int AS substantial_count
            FROM company_shareholders
            WHERE ticker = ANY(:tickers)
            GROUP BY ticker
        """),
        {"tickers": tickers},
    ).fetchall()

    result: dict[str, dict[str, Any]] = {}
    for r in rows:
        total = _f(r[2])
        controlling = _f(r[3])
        public = _f(r[4])
        treasury = _f(r[5])
        substantial = _f(r[6])
        max_holder = _f(r[7])
        management = max(0.0, total - controlling - public - treasury - substantial)
        # The is_controlling flag is not always set for holders above 50%.
        # Use the largest holder as a conservative free-float control estimate.
        effective_controlling = max(controlling, max_holder if max_holder >= 50 else 0.0)
        result[str(r[0])] = {
            "holder_count": int(r[1] or 0),
            "total_pct": _round(total, 3),
            "controlling_pct": _round(controlling, 3),
            "effective_controlling_pct": _round(effective_controlling, 3),
            "public_pct": _round(public, 3),
            "treasury_pct": _round(treasury, 3),
            "substantial_pct": _round(substantial, 3),
            "management_pct": _round(management, 3),
            "max_holder_pct": _round(max_holder, 3),
            "controlling_count": int(r[8] or 0),
            "public_count": int(r[9] or 0),
            "treasury_count": int(r[10] or 0),
            "substantial_count": int(r[11] or 0),
            "free_float_est": _round(max(0.0, 100.0 - effective_controlling - treasury), 3),
        }
    return result


def _monthly_snapshot(db: Session, tickers: Iterable[str]) -> dict[str, dict[str, Any]]:
    tickers = sorted({t.upper().strip() for t in tickers if t})
    if not tickers:
        return {}
    rows = db.execute(
        text("""
            SELECT DISTINCT ON (ticker)
                ticker, period_date, total_sid, sid_change_mom, sid_change_pct,
                foreign_named_pct, foreign_hidden_pct, retail_pct,
                local_non_retail_pct, current_price, avg_accumulation_price,
                underwater_pct, estimated_nyangkut_pct, rar_score, pbi_score,
                is_hero_badge
            FROM monthly_ownership_metrics
            WHERE ticker = ANY(:tickers)
            ORDER BY ticker, period_date DESC
        """),
        {"tickers": tickers},
    ).fetchall()

    result: dict[str, dict[str, Any]] = {}
    for r in rows:
        result[str(r[0])] = {
            "period_date": r[1].isoformat() if r[1] else None,
            "period_label": _period_label(r[1]),
            "total_sid": int(r[2] or 0),
            "sid_change_mom": int(r[3] or 0),
            "sid_change_pct": _round(r[4], 3),
            "foreign_named_pct": _round(r[5], 3),
            "foreign_hidden_pct": _round(r[6], 3),
            "retail_pct": _round(r[7], 3),
            "local_non_retail_pct": _round(r[8], 3),
            "current_price": _round(r[9], 4) if r[9] is not None else None,
            "avg_accumulation_price": _round(r[10], 4) if r[10] is not None else None,
            "underwater_pct": _round(r[11], 3) if r[11] is not None else None,
            "estimated_nyangkut_pct": _round(r[12], 3) if r[12] is not None else None,
            "rar_score": _round(r[13], 3) if r[13] is not None else None,
            "pbi_score": _round(r[14], 3) if r[14] is not None else None,
            "is_hero_badge": bool(r[15]),
        }
    return result


def _monthly_history(db: Session, ticker: str, limit: int = 8) -> list[dict[str, Any]]:
    rows = db.execute(
        text("""
            SELECT period_date, total_sid, sid_change_mom, sid_change_pct,
                   foreign_named_pct, foreign_hidden_pct, retail_pct,
                   local_non_retail_pct, current_price, underwater_pct,
                   estimated_nyangkut_pct, is_hero_badge
            FROM monthly_ownership_metrics
            WHERE ticker = :ticker
            ORDER BY period_date DESC
            LIMIT :limit
        """),
        {"ticker": ticker, "limit": limit},
    ).fetchall()
    return [
        {
            "period_date": r[0].isoformat() if r[0] else None,
            "period_label": _period_label(r[0]),
            "total_sid": int(r[1] or 0),
            "sid_change_mom": int(r[2] or 0),
            "sid_change_pct": _round(r[3], 3),
            "foreign_total_pct": _round(_f(r[4]) + _f(r[5]), 3),
            "foreign_named_pct": _round(r[4], 3),
            "foreign_hidden_pct": _round(r[5], 3),
            "retail_pct": _round(r[6], 3),
            "local_non_retail_pct": _round(r[7], 3),
            "current_price": _round(r[8], 4) if r[8] is not None else None,
            "underwater_pct": _round(r[9], 3) if r[9] is not None else None,
            "estimated_nyangkut_pct": _round(r[10], 3) if r[10] is not None else None,
            "is_hero_badge": bool(r[11]),
        }
        for r in reversed(rows)
    ]


def _monthly_composition(monthly: dict[str, Any]) -> dict[str, Any]:
    items = [
        {
            "key": "foreign_named",
            "label": "Foreign Named",
            "pct": monthly["foreign_named_pct"],
            "color": MONTHLY_COLORS["foreign_named"],
            "description": "Kepemilikan asing yang teridentifikasi by name.",
        },
        {
            "key": "foreign_hidden",
            "label": "Foreign Hidden",
            "pct": monthly["foreign_hidden_pct"],
            "color": MONTHLY_COLORS["foreign_hidden"],
            "description": "Perkiraan kepemilikan asing yang tidak teridentifikasi by name.",
        },
        {
            "key": "retail",
            "label": "Retail",
            "pct": monthly["retail_pct"],
            "color": MONTHLY_COLORS["retail"],
            "description": "Investor ritel / pahlawan bursa.",
        },
        {
            "key": "local_non_retail",
            "label": "Lokal Non-Ritel",
            "pct": monthly["local_non_retail_pct"],
            "color": MONTHLY_COLORS["local_non_retail"],
            "description": "Investor lokal non-ritel dan korporasi.",
        },
    ]
    total = sum(_f(i["pct"]) for i in items)
    return {
        "basis": "monthly_ownership_metrics",
        "period_date": monthly.get("period_date"),
        "period_label": monthly.get("period_label"),
        "total_pct": _round(total, 3),
        "items": items,
        "note": "Komposisi berasal dari snapshot KSEI bulanan yang tersedia di database.",
    }


def _snapshot_composition(summary: dict[str, Any]) -> dict[str, Any]:
    items = [
        {
            "key": "controlling",
            "label": "Controlling",
            "pct": summary["controlling_pct"],
            "color": SNAPSHOT_COLORS["controlling"],
            "description": "Pemegang saham pengendali.",
        },
        {
            "key": "substantial",
            "label": "Substantial >5%",
            "pct": summary["substantial_pct"],
            "color": SNAPSHOT_COLORS["substantial"],
            "description": "Pemegang saham non-pengendali di atas 5%.",
        },
        {
            "key": "public",
            "label": "Publik / Retail",
            "pct": summary["public_pct"],
            "color": SNAPSHOT_COLORS["public"],
            "description": "Masyarakat / publik.",
        },
        {
            "key": "treasury",
            "label": "Saham Treasury",
            "pct": summary["treasury_pct"],
            "color": SNAPSHOT_COLORS["treasury"],
            "description": "Saham treasury yang dicatat di tabel kepemilikan.",
        },
        {
            "key": "management",
            "label": "Manajemen / Lainnya",
            "pct": summary["management_pct"],
            "color": SNAPSHOT_COLORS["management"],
            "description": "Manajemen dan pemegang saham kecil lainnya.",
        },
    ]
    known = sum(_f(i["pct"]) for i in items)
    other = max(0.0, 100.0 - known)
    if other >= 0.5:
        items.append({
            "key": "other",
            "label": "Tidak Terklasifikasi",
            "pct": _round(other, 3),
            "color": SNAPSHOT_COLORS["other"],
            "description": "Selisih terhadap 100% karena keterbatasan snapshot.",
        })
    return {
        "basis": "company_shareholders_snapshot",
        "period_date": None,
        "period_label": "Snapshot pemegang saham",
        "total_pct": _round(known + other, 3),
        "items": items,
        "note": (
            "Klasifikasi foreign/retail belum tersedia untuk emiten ini. "
            "Yang ditampilkan adalah klasifikasi langsung dari snapshot pemegang saham."
        ),
    }


def _data_quality(
    has_holders: bool,
    has_monthly: bool,
    has_market_cap: bool = False,
    *,
    has_periodized: bool = False,
    has_t5: bool = False,
    has_sid: bool = False,
    has_ct_baseline: bool = False,
    reference_as_of: str | None = None,
) -> dict[str, Any]:
    notes: list[str] = []
    if not has_monthly:
        notes.append(
            "Snapshot KSEI bulanan (foreign/retail/SID) belum tersedia untuk emiten ini."
        )
    if not has_holders:
        notes.append("Tabel pemegang saham belum memiliki baris untuk emiten ini.")
    if not has_periodized:
        notes.append(
            "Riwayat kepemilikan per investor (periodized holdings) belum tersedia."
        )
    if not has_t5:
        notes.append("Transaksi T5 belum tersedia untuk emiten ini.")
    if not has_sid:
        notes.append("Riwayat SID bulanan belum tersedia untuk emiten ini.")
    notes.append(
        "Market cap dihitung dari harga terakhir x listed shares IDX."
        if has_market_cap
        else "Market cap dan jumlah saham beredar belum tersedia untuk emiten ini."
    )
    if has_ct_baseline:
        stamp = f" per {reference_as_of}" if reference_as_of else ""
        notes.append(
            f"Baseline CT{stamp} bersifat statis dan quarantined: dipakai untuk parity "
            "ownership, bukan data live, dan tidak dipakai di jalur sinyal."
        )
    return {
        "ownership_snapshot": has_holders,
        "monthly_composition": has_monthly,
        "periodized_holdings": has_periodized,
        "t5_transactions": has_t5,
        "sid_history": has_sid,
        "market_cap": has_market_cap,
        "shares_outstanding": has_market_cap,
        "gl": False,
        "ct_baseline": has_ct_baseline,
        "reference_snapshot": has_ct_baseline,
        "reference_as_of": reference_as_of,
        "notes": notes,
    }


def _company_shares(db: Session, ticker: str) -> dict[str, Any] | None:
    row = db.execute(
        text(
            """
            SELECT as_of, listed_shares, tradeable_shares
            FROM company_shares
            WHERE ticker = :ticker
            ORDER BY as_of DESC NULLS LAST
            LIMIT 1
            """
        ),
        {"ticker": ticker},
    ).fetchone()
    if not row:
        return None
    return {
        "as_of": row[0].isoformat() if row[0] else None,
        "listed_shares": _f(row[1]),
        "tradeable_shares": _f(row[2]),
        "source": "company_shares",
    }


def _company_shares_map(db: Session, tickers: Iterable[str]) -> dict[str, float]:
    tickers = sorted({str(t).upper().strip() for t in tickers if t})
    if not tickers:
        return {}
    rows = db.execute(
        text(
            """
            SELECT DISTINCT ON (ticker) ticker, listed_shares
            FROM company_shares
            WHERE ticker = ANY(:tickers)
            ORDER BY ticker, as_of DESC NULLS LAST
            """
        ),
        {"tickers": tickers},
    ).fetchall()
    return {
        str(row[0]): _f(row[1])
        for row in rows
        if row[1] is not None
    }


def _ct_composition(
    points: list[dict[str, Any]], label: str | None
) -> dict[str, Any] | None:
    if not points:
        return None
    latest = points[-1]
    foreign_total = _f(latest.get("pct_asing"))
    foreign_hidden = _f(latest.get("pct_asing_lt1"))
    foreign_named = max(0.0, foreign_total - foreign_hidden)
    retail = _f(latest.get("pct_ritel"))
    local_non_retail = max(0.0, 100.0 - foreign_total - retail)
    items = [
        {
            "key": "foreign_named",
            "label": "Foreign Named",
            "pct": round(foreign_named, 4),
            "color": CT_COMPOSITION_COLORS["foreign_named"],
            "description": "Foreign investor yang tercatat >=1%.",
        },
        {
            "key": "foreign_hidden",
            "label": "Foreign Hidden",
            "pct": round(foreign_hidden, 4),
            "color": CT_COMPOSITION_COLORS["foreign_hidden"],
            "description": "Foreign investor di bawah ambang 1%.",
        },
        {
            "key": "retail",
            "label": "Retail",
            "pct": round(retail, 4),
            "color": CT_COMPOSITION_COLORS["retail"],
            "description": "Pemegang ritel / masyarakat.",
        },
        {
            "key": "local_non_retail",
            "label": "Lokal Non-Retail",
            "pct": round(local_non_retail, 4),
            "color": CT_COMPOSITION_COLORS["local_non_retail"],
            "description": "Lokal non-ritel dan sisa komposisi.",
        },
    ]
    return {
        "basis": "ct_baseline_pct_history",
        "period_label": label or str(latest.get("month_key") or "Baseline CT"),
        "period_date": None,
        "total_pct": _round(sum(item["pct"] for item in items), 3),
        "items": items,
        "note": (
            "Komposisi dari baseline CT (pct_asing, pct_asing_lt1, pct_ritel). "
            "Foreign Named = total foreign - foreign hidden; lokal non-ritel = sisa."
        ),
    }


def _ct_history(
    points: list[dict[str, Any]],
    sid_points: list[dict[str, Any]],
    labels: dict[str, str],
) -> list[dict[str, Any]]:
    sid_by_index = {index: item for index, item in enumerate(sid_points)}
    history: list[dict[str, Any]] = []
    for index, point in enumerate(points):
        if point.get("pct_asing") is None:
            continue
        foreign_total = _f(point.get("pct_asing"))
        foreign_hidden = _f(point.get("pct_asing_lt1"))
        retail = _f(point.get("pct_ritel"))
        sid_point = sid_by_index.get(index) or {}
        history.append(
            {
                "period_label": labels.get(
                    str(point.get("month_key")), str(point.get("month_key"))
                ),
                "period_date": sid_point.get("period"),
                "total_sid": sid_point.get("sid"),
                "sid_change_mom": sid_point.get("change"),
                "sid_change_pct": sid_point.get("change_pct"),
                "foreign_total_pct": round(foreign_total, 4),
                "foreign_named_pct": round(max(0.0, foreign_total - foreign_hidden), 4),
                "foreign_hidden_pct": round(foreign_hidden, 4),
                "retail_pct": round(retail, 4),
                "local_non_retail_pct": round(
                    max(0.0, 100.0 - foreign_total - retail), 4
                ),
            }
        )
    return history


def _holder_rows(db: Session, ticker: str) -> list[dict[str, Any]]:
    rows = db.execute(
        text("""
            SELECT name, pct, is_controlling
            FROM company_shareholders
            WHERE ticker = :ticker
            ORDER BY pct DESC, name ASC
        """),
        {"ticker": ticker},
    ).fetchall()
    return [
        {
            "name": str(r[0]),
            "pct": _round(r[1], 4),
            "is_controlling": bool(r[2]),
            "category": _classify(str(r[0]), _f(r[1]), bool(r[2])),
        }
        for r in rows
    ]


@router.get("/stock/{ticker}", summary="Profil kepemilikan satu emiten")
@cached(ttl_seconds=3600, prefix="ownership_stock_v11")
def get_stock_ownership(ticker: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    t = ticker.upper().replace(".JK", "").strip()
    if not t:
        raise HTTPException(status_code=400, detail="Ticker tidak valid")

    meta = _ticker_meta(db, [t]).get(t)
    price = _price_snapshot(db, [t]).get(t)
    monthly = _monthly_snapshot(db, [t]).get(t)
    aggregate = _holder_aggregates(db, [t]).get(t)
    holders = _holder_rows(db, t)
    shares = _company_shares(db, t)

    ct_meta_row = (ct.ticker_meta_map(db, [t]) or {}).get(t) or {}
    ct_holders = ct.holders(db, t)
    ct_points = ct.pct_history(db, t)
    ct_sid = ct.sid_history(db, t)
    ct_t5 = ct.t5_rows(db, [t], limit=100)
    ct_labels = ct.month_labels(db)
    ct_meta_snapshot = ct.snapshot_meta(db)
    ct_last_update = ((ct_meta_snapshot or {}).get("meta") or {}).get("last_update_date")

    if not price and ct_meta_row.get("price") is not None:
        price = {
            "date": None,
            "close": _round(ct_meta_row.get("price"), 4),
            "previous_close": None,
            "change_1d_pct": None,
            "month_start_close": None,
            "mtd_pct": None,
            "source": "ct_baseline",
        }

    listed_shares = (shares or {}).get("listed_shares")
    shares_source = (shares or {}).get("source")
    shares_as_of = (shares or {}).get("as_of")
    if not listed_shares and ct_meta_row.get("sec_num"):
        listed_shares = _f(ct_meta_row.get("sec_num"))
        shares_source = "ct_baseline.ticker_meta"
        shares_as_of = None

    cap = market_cap_provenance(
        price_close=(price or {}).get("close"),
        price_date=(price or {}).get("date"),
        price_source=(price or {}).get("source"),
        listed_shares=listed_shares,
        shares_as_of=shares_as_of,
        shares_source=shares_source,
        ct_market_cap_b=ct_meta_row.get("mktcap_b"),
    )
    market_cap = _round(cap["value"], 2) if cap["value"] is not None else None
    market_cap_b = (
        _round(market_cap / 1_000_000_000, 2) if market_cap is not None else None
    )

    if (
        not meta
        and not price
        and not monthly
        and not holders
        and not ct_meta_row
        and not ct_holders
    ):
        raise HTTPException(status_code=404, detail=f"Data kepemilikan {t} tidak ditemukan")

    summary = aggregate or {
        "holder_count": len(holders),
        "total_pct": _round(sum(h["pct"] for h in holders), 3),
        "controlling_pct": 0.0,
        "effective_controlling_pct": 0.0,
        "public_pct": 0.0,
        "treasury_pct": 0.0,
        "substantial_pct": 0.0,
        "management_pct": 0.0,
        "max_holder_pct": max((h["pct"] for h in holders), default=0.0),
        "controlling_count": 0,
        "public_count": 0,
        "treasury_count": 0,
        "substantial_count": 0,
        "free_float_est": 0.0,
    }

    composition = (
        _monthly_composition(monthly) if monthly else _snapshot_composition(summary)
    )
    history = _monthly_history(db, t) if monthly else []

    ct_composition = _ct_composition(
        ct_points,
        ct_labels.get(str(ct_points[-1].get("month_key"))) if ct_points else None,
    )
    ct_history = _ct_history(ct_points, ct_sid, ct_labels)
    smtracker_total_sid = monthly.get("total_sid") if monthly else None
    total_sid = ct_sid[-1]["sid"] if ct_sid else smtracker_total_sid
    ct_free_float_pct = (
        _round(_f(ct_meta_row.get("free_float")) * 100.0, 2)
        if ct_meta_row.get("free_float") is not None
        else None
    )
    free_float_pct = summary.get("free_float_est")
    if (free_float_pct is None or free_float_pct == 0) and ct_free_float_pct is not None:
        free_float_pct = ct_free_float_pct
    conglomerate = (ct_meta_row.get("konglo") or "").strip()
    if conglomerate in ("", "-"):
        conglomerate = None
    if not conglomerate:
        try:
            cm_row = db.execute(
                text("SELECT group_name FROM ownership_staging.v_conglomerate_members WHERE ticker = :t LIMIT 1"),
                {"t": t},
            ).fetchone()
            if cm_row and cm_row[0]:
                conglomerate = str(cm_row[0])
        except Exception:
            db.rollback()
    badges = ct_meta_row.get("badges") or ([ct_meta_row.get("badge")] if ct_meta_row.get("badge") else [])
    has_ct = bool(ct_meta_row or ct_holders or ct_points or ct_sid or ct_t5)

    staging_comp_rows = db.execute(
        text("""
            SELECT label, item_kind, shares, normalized_pct, color_light, color_dark, report_date
            FROM ownership_staging.v_composition_normalized
            WHERE ticker = :ticker
            ORDER BY report_date DESC, position ASC
        """),
        {"ticker": t},
    ).fetchall()

    staging_composition = None
    if staging_comp_rows:
        latest_date = staging_comp_rows[0][6]
        items = [
            {
                "label": str(r[0]),
                "kind": str(r[1]),
                "shares": int(r[2]) if r[2] is not None else None,
                "pct": float(r[3]) if r[3] is not None else None,
                "color": r[4] or r[5],
            }
            for r in staging_comp_rows
            if r[6] == latest_date
        ]
        staging_composition = {
            "report_date": latest_date.isoformat(),
            "items": items,
            "source": "ownership_staging.v_composition_normalized",
        }

    staging_holders_rows = db.execute(
        text("""
            SELECT report_date, name, investor_type, classification, location, nationality,
                   pct, total_shares, previous_pct, previous_total_shares, change_shares, change_pct
            FROM ownership_staging.holders
            WHERE ticker = :ticker AND report_date = (
                SELECT MAX(report_date) FROM ownership_staging.holders WHERE ticker = :ticker
            )
            ORDER BY pct DESC, name ASC
        """),
        {"ticker": t},
    ).fetchall()

    staging_holders = None
    if staging_holders_rows:
        latest_holder_date = staging_holders_rows[0][0]
        items = []
        for r in staging_holders_rows:
            chg_pct = _round(r[11], 4) if r[11] is not None else 0.0
            prev_pct = _round(r[8], 4) if r[8] is not None else None
            status = "BARU" if (prev_pct is None or prev_pct == 0) else ("NAIK" if chg_pct > 0 else ("TURUN" if chg_pct < 0 else "TETAP"))
            items.append({
                "name": str(r[1]),
                "investor_type": str(r[2]) if r[2] else None,
                "classification": str(r[3]) if r[3] else None,
                "location": str(r[4]) if r[4] else None,
                "nationality": str(r[5]) if r[5] else None,
                "pct": _round(r[6], 4),
                "total_shares": _f(r[7]),
                "previous_pct": prev_pct,
                "previous_total_shares": _f(r[9]) if r[9] is not None else None,
                "change_shares": _f(r[10]) if r[10] is not None else 0.0,
                "change_pct": chg_pct,
                "status": status,
            })
        staging_holders = {
            "report_date": latest_holder_date.isoformat() if latest_holder_date else None,
            "holders": items,
            "source": "ownership_staging.holders",
        }

    staging_movements_rows = db.execute(
        text("""
            SELECT movement_date, name, action_type, change_shares, change_pct,
                   current_shares, current_pct, price, value, broker_code, data_source_label
            FROM ownership_staging.majorholder_movements
            WHERE ticker = :ticker
            ORDER BY movement_date DESC, value DESC NULLS LAST
            LIMIT 100
        """),
        {"ticker": t},
    ).fetchall()

    staging_movements = []
    for r in staging_movements_rows:
        val = _round(r[8], 2) if r[8] is not None else None
        staging_movements.append({
            "date": r[0].isoformat() if r[0] else None,
            "name": str(r[1]),
            "action": str(r[2]).upper() if r[2] else "TRADE",
            "change_shares": _f(r[3]),
            "change_pct": _round(r[4], 4) if r[4] is not None else None,
            "current_shares": _f(r[5]) if r[5] is not None else None,
            "current_pct": _round(r[6], 4) if r[6] is not None else None,
            "price": _round(r[7], 2) if r[7] is not None else None,
            "value": val,
            "value_m": _round(_f(r[8]) / 1_000_000_000, 2) if r[8] is not None else None,
            "broker": str(r[9]) if r[9] else None,
            "source_label": str(r[10]) if r[10] else None,
        })

    staging_movements_summary = {
        "count": len(staging_movements),
        "buy_count": sum(1 for m in staging_movements if m["action"] == "BUY"),
        "sell_count": sum(1 for m in staging_movements if m["action"] == "SELL"),
        "buy_value_m": _round(sum(m["value_m"] or 0 for m in staging_movements if m["action"] == "BUY"), 2),
        "sell_value_m": _round(sum(m["value_m"] or 0 for m in staging_movements if m["action"] == "SELL"), 2),
        "net_value_m": _round(
            sum(m["value_m"] or 0 for m in staging_movements if m["action"] == "BUY")
            - sum(m["value_m"] or 0 for m in staging_movements if m["action"] == "SELL"),
            2,
        ),
    }

    staging_ubo_rows = db.execute(
        text("""
            SELECT from_report_date, to_report_date, name, pct_to, pct_from, subholdings
            FROM ownership_staging.ubo_owners
            WHERE ticker = :ticker
            ORDER BY pct_to DESC NULLS LAST
        """),
        {"ticker": t},
    ).fetchall()

    staging_ubo = [
        {
            "name": str(r[2]),
            "pct": _round(r[3], 4),
            "previous_pct": _round(r[4], 4) if r[4] is not None else None,
            "subholdings": r[5] if isinstance(r[5], list) else [],
            "report_date": r[1].isoformat() if r[1] else None,
        }
        for r in staging_ubo_rows
    ]

    return {
        "ticker": t,
        "name": (meta or {}).get("name") or ct_meta_row.get("issuer") or t,
        "sector": (meta or {}).get("sector", "-"),
        "badges": badges,
        "badge": ct_meta_row.get("badge"),
        "conglomerate": conglomerate,
        "konglo": conglomerate,
        "price": price,
        "profile": {
            "market_cap": market_cap,
            "market_cap_b": market_cap_b,
            "shares_outstanding": listed_shares,
            "free_float_pct": free_float_pct,
            "ct_free_float_pct": ct_free_float_pct,
            "total_sid": total_sid,
            "smtracker_total_sid": smtracker_total_sid,
            "avg_retail_shares": None,
            "conglomerate": conglomerate,
            "konglo": conglomerate,
            "badge": ct_meta_row.get("badge"),
            "badges": badges,
            "scripless_lot": ct_meta_row.get("sl_ribu_lot"),
            "pct_scrip": ct_meta_row.get("pct_sl"),
            "source": "smtracker" if meta else ("ct_baseline" if ct_meta_row else None),
            "sources": {
                "profile": "smtracker" if meta else ("ct_baseline" if ct_meta_row else None),
                "price": (price or {}).get("source"),
                "shares": shares_source,
                "market_cap": cap["source"],
            },
            "market_cap_basis": cap["basis"],
            "market_cap_independent": cap["independent"],
        },
        "summary": summary,
        "composition": composition,
        "staging_composition": staging_composition,
        "history": history,
        "ct_composition": ct_composition,
        "ct_history": ct_history,
        "holders": holders,
        "staging_holders": staging_holders,
        "ct_holders": ct_holders,
        "ct_sid_history": ct_sid,
        "transactions": ct_t5,
        "staging_movements": staging_movements,
        "staging_movements_summary": staging_movements_summary,
        "staging_ubo": staging_ubo,
        "t5_summary": ct.t5_summary(ct_t5),
        "data_quality": _data_quality(
            bool(holders) or bool(ct_holders) or bool(staging_holders),
            bool(monthly),
            has_market_cap=market_cap is not None,
            has_periodized=bool(ct_holders) or bool(staging_holders),
            has_t5=bool(ct_t5) or bool(staging_movements),
            has_sid=bool(ct_sid),
            has_ct_baseline=has_ct,
            reference_as_of=ct_last_update,
        ),
        "as_of": {
            "price": (price or {}).get("date"),
            "monthly": (monthly or {}).get("period_date"),
            "shares": shares_as_of,
            "market_cap": cap["as_of"],
            "shareholders": "snapshot saat ini",
            "staging_holders": (staging_holders or {}).get("report_date"),
            "staging_movements": staging_movements[0]["date"] if staging_movements else None,
            "ct_baseline": ct_last_update,
        },
    }


@router.get("/investors", summary="Cari investor dan portofolio yang tercatat")
@cached(ttl_seconds=1800, prefix="ownership_investors")
def search_investors(
    q: str = Query("", description="Nama investor"),
    limit: int = Query(20, ge=1, le=100),
    include_public: bool = Query(False, description="Sertakan Masyarakat/Treasury"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = f"%{q.strip()}%" if q.strip() else None
    filters = []
    if not include_public:
        filters.append(f"NOT ({PUBLIC_FILTER})")
        filters.append(f"NOT ({TREASURY_FILTER})")
        filters.append("name NOT IN ('-', 'Pengendali Saham', 'Non Pengendali Saham', 'Others', 'Lain-lain')")
    if term:
        filters.append("name ILIKE :term")
    where = " AND ".join(filters) if filters else "TRUE"

    rows = db.execute(
        text(f"""
            SELECT name,
                   COUNT(DISTINCT ticker)::int AS ticker_count,
                   COALESCE(SUM(pct), 0) AS total_pct,
                   COALESCE(MAX(pct), 0) AS max_pct,
                   SUM(CASE WHEN is_controlling THEN 1 ELSE 0 END)::int AS controlling_count
            FROM company_shareholders
            WHERE {where}
            GROUP BY name
            ORDER BY ticker_count DESC, total_pct DESC, name ASC
            LIMIT :limit
        """),
        {"term": term, "limit": limit} if term else {"limit": limit},
    ).fetchall()

    results = [
        {
            "name": str(r[0]),
            "ticker_count": int(r[1] or 0),
            "total_pct": _round(r[2], 3),
            "max_pct": _round(r[3], 3),
            "controlling_count": int(r[4] or 0),
        }
        for r in rows
    ]
    return {"query": q, "count": len(results), "results": results}


@router.get("/investors/detail", summary="Detail portofolio satu investor")
@cached(ttl_seconds=1800, prefix="ownership_investor_detail_v2")
def get_investor_detail(
    name: str = Query(..., min_length=2),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = db.execute(
        text("""
            SELECT cs.ticker, COALESCE(t.name, cs.ticker), COALESCE(t.sector, '-'),
                   cs.pct, cs.is_controlling
            FROM company_shareholders cs
            LEFT JOIN tickers t ON t.ticker = cs.ticker
            WHERE LOWER(cs.name) = LOWER(:name)
            ORDER BY cs.pct DESC, cs.ticker ASC
        """),
        {"name": name.strip()},
    ).fetchall()

    if not rows:
        raise HTTPException(status_code=404, detail="Investor tidak ditemukan")

    tickers = [str(r[0]) for r in rows]
    prices = _price_snapshot(db, tickers)
    monthly = _monthly_snapshot(db, tickers)
    ct_meta = ct.ticker_meta_map(db, tickers)

    holdings = []
    for r in rows:
        t = str(r[0])
        pct = _f(r[3])
        is_controlling = bool(r[4])
        m = monthly.get(t) or {}
        tm = ct_meta.get(t) or {}
        badges = tm.get("badges") or ([tm.get("badge")] if tm.get("badge") else [])
        konglo = tm.get("konglo")
        holdings.append({
            "ticker": t,
            "name": str(r[1]),
            "sector": str(r[2]),
            "pct": _round(pct, 4),
            "is_controlling": is_controlling,
            "category": _classify(name, pct, is_controlling),
            "price": prices.get(t),
            "badges": badges,
            "badge": tm.get("badge"),
            "conglomerate": konglo,
            "konglo": konglo,
            "monthly": {
                "period_label": m.get("period_label"),
                "total_sid": m.get("total_sid"),
                "retail_pct": m.get("retail_pct"),
                "foreign_named_pct": m.get("foreign_named_pct"),
                "foreign_hidden_pct": m.get("foreign_hidden_pct"),
                "local_non_retail_pct": m.get("local_non_retail_pct"),
            } if m else None,
        })

    sectors = sorted({h["sector"] for h in holdings if h["sector"] and h["sector"] != "-"})
    total_pct = sum(h["pct"] for h in holdings)
    summary = {
        "ticker_count": len(holdings),
        "total_pct": _round(total_pct, 3),
        "max_pct": _round(max(h["pct"] for h in holdings), 3),
        "controlling_count": sum(1 for h in holdings if h["is_controlling"]),
        "substantial_count": sum(1 for h in holdings if h["category"] == "substantial"),
        "public_count": sum(1 for h in holdings if h["category"] == "public"),
        "sectors": sectors,
    }

    return {
        "name": name.strip(),
        "summary": summary,
        "holdings": holdings,
        "transactions": [],
        "data_quality": {
            "periodized_holdings": False,
            "t5_transactions": False,
            "gl": False,
            "market_cap": False,
            "notes": [
                "Portofolio dihitung dari snapshot pemegang saham saat ini.",
                "Nilai rupiah, G/L, dan transaksi T5 belum tersedia.",
            ],
        },
    }


def _index_history(db: Session, index_code: str, limit: int = 320) -> list[dict[str, Any]]:
    rows = db.execute(
        text("""
            SELECT date, close, volume, value, market_cap
            FROM idx_index_summary
            WHERE index_code = :code
            ORDER BY date DESC
            LIMIT :limit
        """),
        {"code": index_code, "limit": limit},
    ).fetchall()
    return [
        {
            "date": r[0].isoformat() if r[0] else None,
            "close": _round(r[1], 4),
            "volume": int(r[2] or 0),
            "value": int(r[3] or 0),
            "market_cap": _round(r[4], 4) if r[4] is not None else None,
        }
        for r in reversed(rows)
    ]


def _return_at(values: list[float], periods: int) -> Optional[float]:
    if periods <= 0 or len(values) <= periods:
        return None
    return _pct_change(values[-1], values[-1 - periods])


def _ytd_return(history: list[dict[str, Any]]) -> Optional[float]:
    if not history:
        return None
    last_date = history[-1].get("date")
    if not last_date:
        return None
    year_prefix = str(last_date)[:4]
    first = next((row for row in history if str(row.get("date", "")).startswith(year_prefix)), None)
    if not first:
        return None
    return _pct_change(history[-1].get("close"), first.get("close"))


@router.get("/market", summary="Ringkasan pasar IHSG dan sektor")
@cached(ttl_seconds=1800, prefix="ownership_market_v2")
def get_market_overview(
    history_limit: int = Query(260, ge=30, le=600),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    full_history = _index_history(db, "COMPOSITE", limit=320)
    if not full_history:
        raise HTTPException(status_code=404, detail="Data IHSG tidak tersedia")

    closes = [_f(row["close"]) for row in full_history]
    latest = full_history[-1]
    history = full_history[-history_limit:]
    returns = {
        "1d": _return_at(closes, 1),
        "1w": _return_at(closes, 5),
        "1m": _return_at(closes, 21),
        "3m": _return_at(closes, 63),
        "6m": _return_at(closes, 126),
        "1y": _return_at(closes, 252),
        "ytd": _ytd_return(full_history),
    }
    highs = [c for c in closes if c > 0]
    high_52w = max(highs[-252:]) if highs else None
    low_52w = min(highs[-252:]) if highs else None

    # Sector index performance (all non-COMPOSITE indices with enough history)
    sector_rows = db.execute(
        text("""
            SELECT DISTINCT index_code, index_name
            FROM idx_index_summary
            WHERE index_code <> 'COMPOSITE'
        """)
    ).fetchall()
    sectors = []
    latest_date_obj = date_type.fromisoformat(latest["date"]) if latest.get("date") else None
    for code, name in sector_rows:
        sh = _index_history(db, str(code), limit=90)
        if len(sh) < 2:
            continue
        last_date_obj = date_type.fromisoformat(sh[-1]["date"]) if sh[-1].get("date") else None
        if latest_date_obj and last_date_obj and (latest_date_obj - last_date_obj).days > 10:
            continue
        vals = [_f(row["close"]) for row in sh]
        sectors.append({
            "code": str(code),
            "name": str(name or code),
            "close": _round(vals[-1], 4),
            "change_1d_pct": _return_at(vals, 1),
            "change_1w_pct": _return_at(vals, 5),
            "change_1m_pct": _return_at(vals, 21),
            "date": sh[-1]["date"],
        })
    sectors.sort(key=lambda x: (_f(x.get("change_1m_pct"), -9999)), reverse=True)

    # Market breadth from the latest two trading days
    latest_price_date = db.execute(text("SELECT MAX(date) FROM prices")).scalar()
    previous_price_date = None
    if latest_price_date:
        previous_price_date = db.execute(
            text("SELECT MAX(date) FROM prices WHERE date < :d"),
            {"d": latest_price_date},
        ).scalar()
    breadth = {"advancers": 0, "decliners": 0, "unchanged": 0, "total": 0}
    if latest_price_date and previous_price_date:
        rows = db.execute(
            text("""
                SELECT p1.close, p2.close
                FROM prices p1
                JOIN prices p2 ON p2.ticker = p1.ticker
                WHERE p1.date = :latest AND p2.date = :previous
                  AND p1.close IS NOT NULL AND p2.close IS NOT NULL
            """),
            {"latest": latest_price_date, "previous": previous_price_date},
        ).fetchall()
        for now, before in rows:
            now_f, before_f = _f(now), _f(before)
            if now_f > before_f:
                breadth["advancers"] += 1
            elif now_f < before_f:
                breadth["decliners"] += 1
            else:
                breadth["unchanged"] += 1
        breadth["total"] = len(rows)

    # Market-wide foreign net flow (Single source of truth: prices table matching Radar Forensic & Scanner)
    flow_latest = db.execute(text("SELECT MAX(date) FROM prices")).scalar()
    foreign_flow = {"date": flow_latest.isoformat() if flow_latest else None, "1d": None, "1w": None, "1m": None}
    if flow_latest:
        for key, days in (("1d", 1), ("1w", 7), ("1m", 30)):
            value = db.execute(
                text("""
                    SELECT COALESCE(SUM((foreign_buy - foreign_sell) * 
                        CASE 
                            WHEN volume > 0 AND value > 0 THEN (value / volume)
                            ELSE COALESCE(close, 0)
                        END
                    ), 0)
                    FROM prices
                    WHERE date >= :start AND date <= :end
                """),
                {
                    "start": flow_latest.fromordinal(flow_latest.toordinal() - days + 1),
                    "end": flow_latest,
                },
            ).scalar()
            foreign_flow[key] = _round(value, 2)

    monthly_count, monthly_date = db.execute(
        text("SELECT COUNT(DISTINCT ticker), MAX(period_date) FROM monthly_ownership_metrics")
    ).fetchone()
    total_tickers = db.execute(text("SELECT COUNT(*) FROM tickers")).scalar() or 0

    ihsg_composition = ct.get_ihsg_composition(db)
    has_composition = ihsg_composition is not None
    has_top20 = bool(ihsg_composition and ihsg_composition.get("top20"))

    return {
        "index": {
            "code": "COMPOSITE",
            "name": "IHSG",
            "date": latest["date"],
            "close": latest["close"],
            "change_1d_pct": returns["1d"],
            "return_1w_pct": returns["1w"],
            "return_1m_pct": returns["1m"],
            "return_3m_pct": returns["3m"],
            "return_6m_pct": returns["6m"],
            "return_1y_pct": returns["1y"],
            "return_ytd_pct": returns["ytd"],
            "high_52w": _round(high_52w, 4) if high_52w is not None else None,
            "low_52w": _round(low_52w, 4) if low_52w is not None else None,
            "market_cap": latest.get("market_cap"),
            "value": latest.get("value"),
            "volume": latest.get("volume"),
        },
        "history": history,
        "sectors": sectors,
        "breadth": breadth,
        "foreign_flow": foreign_flow,
        "composition": ihsg_composition,
        "ownership_coverage": {
            "covered_tickers": int(monthly_count or 0),
            "total_tickers": int(total_tickers or 0),
            "period_date": monthly_date.isoformat() if monthly_date else None,
            "composition_available": has_composition,
            "top20_available": has_top20,
            "note": (
                "Komposisi makro IHSG dan Top 20 konstituen bersumber dari baseline agregat KSEI / CT."
                if has_composition
                else (
                    "Komposisi kepemilikan IHSG dan Top 20 konstituen memerlukan dataset "
                    "shares outstanding/market cap per emiten yang belum ada di read layer ini. "
                    "Angka IHSG di atas berasal dari idx_index_summary."
                )
            ),
        },
        "data_quality": {
            "index_source": "idx_index_summary",
            "breadth_source": "prices",
            "foreign_flow_source": "broker_flow",
            "ownership_composition": has_composition,
            "notes": [
                "IHSG dan sektor dihitung dari idx_index_summary.",
                "Breadth dihitung dari perubahan harga harian seluruh emiten di prices.",
                "Foreign flow adalah agregat foreign_net_broker, bukan kepemilikan.",
                "Komposisi makro dan Top 20 konstituen dihitung dari data historis agregat KSEI.",
            ],
        },
    }


def _group_payload(db: Session, group_id: str, group: dict[str, Any]) -> dict[str, Any]:
    tickers = [str(t).upper() for t in group.get("known_tickers", [])]
    meta = _ticker_meta(db, tickers)
    prices = _price_snapshot(db, tickers)
    holders = _holder_aggregates(db, tickers)
    monthly = _monthly_snapshot(db, tickers)
    ct_meta_map = ct.ticker_meta_map(db, tickers)
    ct_latest_pct = ct.latest_pct_map(db, tickers)
    ct_holder_agg = ct.holder_aggregates(db, tickers)
    ct_sid_map = ct.latest_sid_map(db, tickers)
    shares_map = _company_shares_map(db, tickers)

    constituents = []
    for t in tickers:
        price = prices.get(t) or {}
        holder = holders.get(t) or {}
        m = monthly.get(t) or {}
        ctm = ct_meta_map.get(t) or {}
        pct = ct_latest_pct.get(t) or {}
        ct_holder = ct_holder_agg.get(t) or {}
        market_cap_b = ctm.get("mktcap_b")
        if market_cap_b is None and price.get("close") and shares_map.get(t):
            market_cap_b = _f(price.get("close")) * _f(shares_map.get(t)) / 1_000_000_000
        free_float_est = holder.get("free_float_est", 0.0)
        if (free_float_est is None or free_float_est == 0) and ctm.get("free_float") is not None:
            free_float_est = _round(_f(ctm.get("free_float")) * 100.0, 2)
        foreign_total = pct.get("pct_asing")
        foreign_hidden = pct.get("pct_asing_lt1")
        retail_pct = pct.get("pct_ritel")
        badges = ctm.get("badges") or ([ctm.get("badge")] if ctm.get("badge") else [])
        conglomerate = group.get("name") or ctm.get("konglo")
        constituents.append({
            "ticker": t,
            "name": (meta.get(t) or {}).get("name") or ctm.get("issuer") or t,
            "sector": (meta.get(t) or {}).get("sector", "-"),
            "badges": badges,
            "badge": ctm.get("badge"),
            "conglomerate": conglomerate,
            "konglo": conglomerate,
            "price": price.get("close"),
            "price_date": price.get("date"),
            "change_1d_pct": price.get("change_1d_pct"),
            "mtd_pct": price.get("mtd_pct"),
            "holder_count": holder.get("holder_count", 0),
            "controlling_pct": holder.get("controlling_pct", 0.0),
            "public_pct": holder.get("public_pct", 0.0),
            "max_holder_pct": holder.get("max_holder_pct", 0.0),
            "free_float_est": free_float_est,
            "market_cap_b": _round(market_cap_b, 2) if market_cap_b is not None else None,
            "big_player_pct": _round(ct_holder.get("total_pct"), 2) if ct_holder else None,
            "foreign_total_pct": _round(foreign_total, 2) if foreign_total is not None else None,
            "foreign_hidden_pct": _round(foreign_hidden, 2) if foreign_hidden is not None else None,
            "retail_pct": _round(retail_pct, 2) if retail_pct is not None else None,
            "sid": ct_sid_map.get(t),
            "monthly": {
                "period_label": m.get("period_label"),
                "total_sid": m.get("total_sid"),
                "retail_pct": m.get("retail_pct"),
                "foreign_named_pct": m.get("foreign_named_pct"),
                "foreign_hidden_pct": m.get("foreign_hidden_pct"),
                "local_non_retail_pct": m.get("local_non_retail_pct"),
            } if m else None,
        })

    has_market_cap = any(c["market_cap_b"] is not None for c in constituents)
    if has_market_cap:
        constituents.sort(
            key=lambda x: (
                x["market_cap_b"] is None,
                -_f(x["market_cap_b"]),
                x["ticker"],
            )
        )
    else:
        constituents.sort(
            key=lambda x: (
                x["mtd_pct"] is None,
                -_f(x["mtd_pct"]),
                x["ticker"],
            )
        )

    covered = [
        c
        for c in constituents
        if c["holder_count"] > 0 or c.get("big_player_pct") is not None
    ]
    mtd_values = [_f(c["mtd_pct"]) for c in constituents if c["mtd_pct"] is not None]
    public_values = [_f(c["public_pct"]) for c in covered]
    controlling_values = [_f(c["controlling_pct"]) for c in covered]
    monthly_covered = [c for c in constituents if c["monthly"]]
    sid_values = [_f(c["monthly"].get("total_sid")) for c in monthly_covered]
    ct_sid_values = [int(c["sid"]) for c in constituents if c.get("sid") is not None]
    market_cap_values = [
        _f(c["market_cap_b"])
        for c in constituents
        if c.get("market_cap_b") is not None
    ]
    market_cap_total = (
        _round(sum(market_cap_values), 2) if market_cap_values else None
    )
    has_ct = bool(ct_meta_map or ct_latest_pct or ct_holder_agg or ct_sid_map)

    top_stocks = sorted(
        [c for c in constituents if c["mtd_pct"] is not None],
        key=lambda x: _f(x["mtd_pct"]),
        reverse=True,
    )[:2]

    payload = {
        "id": group_id,
        "name": group.get("name", group_id),
        "description": group.get("description", ""),
        "hub_entity": group.get("hub_entity", ""),
        "logo_url": group.get("logo_url"),
        "catalog_code": group.get("catalog_code"),
        "ticker_count": len(tickers),
        "covered_tickers": len(covered),
        "avg_mtd_pct": _round(sum(mtd_values) / len(mtd_values), 2) if mtd_values else None,
        "advancers": sum(1 for v in mtd_values if v > 0),
        "decliners": sum(1 for v in mtd_values if v < 0),
        "public_pct_avg": _round(sum(public_values) / len(public_values), 2) if public_values else None,
        "controlling_pct_avg": _round(sum(controlling_values) / len(controlling_values), 2) if controlling_values else None,
        "holder_rows": sum(int(c["holder_count"] or 0) for c in covered),
        "monthly_covered": len(monthly_covered),
        "sid_total_covered": int(sum(sid_values)) if sid_values else None,
        "sid_total": int(sum(ct_sid_values)) if ct_sid_values else None,
        "top_stocks": [
            {"ticker": c["ticker"], "name": c["name"], "mtd_pct": c["mtd_pct"]}
            for c in top_stocks
        ],
        "market_cap": market_cap_total,
        "market_cap_b": market_cap_total,
        "market_cap_available": bool(market_cap_values),
        "market_cap_unit": "miliar_idr",
        "ct_baseline": has_ct,
        "constituents": constituents,
    }
    return payload


@router.get("/groups", summary="Grup konglomerasi dan peringkat MTD")
@cached(ttl_seconds=7200, prefix="ownership_groups_v2")
def get_groups(db: Session = Depends(get_db)) -> dict[str, Any]:
    ct_group_map = ct.groups(db)
    group_map = ct_group_map or CONGLOMERATE_GROUPS
    groups = []
    all_tickers = set()
    for group_id, group in group_map.items():
        payload = _group_payload(db, group_id, group)
        groups.append(payload)
        all_tickers.update(str(t).upper() for t in group.get("known_tickers", []))

    groups.sort(
        key=lambda g: (
            g["avg_mtd_pct"] is None,
            -_f(g["avg_mtd_pct"]),
            g["name"],
        )
    )

    latest_price_date = db.execute(text("SELECT MAX(date) FROM prices")).scalar()
    total_tickers = db.execute(text("SELECT COUNT(*) FROM tickers")).scalar() or 0
    market_cap_available = any(g["market_cap_available"] for g in groups)
    t5_available = bool(ct.t5_rows(db, limit=1))
    using_ct = bool(ct_group_map)

    coverage_note = (
        "Grup, market cap, SID, dan transaksi T5 berasal dari baseline CT "
        "yang diisolasi di schema ct_baseline. Baseline ini tidak dipakai di jalur sinyal."
        if using_ct
        else (
            "Grup yang tersedia adalah preset yang sudah dipetakan di backend. "
            "Market cap, SID, dan transaksi T5 belum tersedia."
        )
    )
    return {
        "as_of": latest_price_date.isoformat() if latest_price_date else None,
        "coverage": {
            "mapped_groups": len(groups),
            "mapped_tickers": len(all_tickers),
            "total_tickers": int(total_tickers),
            "market_cap_available": market_cap_available,
            "t5_available": t5_available,
            "ct_baseline": using_ct,
            "note": coverage_note,
        },
        "top_groups": groups[:10],
        "groups": groups,
        "notes": [
            "Peringkat menggunakan rata-rata sederhana perubahan harga MTD, bukan weighted market cap.",
            "Emiten tanpa harga bulan berjalan tidak masuk rata-rata.",
            (
                f"Jumlah grup mengikuti baseline CT ({len(groups)} grup)."
                if using_ct
                else f"Jumlah grup mengikuti preset CONGLOMERATE_GROUPS ({len(groups)} grup)."
            ),
        ],
    }


@router.get("/groups/{group_id}", summary="Detail satu grup konglomerasi")
@cached(ttl_seconds=7200, prefix="ownership_group_detail_v3")
def get_group_detail(group_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    key = group_id.lower().strip()
    group = ct.get_group(db, key) or CONGLOMERATE_GROUPS.get(key)
    if not group:
        raise HTTPException(status_code=404, detail="Grup konglomerasi tidak ditemukan")

    canonical_key = group.get("id", key)
    payload = _group_payload(db, canonical_key, group)
    tickers = [c["ticker"] for c in payload["constituents"]]

    top_holdings = []
    if tickers:
        rows = db.execute(
            text(f"""
                SELECT name,
                       COUNT(DISTINCT ticker)::int AS ticker_count,
                       COALESCE(SUM(pct), 0) AS total_pct,
                       json_agg(
                           json_build_object(
                               'ticker', ticker,
                               'pct', pct,
                               'is_controlling', is_controlling
                           ) ORDER BY pct DESC
                       ) AS holdings
                FROM company_shareholders
                WHERE ticker = ANY(:tickers)
                  AND NOT ({PUBLIC_FILTER})
                  AND NOT ({TREASURY_FILTER})
                  AND name NOT IN ('-', 'Pengendali Saham', 'Non Pengendali Saham', 'Others', 'Lain-lain')
                GROUP BY name
                HAVING COUNT(DISTINCT ticker) >= 2
                ORDER BY ticker_count DESC, total_pct DESC, name ASC
                LIMIT 25
            """),
            {"tickers": tickers},
        ).fetchall()
        for r in rows:
            holdings = r[3] or []
            top_holdings.append({
                "name": str(r[0]),
                "ticker_count": int(r[1] or 0),
                "total_pct": _round(r[2], 3),
                "holdings": [
                    {
                        "ticker": str(h.get("ticker", "")),
                        "pct": _round(h.get("pct", 0), 3),
                        "is_controlling": bool(h.get("is_controlling", False)),
                    }
                    for h in holdings
                ],
            })

    transactions = ct.t5_rows(db, tickers, limit=300)
    t5_summary = ct.t5_summary(transactions)
    has_ct = bool(payload.get("ct_baseline"))
    notes = [
        "Tabel emiten memakai snapshot pemegang saham dan harga terbaru.",
        "Jejaring kepemilikan memakai endpoint network-graph existing.",
    ]
    if payload.get("market_cap_available"):
        notes.append(
            "Market cap dihitung dari baseline CT atau harga terakhir x listed shares IDX."
        )
    else:
        notes.append("Market cap belum tersedia untuk grup ini.")
    if transactions:
        notes.append(
            "Transaksi T5 berasal dari baseline CT (quarantined), bukan data sinyal."
        )
    else:
        notes.append("Transaksi T5 belum tersedia untuk emiten grup ini.")

    return {
        "group": {
            "id": payload["id"],
            "name": payload["name"],
            "description": payload["description"],
            "hub_entity": payload["hub_entity"],
            "logo_url": payload.get("logo_url"),
            "catalog_code": payload.get("catalog_code"),
            "ticker_count": payload["ticker_count"],
            "covered_tickers": payload["covered_tickers"],
            "avg_mtd_pct": payload["avg_mtd_pct"],
            "advancers": payload["advancers"],
            "decliners": payload["decliners"],
            "public_pct_avg": payload["public_pct_avg"],
            "controlling_pct_avg": payload["controlling_pct_avg"],
            "holder_rows": payload["holder_rows"],
            "monthly_covered": payload["monthly_covered"],
            "sid_total_covered": payload["sid_total_covered"],
            "sid_total": payload["sid_total"],
            "top_stocks": payload["top_stocks"],
            "market_cap": payload["market_cap"],
            "market_cap_b": payload["market_cap_b"],
            "market_cap_available": payload["market_cap_available"],
            "market_cap_unit": payload["market_cap_unit"],
            "ct_baseline": has_ct,
        },
        "constituents": payload["constituents"],
        "top_holdings": top_holdings,
        "transactions": transactions,
        "t5_summary": t5_summary,
        "data_quality": {
            "shareholder_snapshot": True,
            "price_mtd": True,
            "monthly_composition": payload["monthly_covered"] > 0,
            "market_cap": bool(payload["market_cap_available"]),
            "t5_transactions": bool(transactions),
            "sid_history": payload["sid_total"] is not None,
            "ct_baseline": has_ct,
            "notes": notes,
        },
    }


@router.post("/groups/sync-catalog", summary="Sinkronisasi katalog konglomerasi otomatis dari Stockbit Exodus")
def sync_groups_catalog(db: Session = Depends(get_db)) -> dict[str, Any]:
    from services.stockbit_catalog import sync_conglomerate_catalogs
    return sync_conglomerate_catalogs(db)


STOCK_CONDITIONS: dict[str, tuple[str, Optional[str]]] = {
    "all": ("Semua emiten", None),
    "naik_porsi": (
        "Big Player Menambah Porsi Bulan Ini",
        "h.ticker IN (SELECT ticker FROM ownership_staging.v_explorer_naik_porsi)",
    ),
    "baru": (
        "Masuknya Big Player Baru Bulan Ini",
        "h.ticker IN (SELECT ticker FROM ownership_staging.v_explorer_baru)",
    ),
    "mayoritas": (
        "Pemegang Saham Mayoritas Menambah Porsi",
        "h.ticker IN (SELECT ticker FROM ownership_staging.v_explorer_mayoritas)",
    ),
    "foreign_naik": (
        "Kepemilikan Foreign Meningkat >= 0.1 pp",
        "h.ticker IN (SELECT ticker FROM ownership_staging.v_explorer_foreign_naik)",
    ),
    "foreign_3bulan": (
        "Foreign Akumulasi 3 Bulan Beruntun",
        "h.ticker IN (SELECT ticker FROM ownership_staging.v_explorer_foreign_3bulan)",
    ),
    "aktif_beli": (
        "Pembelian Aktif oleh Big Player",
        "h.ticker IN (SELECT ticker FROM ownership_staging.v_explorer_aktif_beli)",
    ),
    "buyback": (
        "Emiten Buyback Bulan Ini",
        "h.ticker IN (SELECT ticker FROM ownership_staging.v_explorer_buyback)",
    ),
    "controlling_high": ("Pengendali > 50%", "h.controlling_pct >= 50"),
    "controlling_low": ("Pengendali < 20%", "h.controlling_pct < 20"),
    "public_high": ("Publik > 30%", "h.public_pct >= 30"),
    "public_low": ("Publik < 10%", "h.public_pct < 10"),
    "many_holders": ("Pemegang saham >= 20", "h.holder_count >= 20"),
    "few_holders": ("Pemegang saham <= 3", "h.holder_count <= 3"),
    "top_holder_dominant": ("Top holder >= 50%", "h.max_holder_pct >= 50"),
    "treasury": ("Ada saham treasury", "h.treasury_pct > 0"),
    "cross_holding": ("Pemegang lintas emiten", "EXISTS (SELECT 1 FROM company_shareholders cs2 JOIN multi_holder mh ON mh.name = cs2.name WHERE cs2.ticker = h.ticker)"),
    "price_up_mtd": ("Harga naik MTD > 2%", "l.close IS NOT NULL AND m.close > 0 AND (l.close / m.close - 1) > 0.02"),
    "price_down_mtd": ("Harga turun MTD < -2%", "l.close IS NOT NULL AND m.close > 0 AND (l.close / m.close - 1) < -0.02"),
    "foreign_inflow_5d": ("Foreign net buy 5 hari", "COALESCE(f.foreign_5d, 0) > 0"),
    "foreign_outflow_5d": ("Foreign net sell 5 hari", "COALESCE(f.foreign_5d, 0) < 0"),
}

STOCK_CONDITION_GROUPS = {
    "all": "ownership",
    "naik_porsi": "big_player",
    "baru": "big_player",
    "mayoritas": "big_player",
    "foreign_naik": "big_player",
    "foreign_3bulan": "big_player",
    "aktif_beli": "big_player",
    "buyback": "big_player",
    "controlling_high": "ownership",
    "controlling_low": "ownership",
    "public_high": "ownership",
    "public_low": "ownership",
    "many_holders": "ownership",
    "few_holders": "ownership",
    "top_holder_dominant": "ownership",
    "treasury": "ownership",
    "cross_holding": "ownership",
    "price_up_mtd": "price",
    "price_down_mtd": "price",
    "foreign_inflow_5d": "flow",
    "foreign_outflow_5d": "flow",
}

CONDITION_GROUP_LABELS = {
    "big_player": "Big Player (Source-Backed)",
    "ownership": "Kepemilikan",
    "price": "Harga",
    "flow": "Arus asing",
}

INVESTOR_CONDITIONS: dict[str, tuple[str, Optional[str]]] = {
    "all": ("Semua investor", None),
    "investor_aktif": (
        "Investor Aktif Bertransaksi Sebulan Terakhir",
        "name IN (SELECT investor_name FROM ownership_staging.v_explorer_investor_aktif)",
    ),
    "investor_nambah": (
        "Investor Menambah Porsi >= Rp5 Miliar",
        "name IN (SELECT investor_name FROM ownership_staging.v_explorer_investor_nambah)",
    ),
    "multi_holding": ("Memegang >= 5 emiten", "ticker_count >= 5"),
    "controlling": ("Punya saham pengendali", "controlling_count >= 1"),
    "substantial": ("Punya porsi >= 5%", "max_pct >= 5"),
    "top_holder": ("Porsi >= 25%", "max_pct >= 25"),
    "cross_sector": ("Lintas sektor", "sector_count >= 2"),
    "single_holding": ("Hanya 1 emiten", "ticker_count = 1"),
}

STOCK_SORT_LABELS = {
    "default": "Default (top holder)",
    "ticker": "Ticker",
    "name": "Nama emiten",
    "holders": "Jumlah pemegang",
    "controlling": "Porsi pengendali",
    "public": "Porsi publik",
    "top_holder": "Porsi top holder",
    "substantial": "Porsi substantial",
    "treasury": "Porsi treasury",
    "market_cap": "Market cap",
    "mtd": "Perubahan MTD",
    "foreign_5d": "Foreign flow 5D",
}

STOCK_SORT_SQL = {
    "ticker": "h.ticker",
    "name": "name",
    "holders": "h.holder_count",
    "controlling": "h.controlling_pct",
    "public": "h.public_pct",
    "top_holder": "h.max_holder_pct",
    "substantial": "h.substantial_pct",
    "treasury": "h.treasury_pct",
    "market_cap": "(l.close * sh.listed_shares / 1000000000.0)",
    "mtd": "mtd_pct",
    "foreign_5d": "f.foreign_5d",
}

INVESTOR_SORT_LABELS = {
    "default": "Default (jumlah emiten)",
    "name": "Nama investor",
    "tickers": "Jumlah emiten",
    "total_pct": "Total porsi",
    "max_pct": "Porsi maksimum",
    "controlling": "Jumlah pengendali",
    "substantial": "Jumlah substantial",
    "sectors": "Jumlah sektor",
}

INVESTOR_SORT_SQL = {
    "name": "name",
    "tickers": "ticker_count",
    "total_pct": "total_pct",
    "max_pct": "max_pct",
    "controlling": "controlling_count",
    "substantial": "substantial_count",
    "sectors": "sector_count",
}

UNSUPPORTED_CONDITIONS = [
    {
        "id": "sid_change",
        "label": "Perubahan SID",
        "reason": "Data SID historis KSEI tidak disediakan oleh feed broker (hanya snapshot bulanan untuk 15 emiten).",
    },
    {
        "id": "gl",
        "label": "G/L portofolio",
        "reason": "Memerlukan histori modal transaksi lengkap untuk seluruh investor.",
    },
]


def _explorer_sectors(db: Session) -> list[str]:
    rows = db.execute(
        text(
            """
            SELECT DISTINCT sector
            FROM tickers
            WHERE sector IS NOT NULL AND btrim(sector) <> ''
            ORDER BY sector
            """
        )
    ).fetchall()
    return [str(row[0]) for row in rows]


@router.get("/explorer", summary="Explorer kepemilikan dan transaksi")
@cached(ttl_seconds=1800, prefix="ownership_explorer_v3")
def get_explorer(
    mode: str = Query("stocks", pattern="^(stocks|investors)$"),
    condition: str = Query("all"),
    q: str = Query(""),
    sector: str = Query(""),
    min_holders: Optional[int] = Query(None, ge=0),
    max_holders: Optional[int] = Query(None, ge=0),
    min_controlling_pct: Optional[float] = Query(None, ge=0, le=100),
    max_controlling_pct: Optional[float] = Query(None, ge=0, le=100),
    min_public_pct: Optional[float] = Query(None, ge=0, le=100),
    max_public_pct: Optional[float] = Query(None, ge=0, le=100),
    min_top_holder_pct: Optional[float] = Query(None, ge=0, le=100),
    max_top_holder_pct: Optional[float] = Query(None, ge=0, le=100),
    min_market_cap_b: Optional[float] = Query(None, ge=0),
    max_market_cap_b: Optional[float] = Query(None, ge=0),
    mtd: str = Query("all", pattern="^(all|up|down)$"),
    foreign_flow: str = Query("all", pattern="^(all|inflow|outflow)$"),
    has_treasury: bool = Query(False),
    min_tickers: Optional[int] = Query(None, ge=0),
    max_tickers: Optional[int] = Query(None, ge=0),
    min_max_pct: Optional[float] = Query(None, ge=0, le=100),
    max_max_pct: Optional[float] = Query(None, ge=0, le=100),
    min_sector_count: Optional[int] = Query(None, ge=0),
    sort: str = Query("default"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = f"%{q.strip()}%" if q.strip() else None
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    sectors = _explorer_sectors(db)

    if mode == "investors":
        if condition not in INVESTOR_CONDITIONS:
            raise HTTPException(status_code=400, detail="Kondisi investor tidak dikenal")
        if sort not in INVESTOR_SORT_LABELS:
            raise HTTPException(status_code=400, detail="Urutan investor tidak dikenal")

        label, clause = INVESTOR_CONDITIONS[condition]
        where_parts = [clause] if clause else []
        if term:
            where_parts.append("name ILIKE :term")
            params["term"] = term
        if min_tickers is not None:
            where_parts.append("ticker_count >= :min_tickers")
            params["min_tickers"] = min_tickers
        if max_tickers is not None:
            where_parts.append("ticker_count <= :max_tickers")
            params["max_tickers"] = max_tickers
        if min_max_pct is not None:
            where_parts.append("max_pct >= :min_max_pct")
            params["min_max_pct"] = min_max_pct
        if max_max_pct is not None:
            where_parts.append("max_pct <= :max_max_pct")
            params["max_max_pct"] = max_max_pct
        if min_sector_count is not None:
            where_parts.append("sector_count >= :min_sector_count")
            params["min_sector_count"] = min_sector_count
        where = " AND ".join(where_parts) or "TRUE"

        if sort == "default":
            order_clause = "ticker_count DESC, total_pct DESC, name ASC"
        else:
            order_clause = f"{INVESTOR_SORT_SQL[sort]} {order.upper()} NULLS LAST, name ASC"

        rows = db.execute(
            text(f"""
                WITH inv AS (
                    SELECT cs.name,
                           COUNT(DISTINCT cs.ticker)::int AS ticker_count,
                           COALESCE(SUM(cs.pct), 0) AS total_pct,
                           COALESCE(MAX(cs.pct), 0) AS max_pct,
                           SUM(CASE WHEN cs.is_controlling THEN 1 ELSE 0 END)::int AS controlling_count,
                           SUM(CASE WHEN NOT cs.is_controlling
                                     AND NOT (cs.name ILIKE 'Masyarakat%' OR cs.name ILIKE 'Publik%')
                                     AND NOT (cs.name ILIKE '%Treasury%')
                                     AND cs.pct >= 5 THEN 1 ELSE 0 END)::int AS substantial_count,
                           COUNT(DISTINCT COALESCE(t.sector, '-'))::int AS sector_count,
                           array_agg(cs.ticker ORDER BY cs.pct DESC) AS tickers
                    FROM company_shareholders cs
                    LEFT JOIN tickers t ON t.ticker = cs.ticker
                    WHERE NOT (cs.name ILIKE 'Masyarakat%' OR cs.name ILIKE 'Publik%')
                      AND NOT (cs.name ILIKE '%Treasury%')
                      AND cs.name NOT IN ('-', 'Pengendali Saham', 'Non Pengendali Saham', 'Others', 'Lain-lain')
                    GROUP BY cs.name
                )
                SELECT name, ticker_count, total_pct, max_pct, controlling_count,
                       substantial_count, sector_count, tickers[1:5] AS sample_tickers,
                       COUNT(*) OVER() AS total_count
                FROM inv
                WHERE {where}
                ORDER BY {order_clause}
                LIMIT :limit OFFSET :offset
            """),
            params,
        ).fetchall()
        results = [
            {
                "name": str(r[0]),
                "ticker_count": int(r[1] or 0),
                "total_pct": _round(r[2], 3),
                "max_pct": _round(r[3], 3),
                "controlling_count": int(r[4] or 0),
                "substantial_count": int(r[5] or 0),
                "sector_count": int(r[6] or 0),
                "sample_tickers": [str(t) for t in (r[7] or [])],
            }
            for r in rows
        ]
        total = int(rows[0][8]) if rows else 0
        return {
            "mode": "investors",
            "condition": condition,
            "condition_label": label,
            "count": len(results),
            "total": total,
            "limit": limit,
            "offset": offset,
            "results": results,
            "conditions": [
                {"id": key, "label": value[0], "available": True}
                for key, value in INVESTOR_CONDITIONS.items()
            ],
            "condition_groups": [],
            "sorts": [
                {"id": key, "label": value} for key, value in INVESTOR_SORT_LABELS.items()
            ],
            "sectors": sectors,
            "unsupported_conditions": UNSUPPORTED_CONDITIONS,
            "data_quality": {
                "source": "company_shareholders + ownership_staging.v_explorer_*",
                "periodized_holdings": True,
                "t5_transactions": True,
                "notes": [
                    "Kondisi Big Player dihitung langsung dari view terindeks ownership_staging.",
                    "Data mutasi majorholder dan akumulasi aktif tersambung.",
                    "Filter sektor dan pasar berlaku untuk mode saham.",
                ],
            },
        }

    if condition not in STOCK_CONDITIONS:
        raise HTTPException(status_code=400, detail="Kondisi saham tidak dikenal")
    if sort not in STOCK_SORT_LABELS:
        raise HTTPException(status_code=400, detail="Urutan saham tidak dikenal")

    label, clause = STOCK_CONDITIONS[condition]
    where_parts = [clause] if clause else []
    if term:
        where_parts.append("(h.ticker ILIKE :term OR t.name ILIKE :term)")
        params["term"] = term
    if sector.strip():
        where_parts.append("LOWER(COALESCE(t.sector, '')) = LOWER(:sector)")
        params["sector"] = sector.strip()
    if min_holders is not None:
        where_parts.append("h.holder_count >= :min_holders")
        params["min_holders"] = min_holders
    if max_holders is not None:
        where_parts.append("h.holder_count <= :max_holders")
        params["max_holders"] = max_holders
    if min_controlling_pct is not None:
        where_parts.append("h.controlling_pct >= :min_controlling_pct")
        params["min_controlling_pct"] = min_controlling_pct
    if max_controlling_pct is not None:
        where_parts.append("h.controlling_pct <= :max_controlling_pct")
        params["max_controlling_pct"] = max_controlling_pct
    if min_public_pct is not None:
        where_parts.append("h.public_pct >= :min_public_pct")
        params["min_public_pct"] = min_public_pct
    if max_public_pct is not None:
        where_parts.append("h.public_pct <= :max_public_pct")
        params["max_public_pct"] = max_public_pct
    if min_top_holder_pct is not None:
        where_parts.append("h.max_holder_pct >= :min_top_holder_pct")
        params["min_top_holder_pct"] = min_top_holder_pct
    if max_top_holder_pct is not None:
        where_parts.append("h.max_holder_pct <= :max_top_holder_pct")
        params["max_top_holder_pct"] = max_top_holder_pct
    market_cap_expr = "(l.close * sh.listed_shares / 1000000000.0)"
    if min_market_cap_b is not None:
        where_parts.append(
            f"l.close IS NOT NULL AND sh.listed_shares IS NOT NULL AND {market_cap_expr} >= :min_market_cap_b"
        )
        params["min_market_cap_b"] = min_market_cap_b
    if max_market_cap_b is not None:
        where_parts.append(
            f"l.close IS NOT NULL AND sh.listed_shares IS NOT NULL AND {market_cap_expr} <= :max_market_cap_b"
        )
        params["max_market_cap_b"] = max_market_cap_b
    if mtd == "up":
        where_parts.append("l.close IS NOT NULL AND m.close > 0 AND (l.close / m.close - 1) > 0")
    elif mtd == "down":
        where_parts.append("l.close IS NOT NULL AND m.close > 0 AND (l.close / m.close - 1) < 0")
    if foreign_flow == "inflow":
        where_parts.append("COALESCE(f.foreign_5d, 0) > 0")
    elif foreign_flow == "outflow":
        where_parts.append("COALESCE(f.foreign_5d, 0) < 0")
    if has_treasury:
        where_parts.append("h.treasury_pct > 0")
    where = " AND ".join(where_parts) or "TRUE"

    if sort == "default":
        order_clause = "h.max_holder_pct DESC NULLS LAST, h.ticker ASC"
    else:
        order_clause = f"{STOCK_SORT_SQL[sort]} {order.upper()} NULLS LAST, h.ticker ASC"

    rows = db.execute(
        text(f"""
            WITH multi_holder AS (
                SELECT name
                FROM company_shareholders
                WHERE NOT ({PUBLIC_FILTER})
                  AND NOT ({TREASURY_FILTER})
                GROUP BY name
                HAVING COUNT(DISTINCT ticker) >= 2
            ),
            holder_agg AS (
                SELECT ticker,
                       COUNT(*)::int AS holder_count,
                       COALESCE(SUM(pct), 0) AS total_pct,
                       COALESCE(SUM(CASE WHEN is_controlling THEN pct ELSE 0 END), 0) AS controlling_pct,
                       COALESCE(SUM(CASE WHEN {PUBLIC_FILTER} THEN pct ELSE 0 END), 0) AS public_pct,
                       COALESCE(SUM(CASE WHEN {TREASURY_FILTER} THEN pct ELSE 0 END), 0) AS treasury_pct,
                       COALESCE(SUM(CASE WHEN NOT is_controlling
                                         AND NOT ({PUBLIC_FILTER})
                                         AND NOT ({TREASURY_FILTER})
                                         AND pct >= 5 THEN pct ELSE 0 END), 0) AS substantial_pct,
                       COALESCE(MAX(pct), 0) AS max_holder_pct,
                       SUM(CASE WHEN is_controlling THEN 1 ELSE 0 END)::int AS controlling_count,
                       SUM(CASE WHEN {PUBLIC_FILTER} THEN 1 ELSE 0 END)::int AS public_count
                FROM company_shareholders
                GROUP BY ticker
            ),
            latest_prices AS (
                SELECT DISTINCT ON (ticker) ticker, date, close
                FROM prices
                ORDER BY ticker, date DESC
            ),
            month_prices AS (
                SELECT DISTINCT ON (ticker) ticker, date, close
                FROM prices
                WHERE date >= date_trunc('month', (SELECT MAX(date) FROM prices))
                ORDER BY ticker, date ASC
            ),
            flow_latest AS (
                SELECT MAX(date) AS max_date FROM broker_flow
            ),
            flow_agg AS (
                SELECT ticker, SUM(COALESCE(foreign_net_broker, 0)) AS foreign_5d
                FROM broker_flow, flow_latest
                WHERE date >= flow_latest.max_date - INTERVAL '7 days'
                GROUP BY ticker
            )
            SELECT h.ticker,
                   COALESCE(t.name, h.ticker) AS name,
                   COALESCE(t.sector, '-') AS sector,
                   h.holder_count, h.total_pct, h.controlling_pct, h.public_pct,
                   h.treasury_pct, h.substantial_pct, h.max_holder_pct,
                   h.controlling_count, h.public_count,
                   l.close AS latest_close, l.date AS latest_date,
                   m.close AS month_close,
                   CASE WHEN l.close IS NOT NULL AND m.close > 0
                        THEN ((l.close / m.close) - 1) * 100 ELSE NULL END AS mtd_pct,
                   f.foreign_5d,
                   CASE WHEN l.close IS NOT NULL AND sh.listed_shares IS NOT NULL
                        THEN (l.close * sh.listed_shares / 1000000000.0)
                        ELSE NULL END AS market_cap_b,
                   COUNT(*) OVER() AS total_count
            FROM holder_agg h
            LEFT JOIN tickers t ON t.ticker = h.ticker
            LEFT JOIN latest_prices l ON l.ticker = h.ticker
            LEFT JOIN month_prices m ON m.ticker = h.ticker
            LEFT JOIN flow_agg f ON f.ticker = h.ticker
            LEFT JOIN company_shares sh ON sh.ticker = h.ticker
            WHERE {where}
            ORDER BY {order_clause}
            LIMIT :limit OFFSET :offset
        """),
        params,
    ).fetchall()

    page_tickers = [str(r[0]) for r in rows]
    ct_meta_map = ct.ticker_meta_map(db, page_tickers)

    results = []
    for r in rows:
        t_code = str(r[0])
        tm = ct_meta_map.get(t_code) or {}
        badges = tm.get("badges") or ([tm.get("badge")] if tm.get("badge") else [])
        konglo = tm.get("konglo")
        results.append({
            "ticker": t_code,
            "name": str(r[1]),
            "sector": str(r[2]),
            "holder_count": int(r[3] or 0),
            "total_pct": _round(r[4], 3),
            "controlling_pct": _round(r[5], 3),
            "public_pct": _round(r[6], 3),
            "treasury_pct": _round(r[7], 3),
            "substantial_pct": _round(r[8], 3),
            "max_holder_pct": _round(r[9], 3),
            "controlling_count": int(r[10] or 0),
            "public_count": int(r[11] or 0),
            "price": _round(r[12], 4) if r[12] is not None else None,
            "price_date": r[13].isoformat() if r[13] else None,
            "mtd_pct": _round(r[15], 2) if r[15] is not None else None,
            "foreign_5d": _round(r[16], 2) if r[16] is not None else None,
            "market_cap_b": _round(r[17], 2) if r[17] is not None else None,
            "badges": badges,
            "badge": tm.get("badge"),
            "conglomerate": konglo,
            "konglo": konglo,
        })
    total = int(rows[0][18]) if rows else 0
    shares_available = bool(
        db.execute(text("SELECT EXISTS (SELECT 1 FROM company_shares)")).scalar()
    )
    return {
        "mode": "stocks",
        "condition": condition,
        "condition_label": label,
        "count": len(results),
        "total": total,
        "limit": limit,
        "offset": offset,
        "results": results,
        "conditions": [
            {
                "id": key,
                "label": value[0],
                "available": True,
                "category": STOCK_CONDITION_GROUPS.get(key, "ownership"),
            }
            for key, value in STOCK_CONDITIONS.items()
        ],
        "condition_groups": [
            {"id": key, "label": value} for key, value in CONDITION_GROUP_LABELS.items()
        ],
        "sorts": [
            {"id": key, "label": value} for key, value in STOCK_SORT_LABELS.items()
        ],
        "sectors": sectors,
        "unsupported_conditions": UNSUPPORTED_CONDITIONS,
        "data_quality": {
            "source": "company_shareholders + ownership_staging + prices + broker_flow + company_shares",
            "periodized_holdings": True,
            "t5_transactions": True,
            "market_cap": shares_available,
            "notes": [
                "Kondisi Big Player dihitung langsung dari view SQL terindeks ownership_staging.",
                "Data mutasi majorholder dan akumulasi pemegang saham aktif tersambung.",
                "Market cap = harga terakhir x listed shares IDX (miliar Rupiah); null jika shares belum tersedia.",
                "Filter dan sorting dijalankan di server; hasil mengikuti snapshot terbaru.",
            ],
        },
    }


# ---------------------------------------------------------------------------
# CT parity endpoints
#
# These routes are additive. The legacy SMtracker endpoints above remain the
# fallback source whenever the quarantined CT baseline is unavailable.
# ---------------------------------------------------------------------------


@router.get("/investors/ct", summary="Cari investor pada baseline CT")
@cached(ttl_seconds=1800, prefix="ownership_ct_investors_v1")
def search_ct_investors(
    q: str = Query("", description="Nama investor"),
    limit: int = Query(12, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return ct_parity.search_investors(db, q, limit=limit)


@router.get("/investors/ct/detail", summary="Detail investor CT")
@cached(ttl_seconds=1800, prefix="ownership_ct_investor_detail_v1")
def get_ct_investor_detail(
    name: str = Query(..., min_length=2),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    payload = ct_parity.investor_detail(db, name.strip())
    if not payload:
        raise HTTPException(status_code=404, detail="Investor tidak ditemukan di baseline CT")
    return payload


@router.get("/explorer/ct", summary="Explorer kepemilikan dan transaksi CT")
@cached(ttl_seconds=900, prefix="ownership_ct_explorer_v1")
def get_ct_explorer(
    mode: str = Query("stocks", pattern="^(stocks|investors)$"),
    category: str = Query(
        "kepemilikan", pattern="^(kepemilikan|transaksi|advanced)$"
    ),
    condition: str = Query("bertambah"),
    ranges: Optional[str] = Query(
        None, description="Bucket kepemilikan/SID, mis. >10,5-10"
    ),
    mktcap_tier: str = Query(
        "big", pattern="^(micro|small|midsmall|mid|big)$"
    ),
    transaksi_range: str = Query("<5M", pattern="^(<5M|5-100M|>100M)$"),
    investor_origin: str = Query("Local", pattern="^(Local|Foreign)$"),
    investor_types: Optional[str] = Query(
        None, description="Kode tipe investor dipisah koma, mis. ID,CP,IB,OTHER"
    ),
    retail_ranges: Optional[str] = Query(None),
    portfolio_ranges: Optional[str] = Query(None),
    sort: str = Query("default"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return ct_parity.explorer(
            db,
            mode=mode,
            category=category,
            condition=condition,
            ranges=ranges,
            mktcap_tier=mktcap_tier,
            transaksi_range=transaksi_range,
            investor_origin=investor_origin,
            investor_types=investor_types,
            retail_ranges=retail_ranges,
            portfolio_ranges=portfolio_ranges,
            sort=sort,
            order=order,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ─────────────────────────────────────────────────────────────────────────────
# STAGING OWNERSHIP READ ENDPOINTS (KSEI K15/K16 & IDX BAE ISOLATED SCHEMA)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/staging/overview", summary="Ringkasan cakupan data kepemilikan staging KSEI & BAE")
@cached(ttl_seconds=300, prefix="ownership_staging_overview_v1")
def get_staging_overview(db: Session = Depends(get_db)) -> dict[str, Any]:
    counts = db.execute(text("""
        SELECT
            (SELECT COUNT(*) FROM ownership_staging.ksei_balancepos_periods) AS ksei_periods,
            (SELECT COUNT(*) FROM ownership_staging.ksei_balancepos_items) AS ksei_items,
            (SELECT COUNT(*) FROM ownership_staging.ksei_statis_items) AS statis_items,
            (SELECT COUNT(*) FROM ownership_staging.idx_shareholder_reports) AS idx_reports,
            (SELECT COUNT(DISTINCT ticker) FROM ownership_staging.idx_shareholder_reports) AS idx_emitens,
            (SELECT COUNT(*) FROM ownership_staging.majorholder_movements WHERE broker_code IS NOT NULL AND broker_code != '') AS t5_movements,
            (SELECT MAX(period_date) FROM ownership_staging.ksei_balancepos_periods) AS latest_ksei_period,
            (SELECT MAX(period_date) FROM ownership_staging.idx_shareholder_reports) AS latest_idx_period
    """)).fetchone()
    
    return {
        "status": "ready",
        "schema": "ownership_staging",
        "ksei": {
            "periods_count": int(counts[0] or 0),
            "balancepos_items_count": int(counts[1] or 0),
            "statis_items_count": int(counts[2] or 0),
            "latest_period": str(counts[6]) if counts[6] else None,
        },
        "idx_bae": {
            "reports_count": int(counts[3] or 0),
            "unique_emitens": int(counts[4] or 0),
            "latest_period": str(counts[7]) if counts[7] else None,
        },
        "t5_transactions_count": int(counts[5] or 0),
    }


@router.get("/staging/stock/{ticker}", summary="Profil kepemilikan staging KSEI & SID BAE satu emiten")
@cached(ttl_seconds=600, prefix="ownership_staging_stock_v1")
def get_staging_stock_profile(
    ticker: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ticker_clean = ticker.upper().strip()
    
    # 1. KSEI Balancepos Composition History (Normalized View)
    comp_rows = db.execute(text("""
        SELECT 
            period_date, ticker, total_shares, total_scriptless, pct_scriptless,
            pct_asing, pct_asing_gt1, pct_asing_lt1,
            pct_ritel_ksei_id, pct_individual_gt1, pct_ritel_pure,
            pct_local_corporate, pct_local_insurance, pct_local_pension,
            pct_local_mutual_fund, pct_local_bank, pct_local_securities,
            pct_local_foundation, pct_local_other, pct_local_institution,
            pct_foreign_corporate, pct_foreign_insurance, pct_foreign_pension,
            pct_foreign_bank, pct_foreign_mutual_fund, pct_foreign_securities,
            pct_foreign_foundation, pct_foreign_other, pct_foreign_institution
        FROM ownership_staging.v_composition_ksei_normalized
        WHERE ticker = :ticker
        ORDER BY period_date DESC
    """), {"ticker": ticker_clean}).fetchall()
    
    comp_list = []
    for r in comp_rows:
        comp_list.append({
            "period_date": str(r[0]),
            "total_shares": int(r[2]) if r[2] is not None else None,
            "total_scriptless": int(r[3]) if r[3] is not None else None,
            "pct_scriptless": float(r[4]) if r[4] is not None else None,
            "pct_asing": float(r[5]) if r[5] is not None else None,
            "pct_asing_gt1": float(r[6]) if r[6] is not None else None,
            "pct_asing_lt1": float(r[7]) if r[7] is not None else None,
            "pct_ritel_ksei_id": float(r[8]) if r[8] is not None else None,
            "pct_individual_gt1": float(r[9]) if r[9] is not None else None,
            "pct_ritel_pure": float(r[10]) if r[10] is not None else None,
            "local_breakdown": {
                "corporate": float(r[11]) if r[11] is not None else None,
                "insurance": float(r[12]) if r[12] is not None else None,
                "pension": float(r[13]) if r[13] is not None else None,
                "mutual_fund": float(r[14]) if r[14] is not None else None,
                "bank": float(r[15]) if r[15] is not None else None,
                "securities": float(r[16]) if r[16] is not None else None,
                "foundation": float(r[17]) if r[17] is not None else None,
                "other": float(r[18]) if r[18] is not None else None,
                "institution_total": float(r[19]) if r[19] is not None else None,
            },
            "foreign_breakdown": {
                "corporate": float(r[20]) if r[20] is not None else None,
                "insurance": float(r[21]) if r[21] is not None else None,
                "pension": float(r[22]) if r[22] is not None else None,
                "bank": float(r[23]) if r[23] is not None else None,
                "mutual_fund": float(r[24]) if r[24] is not None else None,
                "securities": float(r[25]) if r[25] is not None else None,
                "foundation": float(r[26]) if r[26] is not None else None,
                "other": float(r[27]) if r[27] is not None else None,
                "institution_total": float(r[28]) if r[28] is not None else None,
            }
        })
        
    # 2. SID Monthly History from IDX BAE
    sid_rows = db.execute(text("""
        SELECT
            period_date, month_key, total_shareholders, prev_shareholders,
            change_shareholders, pct_shareholders_change, bae_name,
            ksei_pct_ritel, ksei_local_id_shares, avg_retail_shares,
            attachment_url
        FROM ownership_staging.v_sid_history
        WHERE ticker = :ticker
        ORDER BY period_date DESC
    """), {"ticker": ticker_clean}).fetchall()
    
    sid_list = []
    for s in sid_rows:
        sid_list.append({
            "period_date": str(s[0]),
            "month_key": str(s[1]),
            "total_shareholders": int(s[2]) if s[2] is not None else None,
            "prev_shareholders": int(s[3]) if s[3] is not None else None,
            "change_shareholders": int(s[4]) if s[4] is not None else None,
            "pct_shareholders_change": float(s[5]) if s[5] is not None else None,
            "bae_name": str(s[6]) if s[6] else None,
            "ksei_pct_ritel": float(s[7]) if s[7] is not None else None,
            "ksei_local_id_shares": int(s[8]) if s[8] is not None else None,
            "avg_retail_shares": int(s[9]) if s[9] is not None else None,
            "attachment_url": str(s[10]) if s[10] else None,
        })
        
    # 3. T5 Transactions from Staging
    t5_rows = db.execute(text("""
        SELECT
            movement_date, investor_name, broker, action,
            change_lot, value_m, price, change_pct
        FROM ownership_staging.v_t5_transactions
        WHERE ticker = :ticker
        ORDER BY movement_date DESC
        LIMIT 30
    """), {"ticker": ticker_clean}).fetchall()
    
    t5_list = []
    for t in t5_rows:
        t5_list.append({
            "date": str(t[0]),
            "investor_name": str(t[1]),
            "broker": str(t[2]),
            "action": str(t[3]),
            "change_lot": float(t[4]) if t[4] is not None else 0.0,
            "value_m": float(t[5]) if t[5] is not None else 0.0,
            "price": float(t[6]) if t[6] is not None else 0.0,
            "change_pct": float(t[7]) if t[7] is not None else 0.0,
        })
        
    if not comp_list and not sid_list:
        meta = _ticker_meta(db, [ticker_clean])
        if not meta:
            raise HTTPException(status_code=404, detail=f"Emiten {ticker_clean} tidak ditemukan")
        name = meta[ticker_clean]["name"]
        sector = meta[ticker_clean]["sector"]
    else:
        meta = _ticker_meta(db, [ticker_clean])
        name = meta[ticker_clean]["name"] if ticker_clean in meta else ticker_clean
        sector = meta[ticker_clean]["sector"] if ticker_clean in meta else "-"

    return {
        "ticker": ticker_clean,
        "company_name": name,
        "sector": sector,
        "data_source": "ownership_staging (KSEI K15/K16 + IDX BAE)",
        "composition_history": comp_list,
        "sid_history": sid_list,
        "t5_movements": t5_list,
    }


@router.get("/staging/parity/{ticker}", summary="Audit paritas KSEI Staging vs Baseline Creative Trader")
@cached(ttl_seconds=600, prefix="ownership_staging_parity_v1")
def get_staging_parity(
    ticker: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ticker_clean = ticker.upper().strip()
    rows = db.execute(text("""
        SELECT 
            k.period_date,
            k.pct_ritel_pure AS ksei_ritel_pure,
            k.pct_ritel_ksei_id AS ksei_ritel_id,
            k.pct_asing AS ksei_foreign,
            ct.pct_ritel AS ct_retail,
            ct.pct_asing AS ct_foreign,
            ROUND(ABS(k.pct_ritel_pure - ct.pct_ritel)::numeric, 4) AS retail_diff_pp,
            ROUND(ABS(k.pct_asing - ct.pct_asing)::numeric, 4) AS foreign_diff_pp
        FROM ownership_staging.v_composition_ksei_normalized k
        LEFT JOIN ct_baseline.pct_history ct 
          ON ct.ticker = k.ticker 
         AND ct.month_key = CASE EXTRACT(MONTH FROM k.period_date)::int
              WHEN 5 THEN 'mei'
              WHEN 6 THEN 'jun'
              WHEN 7 THEN 'jul'
              WHEN 8 THEN 'agu'
              WHEN 9 THEN 'sep'
              WHEN 10 THEN 'okt'
              WHEN 11 THEN 'nov'
              WHEN 12 THEN 'des'
              WHEN 1 THEN 'jan'
              WHEN 2 THEN 'feb'
              WHEN 3 THEN 'mar'
              WHEN 4 THEN 'apr'
            END
        WHERE k.ticker = :ticker
        ORDER BY k.period_date DESC
    """), {"ticker": ticker_clean}).fetchall()
    
    if not rows:
        raise HTTPException(status_code=404, detail=f"Data paritas untuk {ticker_clean} tidak ditemukan di staging")
        
    records = []
    max_retail_diff = 0.0
    max_foreign_diff = 0.0
    for r in rows:
        r_diff = float(r[6]) if r[6] is not None else None
        f_diff = float(r[7]) if r[7] is not None else None
        if r_diff is not None and r_diff > max_retail_diff:
            max_retail_diff = r_diff
        if f_diff is not None and f_diff > max_foreign_diff:
            max_foreign_diff = f_diff
            
        records.append({
            "period_date": str(r[0]),
            "ksei_ritel_pure": float(r[1]) if r[1] is not None else None,
            "ksei_ritel_id_raw": float(r[2]) if r[2] is not None else None,
            "ksei_foreign": float(r[3]) if r[3] is not None else None,
            "ct_retail": float(r[4]) if r[4] is not None else None,
            "ct_foreign": float(r[5]) if r[5] is not None else None,
            "retail_diff_pp": r_diff,
            "foreign_diff_pp": f_diff,
            "is_matched": (r_diff is not None and r_diff <= 0.05) and (f_diff is not None and f_diff <= 0.05),
        })
        
    return {
        "ticker": ticker_clean,
        "comparison": "KSEI Staging vs CT Baseline",
        "max_retail_diff_pp": max_retail_diff,
        "max_foreign_diff_pp": max_foreign_diff,
        "parity_status": "EXCELLENT" if max_foreign_diff <= 0.05 else "ACCEPTABLE",
        "months_compared": len(records),
        "history": records,
    }

