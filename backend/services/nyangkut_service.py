"""Dashboard Nyangkut Service — KSEI/IDX Ownership and Underwater Retail Inference Engine.

Read-only analytics service backed by canonical ``monthly_ownership_metrics``,
``ownership_staging.v_composition_ksei_normalized``, and ``public.prices``.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

MONTH_NAMES_ID = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]

MONTH_NAMES_SHORT = [
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
]


def _f(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    return float(val)


def compute_pbi_rar_scores(
    retail_pct: float,
    retail_delta_mom: float,
    sid_change_pct: float,
    underwater_pct: float,
    estimated_nyangkut_pct: float,
) -> tuple[float, float]:
    """Compute canonical RAR & PBI scores; rallying stocks (underwater_pct >= 0) get PBI = 0.0."""
    rar_score = round(
        min(200.0, (retail_pct * 1.5) + (max(0.0, retail_delta_mom) * 12.0) + (max(0.0, sid_change_pct) * 4.0)),
        1,
    )
    if underwater_pct >= 0.0:
        return rar_score, 0.0
    pbi_score = round(
        min(
            100.0,
            (min(rar_score, 100.0) * 0.45) + (min(-underwater_pct, 60.0) * 0.90) + (estimated_nyangkut_pct * 0.15),
        ),
        1,
    )
    return rar_score, pbi_score


def get_latest_market_and_ksei_dates(db: Session) -> tuple[date, date, str, str, str]:
    """Menentukan tanggal harga pasar terkini dan cut-off snapshot KSEI bulanan terbaru."""
    latest_price_date = db.execute(text("SELECT MAX(date) FROM prices WHERE close > 0 AND volume > 0")).scalar()
    if not latest_price_date:
        latest_price_date = date.today()
    elif hasattr(latest_price_date, "date"):
        latest_price_date = latest_price_date.date()

    latest_ksei_db = db.execute(text("SELECT MAX(period_date) FROM monthly_ownership_metrics")).scalar()
    if latest_ksei_db is not None:
        ksei_snapshot_date = latest_ksei_db.date() if hasattr(latest_ksei_db, "date") else latest_ksei_db
    else:
        first_of_this_month = date(latest_price_date.year, latest_price_date.month, 1)
        ksei_snapshot_date = first_of_this_month - timedelta(days=1)

    ksei_label = f"{ksei_snapshot_date.day} {MONTH_NAMES_ID[ksei_snapshot_date.month - 1]} {ksei_snapshot_date.year}"
    price_label = f"{latest_price_date.day} {MONTH_NAMES_ID[latest_price_date.month - 1]} {latest_price_date.year}"
    update_lag_label = f"Data Resmi KSEI/BAE per {ksei_label} • Harga Pasar {price_label}"

    return latest_price_date, ksei_snapshot_date, ksei_label, price_label, update_lag_label


def _get_ticker_name(ticker: str, db: Session) -> str:
    """Ambil nama emiten resmi dari master tickers atau ownership_staging."""
    res = db.execute(text("SELECT name FROM tickers WHERE ticker = :t"), {"t": ticker}).fetchone()
    if res and res[0]:
        return str(res[0])
    res_p = db.execute(
        text("SELECT name FROM ownership_staging.idx_company_profiles WHERE ticker = :t"),
        {"t": ticker},
    ).fetchone()
    if res_p and res_p[0]:
        return str(res_p[0])
    return f"{ticker} Tbk"


def _compute_volume_metrics(
    ticker: str, db: Session, lookback_days: int = 180
) -> tuple[float, float, list[dict[str, Any]], float, bool]:
    """Hitung VWAP resmi (prices.value/volume), distribution nodes, dan exact nyangkut ratio."""
    latest_date = db.execute(text("SELECT MAX(date) FROM prices WHERE close > 0 AND volume > 0")).scalar() or date.today()
    cutoff_date = latest_date - timedelta(days=lookback_days)

    rows = db.execute(
        text("""
            SELECT close, volume, COALESCE(NULLIF(value, 0), close * volume) AS val
            FROM prices
            WHERE ticker = :ticker AND date >= :cutoff AND volume > 0 AND close > 0
            ORDER BY date ASC
        """),
        {"ticker": ticker, "cutoff": cutoff_date},
    ).fetchall()

    if not rows:
        rows = db.execute(
            text("""
                SELECT close, volume, COALESCE(NULLIF(value, 0), close * volume) AS val
                FROM prices
                WHERE ticker = :ticker AND volume > 0 AND close > 0
                ORDER BY date DESC
                LIMIT 100
            """),
            {"ticker": ticker},
        ).fetchall()
        rows = list(reversed(rows))

    if not rows:
        return 0.0, 0.0, [{"price": 0.0, "volumePct": 100.0, "isNyangkutZone": False}], 0.0, True

    data: list[tuple[float, int, float]] = [(float(r[0]), int(r[1]), float(r[2])) for r in rows]
    current_price = round(data[-1][0], 2)
    total_volume = sum(v for _, v, _ in data)
    if total_volume <= 0:
        return current_price, current_price, [{"price": current_price, "volumePct": 100.0, "isNyangkutZone": False}], 0.0, True

    vwap = round(sum(val for _, _, val in data) / total_volume, 2)
    exact_nyangkut_pct = round(sum(v for c, v, _ in data if c > current_price) / total_volume * 100.0, 1)

    prices_list = [p for p, _, _ in data]
    min_p = min(prices_list)
    max_p = max(prices_list)
    if min_p == max_p:
        return (
            current_price,
            vwap,
            [{"price": current_price, "volumePct": 100.0, "isNyangkutZone": False}],
            exact_nyangkut_pct,
            False,
        )

    num_bins = 5
    bin_size = (max_p - min_p) / num_bins
    bin_volumes = [0] * num_bins
    bin_mid_prices = [round(min_p + (i + 0.5) * bin_size, 2) for i in range(num_bins)]
    for p, v, _ in data:
        idx = min(int((p - min_p) / bin_size), num_bins - 1)
        bin_volumes[idx] += v

    nodes = []
    for i in reversed(range(num_bins)):
        pct = round((bin_volumes[i] / total_volume) * 100.0, 1)
        price_lvl = bin_mid_prices[i]
        nodes.append({
            "price": price_lvl,
            "volumePct": pct,
            "isNyangkutZone": price_lvl > current_price,
        })

    return current_price, vwap, nodes, exact_nyangkut_pct, False


def compute_volume_nodes_and_vwap(
    ticker: str, db: Session, lookback_days: int = 180
) -> tuple[float, float, list[dict[str, Any]]]:
    """Hitung Volume by Price distribution nodes dan VWAP akumulasi dari table `prices`."""
    current_price, vwap, nodes, _, _ = _compute_volume_metrics(ticker, db, lookback_days=lookback_days)
    return current_price, vwap, nodes


def _build_overview_and_trends(
    ticker: str,
    current_price: float,
    mom_history: list[Any],
    total_sid: int,
    retail_pct: float,
    foreign_named_pct: float,
    foreign_hidden_pct: float,
    db: Session,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Susun overviewStats dan 4 trendCards dari data resmi KSEI/IDX DB (tanpa data sintetis)."""
    conglo_rows = db.execute(
        text("""
            SELECT STRING_AGG(DISTINCT group_name, ' / ' ORDER BY group_name)
            FROM ownership_staging.v_conglomerate_members
            WHERE ticker = :t
        """),
        {"t": ticker},
    ).scalar()
    if not conglo_rows:
        conglo_rows = db.execute(
            text("SELECT conglomerate_group FROM master_emiten WHERE ticker = :t"),
            {"t": ticker},
        ).scalar()
    konglo_str = str(conglo_rows) if conglo_rows else "-"

    ksei_meta = db.execute(
        text("""
            SELECT total_shares, total_scriptless, pct_scriptless
            FROM ownership_staging.v_composition_ksei_normalized
            WHERE ticker = :t
            ORDER BY period_date DESC
            LIMIT 1
        """),
        {"t": ticker},
    ).fetchone()

    total_shares = _f(ksei_meta.total_shares) if ksei_meta else 0.0
    total_scriptless = _f(ksei_meta.total_scriptless) if ksei_meta else 0.0
    pct_scriptless = _f(ksei_meta.pct_scriptless) if ksei_meta else 0.0

    if total_shares <= 0:
        cs_shares = db.execute(
            text("SELECT listed_shares FROM company_shares WHERE ticker = :t ORDER BY as_of DESC LIMIT 1"),
            {"t": ticker},
        ).scalar()
        total_shares = _f(cs_shares)

    if total_shares > 0 and current_price > 0:
        mcap_val = (current_price * total_shares) / 1e9
        market_cap_str = f"{mcap_val:,.0f} M".replace(",", ".")
    else:
        market_cap_str = "—"

    scripless_lots = int(total_scriptless / 100.0) if total_scriptless > 0 else 0
    scripless_str = f"{scripless_lots:,.0f}".replace(",", ".") if scripless_lots > 0 else "—"
    scripless_pct_text = f"{pct_scriptless:.2f}% dari total saham" if pct_scriptless > 0 else "Data scripless tidak tersedia"

    pub_pct = db.execute(
        text("""
            SELECT COALESCE(SUM(pct), 0)
            FROM company_shareholders
            WHERE ticker = :t AND (name ILIKE 'Masyarakat%' OR name ILIKE 'Publik%')
        """),
        {"t": ticker},
    ).scalar()
    free_float_val = _f(pub_pct)
    if free_float_val <= 0:
        free_float_val = min(100.0, max(0.0, retail_pct + foreign_hidden_pct))

    if total_sid > 0 and total_scriptless > 0 and current_price > 0:
        avg_lots = int((total_scriptless * (retail_pct / 100.0) / total_sid) / 100.0)
        avg_rp = round((avg_lots * 100.0 * current_price) / 1e6, 1)
        avg_retail_str = f"{avg_lots:,} lot / Rp{avg_rp:.1f} jt".replace(",", ".")
    else:
        avg_retail_str = "—"

    overview_stats = {
        "marketCap": market_cap_str,
        "totalSahamScripless": scripless_str,
        "scriplessPctText": scripless_pct_text,
        "freeFloat": f"{free_float_val:.2f}%",
        "jumlahPemegangSaham": f"{total_sid:,} SID".replace(",", ".") if total_sid > 0 else "0 SID",
        "avgSahamRetail": avg_retail_str,
        "konglo": konglo_str,
    }

    foreign_total = round(foreign_named_pct + foreign_hidden_pct, 2)
    if mom_history:
        ft_pts = [
            {
                "month": MONTH_NAMES_SHORT[r.period_date.month - 1],
                "val": round(_f(r.foreign_named_pct) + _f(r.foreign_hidden_pct), 2),
            }
            for r in mom_history
        ]
        fh_pts = [
            {"month": MONTH_NAMES_SHORT[r.period_date.month - 1], "val": round(_f(r.foreign_hidden_pct), 2)}
            for r in mom_history
        ]
        rt_pts = [
            {"month": MONTH_NAMES_SHORT[r.period_date.month - 1], "val": round(_f(r.retail_pct), 2)}
            for r in mom_history
        ]
        sid_pts = [
            {"month": MONTH_NAMES_SHORT[r.period_date.month - 1], "val": float(int(r.total_sid or 0))}
            for r in mom_history
        ]
    else:
        ft_pts = [{"month": "Kini", "val": foreign_total}]
        fh_pts = [{"month": "Kini", "val": round(foreign_hidden_pct, 2)}]
        rt_pts = [{"month": "Kini", "val": round(retail_pct, 2)}]
        sid_pts = [{"month": "Kini", "val": float(total_sid)}]

    def _pp_change(pts: list[dict[str, Any]]) -> str:
        if len(pts) < 2:
            return "Snapshot tunggal"
        delta = pts[-1]["val"] - pts[-2]["val"]
        return f"{delta:+.2f}pp vs {pts[-2]['month']}"

    def _sid_change(pts: list[dict[str, Any]]) -> str:
        if len(pts) < 2 or pts[-2]["val"] <= 0:
            return "Snapshot tunggal"
        pct = ((pts[-1]["val"] - pts[-2]["val"]) / pts[-2]["val"]) * 100.0
        return f"{pct:+.2f}% vs {pts[-2]['month']}"

    trend_cards = [
        {
            "label": "% FOREIGN TOTAL",
            "value": f"{foreign_total:.2f}%",
            "change": _pp_change(ft_pts),
            "color": "#3b82f6",
            "points": ft_pts,
        },
        {
            "label": "% FOREIGN HIDDEN PLAYER",
            "value": f"{foreign_hidden_pct:.2f}%",
            "change": _pp_change(fh_pts),
            "color": "#f59e0b",
            "points": fh_pts,
        },
        {
            "label": "% RETAIL (PAHLAWAN BURSA)",
            "value": f"{retail_pct:.2f}%",
            "change": _pp_change(rt_pts),
            "color": "#10b981",
            "points": rt_pts,
        },
        {
            "label": "JUMLAH SID (INVESTOR)",
            "value": f"{total_sid:,}".replace(",", "."),
            "change": _sid_change(sid_pts),
            "color": "#8b5cf6",
            "points": sid_pts,
        },
    ]

    return overview_stats, trend_cards


