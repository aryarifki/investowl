"""Foreign Flow Deep Dive & Sector Rotation Radar Router.

Menyediakan:
1. JIT (Just-in-Time) Hybrid Analytics Engine untuk Deep Dive Saham (L1 Redis -> L2 DB -> L3 JIT Compute)
2. Radar Rotasi Sektor RRG + Foreign Exodus Radar Intelligence (Sektor Foreign Net Flow, State Machine, Savior/Culprit Brokers)
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import date, timedelta
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import redis
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings
from database import engine, get_db
from services.foreign_analytics import (
    compute_broker_heatmap,
    compute_broker_network,
    compute_foreign_hhi,
    compute_hmm_regime,
    compute_var_irf,
)

logger = logging.getLogger(__name__)

try:
    redis_client = redis.Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        db=settings.REDIS_DB,
        decode_responses=True,
    )
    redis_client.ping()
except Exception as e:
    logger.warning(f"[Cache] Redis startup connection failed: {e}. Running with Redis cache disabled.")
    redis_client = None

router = APIRouter(prefix="/api/foreign-flow", tags=["Foreign Flow Deep Dive"])

# Pemetaan nama broker asing terkemuka (sama dengan Foreign Exodus Radar)
BROKER_NAME_MAP: Dict[str, str] = {
    "ZP": "Credit Suisse",
    "AK": "Morgan Stanley",
    "BK": "Deutsche Bank",
    "KZ": "CLSA Sekuritas",
    "RX": "UBS Sekuritas",
    "TP": "JPMorgan Sekuritas",
    "YU": "CGS-CIMB Sekuritas",
    "CS": "Credit Suisse",
    "CG": "Citigroup Sekuritas",
    "ML": "Merrill Lynch / BofA",
    "MS": "Morgan Stanley",
    "DB": "Deutsche Bank",
    "CC": "Mandiri Sekuritas",
    "NI": "BNI Sekuritas",
    "OD": "BRI Danareksa",
    "PD": "Indo Premier Sekuritas",
    "YP": "Mirae Asset Sekuritas",
    "XC": "Ajaib Sekuritas",
    "SQ": "BCA Sekuritas",
    "MG": "Semesta Indovest",
    "CP": "KB Valbury Sekuritas",
    "EP": "MNC Sekuritas",
    "LG": "Trimegah Sekuritas",
    "GR": "Panin Sekuritas",
    "AZ": "Sucor Sekuritas",
    "DR": "RHB Sekuritas",
    "KI": "Ciptadana Sekuritas",
    "AI": "UOB Kay Hian",
    "AG": "Kiwoom Sekuritas",
    "XA": "Woori Korindo",
}

SECTOR_META = {
    "IDXENERGY": {
        "name": "Energi (Energy)",
        "db_sector": "Energi",
        "icon": "ph:lightning-duotone",
        "color": "amber",
    },
    "IDXBASIC": {
        "name": "Barang Baku (Basic Materials)",
        "db_sector": "Barang Baku",
        "icon": "ph:cube-duotone",
        "color": "emerald",
    },
    "IDXINDUST": {
        "name": "Perindustrian (Industrials)",
        "db_sector": "Perindustrian",
        "icon": "ph:factory-duotone",
        "color": "indigo",
    },
    "IDXNONCYC": {
        "name": "Konsumer Primer (Consumer Non-Cyclicals)",
        "db_sector": "Barang Konsumen Primer",
        "icon": "ph:shopping-cart-duotone",
        "color": "teal",
    },
    "IDXCYCLIC": {
        "name": "Konsumer Non-Primer (Consumer Cyclicals)",
        "db_sector": "Barang Konsumen Non-Primer",
        "icon": "ph:storefront-duotone",
        "color": "sky",
    },
    "IDXHEALTH": {
        "name": "Kesehatan (Healthcare)",
        "db_sector": "Kesehatan",
        "icon": "ph:first-aid-duotone",
        "color": "rose",
    },
    "IDXFINANCE": {
        "name": "Keuangan (Financials)",
        "db_sector": "Keuangan",
        "icon": "ph:bank-duotone",
        "color": "blue",
    },
    "IDXPROPERT": {
        "name": "Properti & Real Estat (Real Estate)",
        "db_sector": "Properti & Real Estat",
        "icon": "ph:buildings-duotone",
        "color": "purple",
    },
    "IDXTECHNO": {
        "name": "Teknologi (Technology)",
        "db_sector": "Teknologi",
        "icon": "ph:cpu-duotone",
        "color": "violet",
    },
    "IDXINFRA": {
        "name": "Infrastruktur (Infrastructure)",
        "db_sector": "Infrastruktur",
        "icon": "ph:broadcast-duotone",
        "color": "orange",
    },
    "IDXTRANS": {
        "name": "Transportasi & Logistik (Logistics)",
        "db_sector": "Transportasi & Logistik",
        "icon": "ph:airplane-tilt-duotone",
        "color": "cyan",
    },
}

# Fallback cadangan jika data bursa suatu hari bursa belum memiliki volume sektor
DEFAULT_FALLBACK_STOCKS: Dict[str, List[str]] = {
    "IDXENERGY": ["ADRO", "BREN", "PTBA", "MEDC", "AKRA"],
    "IDXBASIC": ["BRPT", "TPIA", "INKP", "MDKA", "ANTM"],
    "IDXINDUST": ["UNTR", "ASII", "ASGR", "MARK", "HEXA"],
    "IDXNONCYC": ["ICBP", "INDF", "UNVR", "CPIN", "AMRT"],
    "IDXCYCLIC": ["ASII", "ACES", "MAPI", "AUTO", "ERAA"],
    "IDXHEALTH": ["KLBF", "MIKA", "HEAL", "SILO", "SIDO"],
    "IDXFINANCE": ["BBCA", "BBRI", "BMRI", "BBNI", "BRIS"],
    "IDXPROPERT": ["BSDE", "CTRA", "PWON", "SMRA", "PANI"],
    "IDXTECHNO": ["GOTO", "EMTK", "DCII", "BUKA", "WIFI"],
    "IDXINFRA": ["TLKM", "JSMR", "TOWR", "TBIG", "ISAT"],
    "IDXTRANS": ["BIRD", "SMDR", "ASSA", "TMAS", "GIAA"],
}

DB_SECTOR_TO_CODE = {meta["db_sector"]: code for code, meta in SECTOR_META.items()}

# Thresholds konfigurasi Foreign Exodus Radar sektor (mencegah magic numbers)
SECTOR_RADAR_THRESHOLDS = {
    "EXODUS_1D": -250_000_000_000,      # -250 Miliar IDR (P95 outflow sektor besar)
    "EXODUS_5D": -500_000_000_000,      # -500 Miliar IDR (P90 outflow 5D)
    "HIDDEN_DIST_5D": -150_000_000_000, # -150 Miliar IDR
    "INFLOW_SURGE_1D": 80_000_000_000,  # +80 Miliar IDR
    "INFLOW_SURGE_COMBO_1D": 40_000_000_000, # +40 Miliar IDR
    "INFLOW_SURGE_COMBO_5D": 60_000_000_000, # +60 Miliar IDR
    "BOTTOMING_1D": 15_000_000_000,     # +15 Miliar IDR
    "RET_HIDDEN_DIST_5D": -0.8,
    "RET_HIDDEN_DIST_PEAK_5D": -0.5,
    "RET_BOTTOMING_20D": -3.0,
    "RET_BOTTOMING_5D": -2.0,
}


def _evaluate_sector_foreign_state(
    net_1d: float, 
    net_5d: float, 
    ret_5d: float, 
    ret_20d: float,
    macro_state: str = "NORMAL"
) -> tuple[str, str]:
    """
    Evaluasi status aksi modal asing pada sektor mengadopsi logika Foreign Exodus Radar:
    - SECTOR EXODUS: Outflow masif dengan pelemahan harga indeks.
    - HIDDEN DISTRIBUTION: Harga indeks sektor flat/naik, tapi asing membuang masif (> 150M-300M).
    - INFLOW SURGE: Akumulasi asing agresif (+40M 1D dan +60M 5D, atau +80M 1D).
    - BOTTOMING: Sektor diskon (ret_20d < -3% atau ret_5d < -2%), tapi asing mulai serok kembali.
    - NORMAL: Aliran asing stabil / moderat.
    """
    t = SECTOR_RADAR_THRESHOLDS
    if net_1d <= t["EXODUS_1D"] or (net_5d <= t["EXODUS_5D"] and net_1d < 0):
        if ret_5d >= t["RET_HIDDEN_DIST_5D"]:
            return "HIDDEN DISTRIBUTION", "Distribusi Asing Tersembunyi (Harga Ditahan)"
        else:
            return "SECTOR EXODUS", "Eksodus Modal Asing Masif (Tekanan Jual Kuat)"

    if net_5d <= t["HIDDEN_DIST_5D"] and net_1d <= 0 and ret_5d >= t["RET_HIDDEN_DIST_PEAK_5D"]:
        return "HIDDEN DISTRIBUTION", "Distribusi Asing Tersembunyi di Puncak"

    if (net_1d >= t["INFLOW_SURGE_COMBO_1D"] and net_5d >= t["INFLOW_SURGE_COMBO_5D"]) or (net_1d >= t["INFLOW_SURGE_1D"]):
        return "INFLOW SURGE", "Serbuan Akumulasi Modal Asing (Inflow Kuat)"

    # Sektor hanya boleh konfirmasi BOTTOMING jika pasar makro tidak sedang CRASH aktif, ATAU sektor memiliki net buy kuat
    if (ret_20d <= t["RET_BOTTOMING_20D"] or ret_5d <= t["RET_BOTTOMING_5D"]) and net_1d >= t["BOTTOMING_1D"]:
        if macro_state in ("CRASH", "RECOVERY_TESTING") and net_1d < t["INFLOW_SURGE_COMBO_1D"]:
            return "NORMAL", "Rebound Spekulatif Sektoral (Pasar Makro Masih Tertekan)"
        return "BOTTOMING", "Kapitulasi Selesai: Asing Mulai Serok Bawah"

    if net_1d > 0:
        return "NORMAL", "Aliran Asing Stabil (Net Buy Moderat)"
    return "NORMAL", "Aliran Asing Normal (Netral)"


# Guard untuk mencegah saturasi connection pool PostgreSQL dari background tasks
_save_semaphore = threading.BoundedSemaphore(value=3)


def _async_save_foreign_analytics(ticker: str, lookback_days: int, payload: dict[str, Any]) -> None:
    """Simpan hasil JIT ke PostgreSQL secara asynchronous dengan semaphore guard agar connection pool aman."""
    acquired = _save_semaphore.acquire(timeout=10)
    if not acquired:
        logger.warning(f"[JIT] Async save semaphore timeout for {ticker} ({lookback_days}D). Skipped to avoid pool exhaustion.")
        return

    try:
        with engine.begin() as conn:
            conn.execute(
                text("""
                    INSERT INTO analytics_foreign_flow (
                        ticker, lookback_days, latest_date, features, timeseries, models, 
                        company_name, group_name, updated_at
                    ) VALUES (
                        :ticker, :lookback_days, :latest_date, :features, :timeseries, :models, 
                        :company_name, :group_name, NOW()
                    )
                    ON CONFLICT (ticker, lookback_days) DO UPDATE SET
                        latest_date = EXCLUDED.latest_date,
                        features = EXCLUDED.features,
                        timeseries = EXCLUDED.timeseries,
                        models = EXCLUDED.models,
                        company_name = EXCLUDED.company_name,
                        group_name = EXCLUDED.group_name,
                        updated_at = NOW()
                """),
                {
                    "ticker": ticker,
                    "lookback_days": lookback_days,
                    "latest_date": payload["latest_date"],
                    "features": json.dumps(payload.get("features", {})),
                    "timeseries": json.dumps(payload.get("timeseries", {})),
                    "models": json.dumps(payload.get("models", {})),
                    "company_name": payload.get("company", {}).get("name"),
                    "group_name": payload.get("company", {}).get("group"),
                },
            )
            logger.info(f"[JIT] Async saved analytics for {ticker} ({lookback_days}D) to PostgreSQL")
    except Exception as e:
        logger.error(f"[JIT] Failed to async save analytics for {ticker}: {e}")
    finally:
        _save_semaphore.release()


# ─────────────────────────────────────────────────────────────────────────────
# 1. ROTASI SEKTOR + FOREIGN EXODUS RADAR INTELLIGENCE
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/sectors/summary", summary="Ringkasan rotasi sektor IDX, arus transaksi, dan Relative Strength vs IHSG")
def get_sector_rotation_summary(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    cache_key = "sector_rotation_summary_v3"
    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached:
                return json.loads(cached)
        except Exception as e:
            logger.warning(f"[Cache] Redis get failed for {cache_key}: {e}")

    # 1. Query Indeks Sektoral & Benchmark IHSG (dibatasi 75 hari terakhir untuk kalkulasi RRG yang cepat & presisi)
    query_idx = text("""
        SELECT date, index_code, close, value, volume, market_cap
        FROM idx_index_summary
        WHERE index_code IN (
            'COMPOSITE', 'IDXENERGY', 'IDXBASIC', 'IDXINDUST', 
            'IDXNONCYC', 'IDXCYCLIC', 'IDXHEALTH', 'IDXFINANCE', 
            'IDXPROPERT', 'IDXTECHNO', 'IDXINFRA', 'IDXTRANS'
        )
        AND date >= (SELECT MAX(date) - INTERVAL '75 days' FROM idx_index_summary)
        ORDER BY date ASC
    """)
    rows_idx = db.execute(query_idx).fetchall()
    if not rows_idx:
        raise HTTPException(status_code=404, detail="Data indeks sektoral belum tersedia di database.")

    # 2. Query Foreign Net Flow Sektoral & Top Dynamic Stocks via Single CTE (Sub-detik & Bebas Subquery Berulang)
    query_ff_and_top = text("""
        WITH latest_dates AS (
            SELECT 
                MAX(date) as max_date,
                MAX(date) - INTERVAL '7 days' as date_5d_start,
                MAX(date) - INTERVAL '30 days' as date_20d_start
            FROM broker_flow
        ),
        sector_flows AS (
            SELECT t.sector,
                   SUM(CASE WHEN bf.date = ld.max_date THEN bf.foreign_net_broker ELSE 0 END) as net_1d,
                   SUM(CASE WHEN bf.date >= ld.date_5d_start THEN bf.foreign_net_broker ELSE 0 END) as net_5d,
                   SUM(CASE WHEN bf.date >= ld.date_20d_start THEN bf.foreign_net_broker ELSE 0 END) as net_20d
            FROM broker_flow bf
            CROSS JOIN latest_dates ld
            JOIN tickers t ON bf.ticker = t.ticker
            WHERE bf.date >= ld.date_20d_start AND t.sector IS NOT NULL
            GROUP BY t.sector
        ),
        ranked_stocks AS (
            SELECT 
                t.sector,
                bf.ticker,
                bf.total_value,
                ROW_NUMBER() OVER(PARTITION BY t.sector ORDER BY bf.total_value DESC NULLS LAST) as rn
            FROM broker_flow bf
            CROSS JOIN latest_dates ld
            JOIN tickers t ON bf.ticker = t.ticker
            WHERE bf.date = ld.max_date AND t.sector IS NOT NULL AND t.is_active = true
        ),
        top_tickers_agg AS (
            SELECT sector, array_agg(ticker ORDER BY rn) as top_tickers
            FROM ranked_stocks
            WHERE rn <= 5
            GROUP BY sector
        )
        SELECT sf.sector, sf.net_1d, sf.net_5d, sf.net_20d, COALESCE(ta.top_tickers, '{}') as top_tickers
        FROM sector_flows sf
        LEFT JOIN top_tickers_agg ta ON sf.sector = ta.sector
    """)
    rows_ff = db.execute(query_ff_and_top).fetchall()
    ff_by_db_sector = {}
    top_tickers_by_db_sector = {}
    for r in rows_ff:
        sec_name = r[0]
        ff_by_db_sector[sec_name] = (float(r[1] or 0), float(r[2] or 0), float(r[3] or 0))
        top_tickers_by_db_sector[sec_name] = list(r[4]) if r[4] else []

    df = pd.DataFrame(rows_idx, columns=["date", "index_code", "close", "value", "volume", "market_cap"])
    df["close"] = df["close"].astype(float)
    df["value"] = df["value"].fillna(0).astype(float)

    pivot_close = df.pivot(index="date", columns="index_code", values="close")
    pivot_value = df.pivot(index="date", columns="index_code", values="value")

    latest_date = pivot_close.index[-1]
    prev_date = pivot_close.index[-2] if len(pivot_close) >= 2 else latest_date
    date_5d = pivot_close.index[-5] if len(pivot_close) >= 5 else pivot_close.index[0]
    date_20d = pivot_close.index[-20] if len(pivot_close) >= 20 else pivot_close.index[0]

    # Benchmark: COMPOSITE (IHSG)
    ihsg_now = float(pivot_close.loc[latest_date, "COMPOSITE"])
    ihsg_prev = float(pivot_close.loc[prev_date, "COMPOSITE"])
    ihsg_ret_1d = round(((ihsg_now / ihsg_prev) - 1) * 100, 2) if ihsg_prev else 0.0
    ihsg_val = float(pivot_value.loc[latest_date, "COMPOSITE"]) if "COMPOSITE" in pivot_value.columns else 0.0

    # 3. Ambil status makro IHSG terkini dari Foreign Exodus Radar untuk sinkronisasi menyeluruh
    macro_market_state = "NORMAL"
    try:
        from routers.forensic import get_foreign_exodus_radar
        macro_radar = get_foreign_exodus_radar(days=45, db=db)
        macro_market_state = macro_radar.get("market_state", "NORMAL")
    except Exception as e:
        logger.warning(f"[SectorRotation] Failed to get macro foreign exodus state: {e}")

    sectors_list = []
    total_sector_val = 0.0
    total_foreign_net_1d = 0.0

    for s_code, meta in SECTOR_META.items():
        if s_code not in pivot_close.columns:
            continue
        c_now = float(pivot_close.loc[latest_date, s_code])
        c_prev = float(pivot_close.loc[prev_date, s_code])
        c_5d = float(pivot_close.loc[date_5d, s_code])
        c_20d = float(pivot_close.loc[date_20d, s_code])

        ret_1d = round(((c_now / c_prev) - 1) * 100, 2) if c_prev else 0.0
        ret_5d = round(((c_now / c_5d) - 1) * 100, 2) if c_5d else 0.0
        ret_20d = round(((c_now / c_20d) - 1) * 100, 2) if c_20d else 0.0

        val_now = float(pivot_value.loc[latest_date, s_code]) if s_code in pivot_value.columns and pd.notnull(pivot_value.loc[latest_date, s_code]) else 0.0
        total_sector_val += val_now

        # ── RRG Calculation (Smoothed) ───────────────────────────────────────
        rs_raw = pivot_close[s_code] / pivot_close["COMPOSITE"]
        rs_ratio_series = (rs_raw / rs_raw.rolling(14, min_periods=3).mean()) * 100

        # Momentum tersaring (EMA/SMA 5-day velocity) agar tidak berisik melompat
        rs_mom_raw = (rs_ratio_series / rs_ratio_series.shift(5)) * 100
        rs_mom_smooth = rs_mom_raw.rolling(3, min_periods=1).mean().fillna(100.0)

        curr_rs = round(float(rs_ratio_series.iloc[-1]), 2)
        curr_mom = round(float(rs_mom_smooth.iloc[-1]), 2)

        if curr_rs >= 100.0 and curr_mom >= 100.0:
            quadrant = "Leading"
        elif curr_rs >= 100.0 and curr_mom < 100.0:
            quadrant = "Weakening"
        elif curr_rs < 100.0 and curr_mom < 100.0:
            quadrant = "Lagging"
        else:
            quadrant = "Improving"

        # ── Foreign Exodus Radar Evaluation ──────────────────────────────────
        db_sec = meta["db_sector"]
        fn_1d, fn_5d, fn_20d = ff_by_db_sector.get(db_sec, (0.0, 0.0, 0.0))
        total_foreign_net_1d += fn_1d

        f_state, f_label = _evaluate_sector_foreign_state(
            fn_1d, fn_5d, ret_5d, ret_20d, macro_state=macro_market_state
        )

        # Emiten penggerak real-time (likuiditas turnover terbesar hari bursa terkini)
        dynamic_top = top_tickers_by_db_sector.get(db_sec)
        effective_top_stocks = dynamic_top if dynamic_top and len(dynamic_top) > 0 else DEFAULT_FALLBACK_STOCKS.get(s_code, [])

        sectors_list.append({
            "code": s_code,
            "name": meta["name"],
            "db_sector": db_sec,
            "icon": meta["icon"],
            "color": meta["color"],
            "close": c_now,
            "ret_1d": ret_1d,
            "ret_5d": ret_5d,
            "ret_20d": ret_20d,
            "value": val_now,
            "value_share_pct": 0.0,
            "foreign_net_1d": fn_1d,
            "foreign_net_5d": fn_5d,
            "foreign_net_20d": fn_20d,
            "foreign_state": f_state,
            "foreign_state_label": f_label,
            "rs_ratio": curr_rs,
            "rs_momentum": curr_mom,
            "quadrant": quadrant,
            "top_stocks": effective_top_stocks,
        })

    for s in sectors_list:
        if total_sector_val > 0:
            s["value_share_pct"] = round((s["value"] / total_sector_val) * 100, 2)

    sectors_list.sort(key=lambda x: x["ret_1d"], reverse=True)

    payload = {
        "date": str(latest_date),
        "benchmark": {
            "code": "COMPOSITE",
            "name": "IHSG (Indeks Harga Saham Gabungan)",
            "close": ihsg_now,
            "ret_1d": ihsg_ret_1d,
            "value": ihsg_val,
            "market_state": macro_market_state,
        },
        "macro_market_state": macro_market_state,
        "total_sector_value": total_sector_val,
        "total_foreign_net_1d": total_foreign_net_1d,
        "sectors": sectors_list,
    }

    if redis_client:
        try:
            redis_client.setex(cache_key, 300, json.dumps(payload))
        except Exception as e:
            logger.warning(f"[Cache] Redis setex failed for {cache_key}: {e}")

    return payload


@router.get("/sectors/history", summary="Histori deret waktu harga, foreign net flow, dan broker institusi sektor")
def get_sector_history(
    response: Response,
    sector: str = Query(..., description="Kode indeks sektoral (misal: IDXENERGY)"),
    days: int = Query(30, ge=5, le=100),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    sector = sector.upper().strip()
    if sector not in SECTOR_META:
        raise HTTPException(status_code=404, detail=f"Sektor '{sector}' tidak valid atau tidak terdaftar.")

    cache_key = f"sector_history_v3:{sector}:{days}"
    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached:
                return json.loads(cached)
        except Exception as e:
            logger.warning(f"[Cache] Redis get failed for {cache_key}: {e}")

    db_sec = SECTOR_META[sector]["db_sector"]

    # 1. Query Indeks Sektor & COMPOSITE (dibatasi 150 hari terakhir agar cepat)
    query = text("""
        SELECT date, index_code, close, value
        FROM idx_index_summary
        WHERE index_code IN (:sector, 'COMPOSITE')
          AND date >= (SELECT MAX(date) - INTERVAL '150 days' FROM idx_index_summary)
        ORDER BY date ASC
    """)
    rows = db.execute(query, {"sector": sector}).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail=f"Data historis untuk sektor '{sector}' tidak ditemukan.")

    # 2. Query Foreign Net Flow Deret Waktu untuk Sektor Tersebut (150 hari terakhir)
    q_sector_flow = text("""
        SELECT bf.date, SUM(bf.foreign_net_broker) as daily_flow
        FROM broker_flow bf
        JOIN tickers t ON bf.ticker = t.ticker
        WHERE t.sector = :db_sector
          AND bf.date >= (SELECT MAX(date) - INTERVAL '150 days' FROM broker_flow)
        GROUP BY bf.date
        ORDER BY bf.date ASC
    """)
    rows_flow = db.execute(q_sector_flow, {"db_sector": db_sec}).fetchall()
    flow_map = {str(r.date): float(r.daily_flow or 0) for r in rows_flow}

    # 3. Query Top 3 Savior & Top 3 Culprit Foreign Brokers untuk Sektor Terkait (14 hari terakhir)
    q_brokers = text("""
        SELECT ba.broker_code, SUM(ba.net_value) as net_val
        FROM broker_activity ba
        JOIN tickers t ON ba.ticker = t.ticker
        WHERE t.sector = :db_sector
          AND (ba.participant_type ILIKE '%asing%' OR ba.broker_code IN ('ZP','AK','BK','RX','TP','KZ','YU','CS','CG','ML','MS','DB'))
          AND ba.date >= (SELECT MAX(date) - INTERVAL '14 days' FROM broker_activity)
        GROUP BY ba.broker_code
        ORDER BY net_val DESC
    """)
    broker_rows = db.execute(q_brokers, {"db_sector": db_sec}).fetchall()

    saviors = []
    for r in broker_rows:
        val = float(r.net_val or 0)
        if val > 0:
            b_code = str(r.broker_code).strip().upper()
            saviors.append({
                "broker_code": b_code,
                "broker_name": BROKER_NAME_MAP.get(b_code, f"Broker {b_code}"),
                "net_value": val,
            })
        if len(saviors) >= 3:
            break

    culprits = []
    for r in reversed(broker_rows):
        val = float(r.net_val or 0)
        if val < 0:
            b_code = str(r.broker_code).strip().upper()
            culprits.append({
                "broker_code": b_code,
                "broker_name": BROKER_NAME_MAP.get(b_code, f"Broker {b_code}"),
                "net_value": val,
            })
        if len(culprits) >= 3:
            break

    df = pd.DataFrame(rows, columns=["date", "index_code", "close", "value"])
    df["close"] = df["close"].astype(float)
    df["value"] = df["value"].fillna(0).astype(float)

    pivot = df.pivot(index="date", columns="index_code", values="close")
    pivot_val = df.pivot(index="date", columns="index_code", values="value")

    if sector not in pivot.columns or "COMPOSITE" not in pivot.columns:
        raise HTTPException(status_code=404, detail=f"Data indeks {sector} tidak lengkap.")

    rs_raw = pivot[sector] / pivot["COMPOSITE"]
    rs_ratio_series = (rs_raw / rs_raw.rolling(14, min_periods=3).mean()) * 100

    recent_dates = pivot.index[-days:]
    history_points = []
    running_cumulative_flow = 0.0

    for d in recent_dates:
        d_str = str(d)
        d_flow = flow_map.get(d_str, 0.0)
        running_cumulative_flow += d_flow

        history_points.append({
            "date": d_str,
            "close": round(float(pivot.loc[d, sector]), 2),
            "value": float(pivot_val.loc[d, sector]) if sector in pivot_val.columns else 0.0,
            "foreign_net": d_flow,
            "cumulative_foreign_flow": running_cumulative_flow,
            "rs_ratio": round(float(rs_ratio_series.loc[d]), 2) if d in rs_ratio_series.index else 100.0,
        })

    payload = {
        "sector": sector,
        "name": SECTOR_META[sector]["name"],
        "count": len(history_points),
        "data": history_points,
        "savior_brokers": saviors,
        "culprit_brokers": culprits,
    }

    if redis_client:
        try:
            redis_client.setex(cache_key, 300, json.dumps(payload))
        except Exception as e:
            logger.warning(f"[Cache] Redis setex failed for {cache_key}: {e}")

    return payload


# ─────────────────────────────────────────────────────────────────────────────
# 2. FOREIGN FLOW DEEP DIVE (3-TIER JIT ENGINE)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{ticker}", summary="Deep Dive Analitik Foreign Flow Emiten (3-Tier JIT Engine)")
def get_foreign_flow_analytics(
    ticker: str,
    lookback_days: int = Query(20, ge=20, le=250),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: Session = Depends(get_db),
):
    """
    Mengambil data analitik Foreign Flow (HMM, VAR, Broker Heatmap, Louvain Network).
    Tier 1: Redis In-Memory Cache (< 2 ms)
    Tier 2: PostgreSQL Pre-computed Table (< 15 ms)
    Tier 3: JIT Real-time Compute (< 250 ms) + Asynchronous DB Save (BackgroundTasks)
    """
    ticker = ticker.upper().strip()
    cache_key = f"ff_deepdive_v3:{ticker}:{lookback_days}"

    # ── Tier 1: Cek Cache Redis L1 ───────────────────────────────────────────
    if redis_client:
        try:
            cached_data = redis_client.get(cache_key)
            if cached_data:
                return json.loads(cached_data)
        except Exception as e:
            logger.warning(f"[Cache] Redis get failed for {cache_key}: {e}")

    # ── Tier 2: Ambil data dari tabel pre-computed PostgreSQL ─────────────────
    query = text("""
        SELECT ticker, lookback_days, latest_date, features, timeseries, models, 
               company_name, group_name
        FROM analytics_foreign_flow
        WHERE ticker = :ticker AND lookback_days = :lookback_days
    """)
    row = db.execute(query, {"ticker": ticker, "lookback_days": lookback_days}).fetchone()

    # Periksa apakah data DB masih segar (maksimal selisih 7 hari kalender dari data bursa terbaru)
    if row and row.timeseries and row.models:
        days_stale = None
        if row.latest_date:
            days_stale = (date.today() - row.latest_date).days

        if days_stale is not None and days_stale > 7:
            logger.warning(
                f"[JIT] Pre-computed DB data for {ticker} is stale ({days_stale}d old, latest={row.latest_date}). "
                f"Falling back to Tier 3 JIT compute."
            )
        else:
            payload = {
                "ticker": row.ticker,
                "company": {
                    "name": row.company_name or "Perusahaan Tidak Diketahui",
                    "group": row.group_name or "Independen / Belum Terpetakan",
                },
                "lookback_days": row.lookback_days,
                "latest_date": str(row.latest_date),
                "features": row.features or {},
                "timeseries": row.timeseries or {},
                "models": row.models or {},
            }
            if redis_client:
                try:
                    redis_client.setex(cache_key, 28800, json.dumps(payload))
                except Exception as e:
                    logger.warning(f"[Cache] Redis setex failed for {cache_key}: {e}")
            return payload

    # ── Tier 3: JIT Real-Time Compute Fallback (Sub-detik, Zero-404) ──────────
    logger.info(f"[JIT] Computing foreign flow analytics on-the-fly for {ticker} ({lookback_days}D)...")

    # 1. Fetch makro (broker_flow + prices)
    q_macro = text("""
        SELECT bf.date, bf.foreign_net_broker, p.close
        FROM broker_flow bf
        LEFT JOIN prices p ON bf.ticker = p.ticker AND bf.date = p.date
        WHERE bf.ticker = :ticker
        ORDER BY bf.date DESC
        LIMIT :limit
    """)
    rows_macro = db.execute(q_macro, {"ticker": ticker, "limit": max(lookback_days * 2, 60)}).fetchall()

    if len(rows_macro) < 15:
        raise HTTPException(
            status_code=404,
            detail=f"Riwayat transaksi emiten '{ticker}' belum mencukupi untuk analitik statistik (min. 15 hari bursa).",
        )

    # Potong data sesuai lookback_days dan tetapkan batas rentang tanggal
    rows_macro_sorted = list(reversed(rows_macro))[-lookback_days:]
    dates = [str(r.date) for r in rows_macro_sorted]
    foreign_net = [float(r.foreign_net_broker or 0) for r in rows_macro_sorted]
    closes = [float(r.close or 0) for r in rows_macro_sorted]
    start_date = rows_macro_sorted[0].date
    end_date = rows_macro_sorted[-1].date

    returns = [0.0]
    for i in range(1, len(closes)):
        prev = closes[i - 1]
        returns.append(float((closes[i] - prev) / prev) if prev > 0 else 0.0)

    # 2. Fetch metadata emiten
    q_meta = text("""
        SELECT t.name, m.conglomerate_group
        FROM tickers t
        LEFT JOIN master_emiten m ON t.ticker = m.ticker
        WHERE t.ticker = :ticker
    """)
    meta_row = db.execute(q_meta, {"ticker": ticker}).fetchone()
    company_name = meta_row.name if meta_row and meta_row.name else f"PT {ticker} Tbk"
    group_name = meta_row.conglomerate_group if meta_row and meta_row.conglomerate_group else "Independen / Belum Terpetakan"

    # 3. Fetch aktivitas broker asing terikat rentang tanggal tepat (Bebas LIMIT 2000 & Filter Python)
    q_micro = text("""
        SELECT date, broker_code, net_value
        FROM broker_activity
        WHERE ticker = :ticker 
          AND participant_type = 'Asing'
          AND date >= :start_date AND date <= :end_date
        ORDER BY date ASC
    """)
    rows_micro = db.execute(q_micro, {"ticker": ticker, "start_date": start_date, "end_date": end_date}).fetchall()

    micro_rows = [
        {"date": str(r.date), "broker_code": str(r.broker_code).strip(), "net_value": float(r.net_value or 0)}
        for r in rows_micro
    ]

    broker_net_totals: Dict[str, float] = {}
    for r in micro_rows:
        code = r["broker_code"]
        broker_net_totals[code] = broker_net_totals.get(code, 0.0) + r["net_value"]

    # 4. Eksekusi Komputasi Analitik
    hhi_score = compute_foreign_hhi(list(broker_net_totals.values()))
    regime_data = compute_hmm_regime(foreign_net, n_states=3)
    var_irf_data = compute_var_irf(foreign_net, returns, lags=2, horizon=10)
    heatmap_data = compute_broker_heatmap(micro_rows, top_n=15)
    network_data = compute_broker_network(micro_rows, lookback_days, min_active_ratio=0.2, corr_threshold=0.65)

    f_arr = np.array(foreign_net)
    std_val = float(np.std(f_arr))
    zscore = float((f_arr[-1] - np.mean(f_arr)) / std_val) if std_val > 0 else 0.0

    payload = {
        "ticker": ticker,
        "company": {"name": company_name, "group": group_name},
        "lookback_days": lookback_days,
        "latest_date": dates[-1],
        "features": {
            "foreign_hhi": round(hhi_score, 4),
            "foreign_zscore": round(zscore, 2),
        },
        "timeseries": {
            "dates": dates,
            "foreign_net": foreign_net,
            "close_prices": closes,
            "hmm_states": [int(x) for x in regime_data.get("states", [])],
        },
        "models": {
            "regime_probabilities": [
                [float(p) for p in row_p] for row_p in regime_data.get("probabilities", [])
            ],
            "impulse_response": var_irf_data,
            "broker_heatmap": heatmap_data,
            "broker_network": network_data,
        },
    }

    # 5. Simpan ke Redis (Cache 8 jam)
    if redis_client:
        try:
            redis_client.setex(cache_key, 28800, json.dumps(payload))
        except Exception as e:
            logger.warning(f"[Cache] Redis setex failed for {cache_key}: {e}")

    # 6. Asynchronous write ke PostgreSQL via BackgroundTasks (dengan Semaphore pool guard)
    background_tasks.add_task(_async_save_foreign_analytics, ticker, lookback_days, payload)

    return payload
