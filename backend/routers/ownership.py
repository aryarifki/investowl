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


def _data_quality(has_holders: bool, has_monthly: bool) -> dict[str, Any]:
    notes: list[str] = []
    if not has_monthly:
        notes.append(
            "Snapshot KSEI bulanan (foreign/retail/SID) belum tersedia untuk emiten ini."
        )
    if not has_holders:
        notes.append("Tabel pemegang saham belum memiliki baris untuk emiten ini.")
    notes.extend([
        "Riwayat kepemilikan per investor (periodized holdings) belum tersedia.",
        "Transaksi T5 dan G/L portofolio belum tersedia.",
        "Market cap dan jumlah saham beredar belum tersedia di read layer ini.",
    ])
    return {
        "ownership_snapshot": has_holders,
        "monthly_composition": has_monthly,
        "periodized_holdings": False,
        "t5_transactions": False,
        "market_cap": False,
        "shares_outstanding": False,
        "gl": False,
        "notes": notes,
    }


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
@cached(ttl_seconds=3600, prefix="ownership_stock")
def get_stock_ownership(ticker: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    t = ticker.upper().replace(".JK", "").strip()
    if not t:
        raise HTTPException(status_code=400, detail="Ticker tidak valid")

    meta = _ticker_meta(db, [t]).get(t)
    price = _price_snapshot(db, [t]).get(t)
    monthly = _monthly_snapshot(db, [t]).get(t)
    aggregate = _holder_aggregates(db, [t]).get(t)
    holders = _holder_rows(db, t)

    if not meta and not price and not monthly and not holders:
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

    return {
        "ticker": t,
        "name": (meta or {}).get("name", t),
        "sector": (meta or {}).get("sector", "-"),
        "price": price,
        "profile": {
            "market_cap": None,
            "shares_outstanding": None,
            "free_float_pct": summary.get("free_float_est"),
            "total_sid": monthly.get("total_sid") if monthly else None,
            "avg_retail_shares": None,
            "conglomerate": None,
        },
        "summary": summary,
        "composition": composition,
        "history": history,
        "holders": holders,
        "transactions": [],
        "data_quality": _data_quality(bool(holders), bool(monthly)),
        "as_of": {
            "price": (price or {}).get("date"),
            "monthly": (monthly or {}).get("period_date"),
            "shareholders": "snapshot saat ini",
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
@cached(ttl_seconds=1800, prefix="ownership_investor_detail")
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

    holdings = []
    for r in rows:
        t = str(r[0])
        pct = _f(r[3])
        is_controlling = bool(r[4])
        m = monthly.get(t) or {}
        holdings.append({
            "ticker": t,
            "name": str(r[1]),
            "sector": str(r[2]),
            "pct": _round(pct, 4),
            "is_controlling": is_controlling,
            "category": _classify(name, pct, is_controlling),
            "price": prices.get(t),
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
@cached(ttl_seconds=1800, prefix="ownership_market")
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

    # Market-wide foreign broker flow
    flow_latest = db.execute(text("SELECT MAX(date) FROM broker_flow")).scalar()
    foreign_flow = {"date": flow_latest.isoformat() if flow_latest else None, "1d": None, "1w": None, "1m": None}
    if flow_latest:
        for key, days in (("1d", 1), ("1w", 7), ("1m", 30)):
            value = db.execute(
                text("""
                    SELECT COALESCE(SUM(foreign_net_broker), 0)
                    FROM broker_flow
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
        "ownership_coverage": {
            "covered_tickers": int(monthly_count or 0),
            "total_tickers": int(total_tickers or 0),
            "period_date": monthly_date.isoformat() if monthly_date else None,
            "composition_available": False,
            "top20_available": False,
            "note": (
                "Komposisi kepemilikan IHSG dan Top 20 konstituen memerlukan dataset "
                "shares outstanding/market cap per emiten yang belum ada di read layer ini. "
                "Angka IHSG di atas berasal dari idx_index_summary."
            ),
        },
        "data_quality": {
            "index_source": "idx_index_summary",
            "breadth_source": "prices",
            "foreign_flow_source": "broker_flow",
            "ownership_composition": False,
            "notes": [
                "IHSG dan sektor dihitung dari idx_index_summary.",
                "Breadth dihitung dari perubahan harga harian seluruh emiten di prices.",
                "Foreign flow adalah agregat foreign_net_broker, bukan kepemilikan.",
            ],
        },
    }


def _group_payload(db: Session, group_id: str, group: dict[str, Any]) -> dict[str, Any]:
    tickers = [str(t).upper() for t in group.get("known_tickers", [])]
    meta = _ticker_meta(db, tickers)
    prices = _price_snapshot(db, tickers)
    holders = _holder_aggregates(db, tickers)
    monthly = _monthly_snapshot(db, tickers)

    constituents = []
    for t in tickers:
        price = prices.get(t) or {}
        holder = holders.get(t) or {}
        m = monthly.get(t) or {}
        constituents.append({
            "ticker": t,
            "name": (meta.get(t) or {}).get("name", t),
            "sector": (meta.get(t) or {}).get("sector", "-"),
            "price": price.get("close"),
            "price_date": price.get("date"),
            "change_1d_pct": price.get("change_1d_pct"),
            "mtd_pct": price.get("mtd_pct"),
            "holder_count": holder.get("holder_count", 0),
            "controlling_pct": holder.get("controlling_pct", 0.0),
            "public_pct": holder.get("public_pct", 0.0),
            "max_holder_pct": holder.get("max_holder_pct", 0.0),
            "free_float_est": holder.get("free_float_est", 0.0),
            "monthly": {
                "period_label": m.get("period_label"),
                "total_sid": m.get("total_sid"),
                "retail_pct": m.get("retail_pct"),
                "foreign_named_pct": m.get("foreign_named_pct"),
                "foreign_hidden_pct": m.get("foreign_hidden_pct"),
                "local_non_retail_pct": m.get("local_non_retail_pct"),
            } if m else None,
        })

    constituents.sort(
        key=lambda x: (
            x["mtd_pct"] is None,
            -_f(x["mtd_pct"]),
            x["ticker"],
        )
    )

    covered = [c for c in constituents if c["holder_count"] > 0]
    mtd_values = [_f(c["mtd_pct"]) for c in constituents if c["mtd_pct"] is not None]
    public_values = [_f(c["public_pct"]) for c in covered]
    controlling_values = [_f(c["controlling_pct"]) for c in covered]
    monthly_covered = [c for c in constituents if c["monthly"]]
    sid_values = [_f(c["monthly"].get("total_sid")) for c in monthly_covered]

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
        "top_stocks": [
            {"ticker": c["ticker"], "name": c["name"], "mtd_pct": c["mtd_pct"]}
            for c in top_stocks
        ],
        "market_cap": None,
        "constituents": constituents,
    }
    return payload


@router.get("/groups", summary="Grup konglomerasi dan peringkat MTD")
@cached(ttl_seconds=7200, prefix="ownership_groups")
def get_groups(db: Session = Depends(get_db)) -> dict[str, Any]:
    groups = []
    all_tickers = set()
    for group_id, group in CONGLOMERATE_GROUPS.items():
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

    return {
        "as_of": latest_price_date.isoformat() if latest_price_date else None,
        "coverage": {
            "mapped_groups": len(groups),
            "mapped_tickers": len(all_tickers),
            "total_tickers": int(total_tickers),
            "market_cap_available": False,
            "t5_available": False,
            "note": (
                "Grup yang tersedia adalah preset yang sudah dipetakan di backend. "
                "Market cap per emiten dan transaksi T5 belum tersedia."
            ),
        },
        "top_groups": groups[:10],
        "groups": groups,
        "notes": [
            "Peringkat menggunakan rata-rata sederhana perubahan harga MTD, bukan weighted market cap.",
            "Emiten tanpa harga bulan berjalan tidak masuk rata-rata.",
            "Jumlah grup mengikuti preset CONGLOMERATE_GROUPS yang sudah ada (12 grup).",
        ],
    }


@router.get("/groups/{group_id}", summary="Detail satu grup konglomerasi")
@cached(ttl_seconds=7200, prefix="ownership_group_detail")
def get_group_detail(group_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    key = group_id.lower().strip()
    group = CONGLOMERATE_GROUPS.get(key)
    if not group:
        raise HTTPException(status_code=404, detail="Grup konglomerasi tidak ditemukan")

    payload = _group_payload(db, key, group)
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

    return {
        "group": {
            "id": payload["id"],
            "name": payload["name"],
            "description": payload["description"],
            "hub_entity": payload["hub_entity"],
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
            "top_stocks": payload["top_stocks"],
            "market_cap": None,
        },
        "constituents": payload["constituents"],
        "top_holdings": top_holdings,
        "transactions": [],
        "data_quality": {
            "shareholder_snapshot": True,
            "price_mtd": True,
            "monthly_composition": payload["monthly_covered"] > 0,
            "market_cap": False,
            "t5_transactions": False,
            "notes": [
                "Tabel emiten memakai snapshot pemegang saham dan harga terbaru.",
                "Market cap dan transaksi T5 belum tersedia.",
                "Jejaring kepemilikan memakai endpoint network-graph existing.",
            ],
        },
    }


STOCK_CONDITIONS: dict[str, tuple[str, Optional[str]]] = {
    "all": ("Semua emiten", None),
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

INVESTOR_CONDITIONS: dict[str, tuple[str, Optional[str]]] = {
    "all": ("Semua investor", None),
    "multi_holding": ("Memegang >= 5 emiten", "ticker_count >= 5"),
    "controlling": ("Punya saham pengendali", "controlling_count >= 1"),
    "substantial": ("Punya porsi >= 5%", "max_pct >= 5"),
    "top_holder": ("Porsi >= 25%", "max_pct >= 25"),
    "cross_sector": ("Lintas sektor", "sector_count >= 2"),
    "single_holding": ("Hanya 1 emiten", "ticker_count = 1"),
}

UNSUPPORTED_CONDITIONS = [
    {"id": "delta_holding", "label": "Delta kepemilikan bulanan", "reason": "Periodized holdings belum tersedia."},
    {"id": "sid_change", "label": "Perubahan SID", "reason": "Hanya snapshot KSEI bulanan untuk 15 emiten."},
    {"id": "t5", "label": "Transaksi T5", "reason": "Tabel transaksi T5 belum tersedia."},
    {"id": "gl", "label": "G/L portofolio", "reason": "Butuh periodized holdings dan modal."},
    {"id": "market_cap", "label": "Market cap", "reason": "Shares outstanding per emiten belum tersedia."},
]


@router.get("/explorer", summary="Explorer kepemilikan dan transaksi")
@cached(ttl_seconds=1800, prefix="ownership_explorer")
def get_explorer(
    mode: str = Query("stocks", pattern="^(stocks|investors)$"),
    condition: str = Query("all"),
    q: str = Query(""),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = f"%{q.strip()}%" if q.strip() else None

    if mode == "investors":
        if condition not in INVESTOR_CONDITIONS:
            raise HTTPException(status_code=400, detail="Kondisi investor tidak dikenal")
        label, clause = INVESTOR_CONDITIONS[condition]
        where = clause or "TRUE"
        if term:
            where += " AND name ILIKE :term"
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
                       substantial_count, sector_count, tickers[1:5] AS sample_tickers
                FROM inv
                WHERE {where}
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
                "substantial_count": int(r[5] or 0),
                "sector_count": int(r[6] or 0),
                "sample_tickers": [str(t) for t in (r[7] or [])],
            }
            for r in rows
        ]
        return {
            "mode": "investors",
            "condition": condition,
            "condition_label": label,
            "count": len(results),
            "results": results,
            "conditions": [
                {"id": key, "label": value[0], "available": True}
                for key, value in INVESTOR_CONDITIONS.items()
            ],
            "unsupported_conditions": UNSUPPORTED_CONDITIONS,
            "data_quality": {
                "source": "company_shareholders",
                "periodized_holdings": False,
                "t5_transactions": False,
                "notes": [
                    "Hasil dihitung dari snapshot pemegang saham saat ini.",
                    "Delta bulanan, T5, dan G/L belum tersedia.",
                ],
            },
        }

    if condition not in STOCK_CONDITIONS:
        raise HTTPException(status_code=400, detail="Kondisi saham tidak dikenal")
    label, clause = STOCK_CONDITIONS[condition]
    where = clause or "TRUE"
    if term:
        where += " AND (h.ticker ILIKE :term OR t.name ILIKE :term)"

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
                   f.foreign_5d
            FROM holder_agg h
            LEFT JOIN tickers t ON t.ticker = h.ticker
            LEFT JOIN latest_prices l ON l.ticker = h.ticker
            LEFT JOIN month_prices m ON m.ticker = h.ticker
            LEFT JOIN flow_agg f ON f.ticker = h.ticker
            WHERE {where}
            ORDER BY h.max_holder_pct DESC, h.ticker ASC
            LIMIT :limit
        """),
        {"term": term, "limit": limit} if term else {"limit": limit},
    ).fetchall()

    results = [
        {
            "ticker": str(r[0]),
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
        }
        for r in rows
    ]
    return {
        "mode": "stocks",
        "condition": condition,
        "condition_label": label,
        "count": len(results),
        "results": results,
        "conditions": [
            {"id": key, "label": value[0], "available": True}
            for key, value in STOCK_CONDITIONS.items()
        ],
        "unsupported_conditions": UNSUPPORTED_CONDITIONS,
        "data_quality": {
            "source": "company_shareholders + prices + broker_flow",
            "periodized_holdings": False,
            "t5_transactions": False,
            "market_cap": False,
            "notes": [
                "Hasil dihitung dari snapshot pemegang saham saat ini.",
                "Delta bulanan, T5, SID history, dan G/L belum tersedia.",
                "Market cap tidak dipakai karena shares outstanding belum tersedia.",
            ],
        },
    }