def get_or_calculate_nyangkut_data(ticker: str, db: Session) -> dict[str, Any]:
    """Mengambil metrik Nyangkut Tracker berbasis data KSEI resmi & harga pasar aktual (READ-ONLY)."""
    ticker_upper = ticker.strip().upper()
    name = _get_ticker_name(ticker_upper, db)

    _, _, ksei_label, _, update_lag_label = get_latest_market_and_ksei_dates(db)
    current_price, vwap, volume_nodes, exact_nyangkut_pct, is_estimated = _compute_volume_metrics(ticker_upper, db)

    mom_rows = db.execute(
        text("""
            SELECT period_date, total_sid, sid_change_mom, sid_change_pct,
                   foreign_named_pct, foreign_hidden_pct, retail_pct, local_non_retail_pct
            FROM monthly_ownership_metrics
            WHERE ticker = :ticker
            ORDER BY period_date DESC
            LIMIT 6
        """),
        {"ticker": ticker_upper},
    ).fetchall()
    mom_history = list(reversed(mom_rows))
    latest_mom = mom_history[-1] if mom_history else None
    prev_mom = mom_history[-2] if len(mom_history) >= 2 else None

    if latest_mom:
        foreign_named_pct = round(_f(latest_mom.foreign_named_pct), 2)
        foreign_hidden_pct = round(_f(latest_mom.foreign_hidden_pct), 2)
        retail_pct = round(_f(latest_mom.retail_pct), 2)
        local_non_retail_pct = round(_f(latest_mom.local_non_retail_pct), 2)
        total_sid = int(latest_mom.total_sid or 0)
        sid_change_mom = int(latest_mom.sid_change_mom or 0)
        sid_change_pct = round(_f(latest_mom.sid_change_pct), 2)
        retail_delta_mom = retail_pct - round(_f(prev_mom.retail_pct), 2) if prev_mom else 0.0
    else:
        foreign_named_pct = 0.0
        foreign_hidden_pct = 0.0
        retail_pct = 0.0
        local_non_retail_pct = 0.0
        total_sid = 0
        sid_change_mom = 0
        sid_change_pct = 0.0
        retail_delta_mom = 0.0
        is_estimated = True

    ownership = [
        {
            "category": "Foreign Named",
            "pct": foreign_named_pct,
            "color": "#3b82f6",
            "desc": "Foreign Named (Institusi Asing Terdaftar)",
        },
        {
            "category": "Foreign Hidden Player",
            "pct": foreign_hidden_pct,
            "color": "#0ea5e9",
            "desc": "Foreign Hidden Player (Nominee / Custody)",
        },
        {
            "category": "Retail (Pahlawan Bursa)",
            "pct": retail_pct,
            "color": "#10b981",
            "desc": "Retail (Pahlawan Bursa Investor Ritel)",
        },
        {
            "category": "Lokal Non-Ritel",
            "pct": local_non_retail_pct,
            "color": "#475569",
            "desc": "Lokal Non-Ritel (Institusi Domestik)",
        },
    ]

    avg_accum = vwap if vwap > 0 else current_price
    underwater_pct = round(((current_price - avg_accum) / avg_accum) * 100.0, 2) if avg_accum > 0 else 0.0
    estimated_nyangkut_pct = exact_nyangkut_pct

    rar_score, pbi_score = compute_pbi_rar_scores(
        retail_pct=retail_pct,
        retail_delta_mom=retail_delta_mom,
        sid_change_pct=sid_change_pct,
        underwater_pct=underwater_pct,
        estimated_nyangkut_pct=estimated_nyangkut_pct,
    )
    is_hero_badge = bool(underwater_pct < -5.0 and (retail_delta_mom > 0.0 or sid_change_mom > 0))

    sparkline_sid = [int(r.total_sid or 0) for r in mom_history] if mom_history else [total_sid]
    if len(sparkline_sid) == 1:
        sparkline_sid = sparkline_sid * 2

    overview_stats, trend_cards = _build_overview_and_trends(
        ticker_upper,
        current_price,
        mom_history,
        total_sid,
        retail_pct,
        foreign_named_pct,
        foreign_hidden_pct,
        db,
    )

    return {
        "ticker": ticker_upper,
        "name": name,
        "currentPrice": current_price,
        "avgAccumulationPrice": avg_accum,
        "underwaterPct": underwater_pct,
        "estimatedNyangkutPct": estimated_nyangkut_pct,
        "isEstimated": is_estimated,
        "totalSid": total_sid,
        "sidChangeMoM": sid_change_mom,
        "sidChangePct": sid_change_pct,
        "rarScore": rar_score,
        "pbiScore": pbi_score,
        "isHeroBadge": is_hero_badge,
        "ownership": ownership,
        "volumeNodes": volume_nodes,
        "periodDate": ksei_label,
        "updateLagLabel": update_lag_label,
        "sparklineSid": sparkline_sid,
        "overviewStats": overview_stats,
        "trendCards": trend_cards,
    }


def get_leaderboard(db: Session, limit: int = 15) -> list[dict[str, Any]]:
    """Mengembalikan daftar Leaderboard Pahlawan Bursa berbasis metrik resmi `monthly_ownership_metrics`."""
    _, ksei_snapshot_date, _, _, _ = get_latest_market_and_ksei_dates(db)

    rows = db.execute(
        text("""
            SELECT 
                m.ticker,
                COALESCE(t.name, m.ticker) AS name,
                m.pbi_score,
                m.rar_score,
                m.underwater_pct AS price_drop_pct,
                m.sid_change_mom AS sid_growth_mom,
                m.current_price,
                m.avg_accumulation_price
            FROM monthly_ownership_metrics m
            LEFT JOIN tickers t ON m.ticker = t.ticker
            WHERE m.period_date = :ksei_date
              AND m.pbi_score > 0
              AND m.underwater_pct < 0
            ORDER BY m.pbi_score DESC, m.underwater_pct ASC
            LIMIT :limit
        """),
        {"ksei_date": ksei_snapshot_date, "limit": limit},
    ).fetchall()

    return [
        {
            "rank": rank,
            "ticker": str(r[0]),
            "name": str(r[1]),
            "pbiScore": float(r[2]) if r[2] is not None else 0.0,
            "rarScore": float(r[3]) if r[3] is not None else 0.0,
            "priceDropPct": float(r[4]) if r[4] is not None else 0.0,
            "sidGrowthMoM": int(r[5]) if r[5] is not None else 0,
            "currentPrice": float(r[6]) if r[6] is not None else 0.0,
            "avgAccumulationPrice": float(r[7]) if r[7] is not None else 0.0,
        }
        for rank, r in enumerate(rows, start=1)
    ]


def get_nyangkut_summary_stats(db: Session) -> dict[str, Any]:
    """Ringkasan statistik makro bursa terkait dinamika investor ritel & kepemilikan."""
    _, ksei_snapshot_date, ksei_label, _, _ = get_latest_market_and_ksei_dates(db)

    res = db.execute(
        text("""
            SELECT 
                COUNT(*) AS total_stocks,
                AVG(estimated_nyangkut_pct) FILTER (WHERE current_price > 0) AS avg_nyangkut_pct,
                SUM(total_sid) AS total_tracked_sid,
                COUNT(*) FILTER (WHERE is_hero_badge = TRUE) AS hero_stocks_count
            FROM monthly_ownership_metrics
            WHERE period_date = :ksei_date
        """),
        {"ksei_date": ksei_snapshot_date},
    ).fetchone()

    return {
        "periodDate": ksei_label,
        "totalStocksAnalyzed": int(res[0]) if res and res[0] else 0,
        "avgRetailNyangkutPct": round(float(res[1]), 1) if res and res[1] else 0.0,
        "totalTrackedSid": int(res[2]) if res and res[2] else 0,
        "heroStocksCount": int(res[3]) if res and res[3] else 0,
    }


def search_tickers_prediction(query: str, db: Session, limit: int = 8) -> list[dict[str, Any]]:
    """Mencari dan memprediksi emiten berdasarkan kode ticker atau nama perusahaan dengan ranking relevansi."""
    q_clean = query.strip().upper()
    if not q_clean:
        return []

    _, ksei_snapshot_date, _, _, _ = get_latest_market_and_ksei_dates(db)
    term = f"%{q_clean}%"
    rows = db.execute(
        text("""
            SELECT 
                t.ticker, 
                t.name, 
                COALESCE(t.sector, 'Saham BEI') AS sector,
                COALESCE(m.is_hero_badge, FALSE) AS is_hero_badge,
                m.underwater_pct
            FROM tickers t
            LEFT JOIN monthly_ownership_metrics m ON t.ticker = m.ticker AND m.period_date = :ksei_date
            WHERE t.ticker ILIKE :term OR t.name ILIKE :term
            ORDER BY 
                CASE 
                    WHEN t.ticker = :exact THEN 0
                    WHEN t.ticker LIKE :prefix THEN 1
                    WHEN t.name ILIKE :prefix THEN 2
                    ELSE 3 
                END,
                t.ticker ASC
            LIMIT :limit
        """),
        {
            "term": term,
            "exact": q_clean,
            "prefix": f"{q_clean}%",
            "limit": limit,
            "ksei_date": ksei_snapshot_date,
        },
    ).fetchall()

    return [
        {
            "ticker": str(r[0]),
            "name": str(r[1]),
            "sector": str(r[2]),
            "isHeroBadge": bool(r[3]),
            "underwaterPct": float(r[4]) if r[4] is not None else None,
        }
        for r in rows
    ]
