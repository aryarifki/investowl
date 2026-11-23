from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session
from datetime import date
from typing import Optional, List, Any
import json
import time
import numpy as np
import pandas as pd

from database import get_db
from idx_bandarmology import storage, analysis
from routers.bandarmology import get_dynamic_universe, _conviction_score
from core.cache import cached, cache, invalidate_cache
from core.feature_flags import get_flag
from signal_episodes import fetch_active_episodes

router = APIRouter(prefix="/api/signal", tags=["AI Signals"])

@router.post("/refresh")
def refresh_signal_cache():
    """Invalidasi seluruh cache sinyal dan confluence agar sinkron instan dengan hasil scan terbaru (P1 #33)."""
    cleared = invalidate_cache("signal:*")
    cleared += invalidate_cache("confluence_v2:*")
    cleared += invalidate_cache("confluence_raw*")
    return {"status": "ok", "cleared_keys": cleared}

def _normalize_prob(value: Any) -> Optional[float]:
    """Normalisasi ml_win_prob ke skala 0..1. None tetap None -> UI "N/A".

    NULL berarti model tidak menghasilkan probabilitas (AI nonaktif / model
    tidak termuat). Jangan diganti 0,0 — itu menampilkan "0% win" menyesatkan.
    """
    if value is None:
        return None
    prob = float(value)
    return round(prob / 100.0, 4) if prob > 1.0 else prob


@router.get("/daily")
@cached(ttl_seconds=300, prefix="signal")
def get_daily_signals(
    limit: int = 100,
    min_score: Optional[float] = Query(default=None, ge=0, le=100, description="Ambang minimum composite_score"),
    top_only: bool = Query(default=False, description="Hanya tampilkan kandidat layak (composite_score >= 65)"),
    db: Session = Depends(get_db),
):
    """Mengambil hasil scan harian algoritma kuantitatif multi-faktor (Technical, Smart Money, Sector, Wyckoff).
    
    P1 #18: Deskripsi dan filter disesuaikan agar skor rendah (misal 16) tidak diklaim
    sebagai 'Top AI Signals'. Mendukung filter `min_score` dan `top_only`.
    """
    
    # 1. Cari tanggal scan terakhir yang ada di database
    date_query = text("SELECT MAX(date) FROM analytics_daily_signals")
    latest_date = db.execute(date_query).scalar()

    if not latest_date:
        raise HTTPException(status_code=404, detail="Belum ada sinyal yang digenerate oleh scanner algoritma.")

    score_floor = 65.0 if top_only else (float(min_score) if min_score is not None else 0.0)

    # 2. Ambil saham dengan composite_score >= score_floor
    query = text("""
        SELECT a.ticker, a.date, a.ml_win_prob, a.composite_score, 
               a.technical_score, a.smart_money_score, a.sector_score, 
               a.fundamental_score, a.ml_label, a.features_snapshot, a.gate_notes
        FROM analytics_daily_signals a
        WHERE a.date = :date 
          AND a.composite_score >= :score_floor
        ORDER BY a.composite_score DESC
        LIMIT :limit
    """)
    
    rows = db.execute(query, {"date": latest_date, "score_floor": score_floor, "limit": limit}).fetchall()
    
    signals = []
    for r in rows:
        features = r.features_snapshot if isinstance(r.features_snapshot, dict) else json.loads(r.features_snapshot or "{}")
        
        prob = _normalize_prob(r.ml_win_prob)
        label = r.ml_label
        # P1 #18: Jika model AI tidak menghasilkan probabilitas nyata (NULL/N/A),
        # cegah label legacy 'WIN'/'HOLD'/'LOSS' palsu agar UI jujur.
        if prob is None and label in ("WIN", "HOLD", "LOSS"):
            label = "N/A"

        _p5 = features.get("persistence_5d")
        persistence_5d = float(_p5) if _p5 is not None else 0.5
        signals.append({
            "ticker": r.ticker,
            "date": str(r.date),
            "ml_label": label,
            "ml_win_prob": prob,
            "composite_score": float(r.composite_score) if r.composite_score is not None else 0.0,
            "scores": {
                "technical": float(r.technical_score) if r.technical_score is not None else 0.0,
                "smart_money": float(r.smart_money_score) if r.smart_money_score is not None else 0.0,
                "sector": float(r.sector_score) if r.sector_score is not None else 0.0,
                "fundamental": float(r.fundamental_score) if r.fundamental_score is not None else 0.0
            },
            "features": features,
            "wyckoff_phase": features.get("wyckoff_phase") or features.get("wp", "-"),
            "wyckoff_name": features.get("wyckoff_name", ""),
            "smart_money_notes": features.get("smart_money_notes", ""),
            "sector_notes": features.get("sector_notes", ""),
            "persistence_5d": persistence_5d,
            "rr_ratio": float(features.get("rr_ratio")) if features.get("rr_ratio") is not None else None,
            "gate_notes": r.gate_notes if r.gate_notes else ""
        })
        
    return {
        "latest_date": str(latest_date),
        "count": len(signals),
        "data": signals
    }


@router.get("/backtest/stats")
@cached(ttl_seconds=3600, prefix="signal")
def get_backtest_stats(db: Session = Depends(get_db)):
    """Mengambil ringkasan statistik performa backtest sinyal historis."""
    q = text("""
        SELECT 
            COUNT(*) as total_signals,
            COUNT(CASE WHEN status IN ('WIN', 'LOSS', 'EXPIRED') THEN 1 END) as total_closed,
            COUNT(CASE WHEN status = 'OPEN' THEN 1 END) as total_open,
            COUNT(CASE WHEN status = 'WIN' THEN 1 END) as win_count,
            COUNT(CASE WHEN status = 'LOSS' THEN 1 END) as loss_count,
            COUNT(CASE WHEN status = 'EXPIRED' THEN 1 END) as expired_count,
            COALESCE(AVG(CASE WHEN status = 'WIN' AND entry_price > 0 THEN ((exit_price - entry_price) / NULLIF(entry_price, 0)) * 100.0 END), 0.0) as avg_win_pct,
            COALESCE(AVG(CASE WHEN status = 'LOSS' AND entry_price > 0 THEN ((exit_price - entry_price) / NULLIF(entry_price, 0)) * 100.0 END), 0.0) as avg_loss_pct,
            COALESCE(AVG(CASE WHEN status IN ('WIN', 'LOSS', 'EXPIRED') THEN days_held END), 0.0) as avg_days_held,
            COALESCE(SUM(CASE WHEN status = 'WIN' AND entry_price > 0 THEN (exit_price - entry_price) / NULLIF(entry_price, 0) END), 0.0) as sum_win_gain,
            COALESCE(SUM(CASE WHEN status = 'LOSS' AND entry_price > 0 THEN ABS((exit_price - entry_price) / NULLIF(entry_price, 0)) END), 0.0) as sum_loss_drawdown,
            MAX(exit_date) as latest_exit_date,
            MAX(signal_date) as latest_signal_date
        FROM signals
    """)
    row = db.execute(q).fetchone()
    if not row:
        return {
            "total_signals": 0,
            "total_closed": 0,
            "total_open": 0,
            "win_count": 0,
            "loss_count": 0,
            "expired_count": 0,
            "win_rate": 0.0,
            "decisive_win_rate": 0.0,
            "avg_win_pct": 0.0,
            "avg_loss_pct": 0.0,
            "avg_days_held": 0.0,
            "profit_factor": 0.0,
            "latest_audit_date": None,
        }

    total_signals = row.total_signals or 0
    total_closed = row.total_closed or 0
    total_open = row.total_open or 0
    win_count = row.win_count or 0
    loss_count = row.loss_count or 0
    expired_count = row.expired_count or 0
    decisive_closed = win_count + loss_count
    win_rate = round((win_count / total_closed) * 100.0, 2) if total_closed > 0 else 0.0
    decisive_win_rate = round((win_count / decisive_closed) * 100.0, 2) if decisive_closed > 0 else 0.0
    avg_win_pct = round(float(row.avg_win_pct), 2)
    avg_loss_pct = round(float(row.avg_loss_pct), 2)
    avg_days_held = round(float(row.avg_days_held), 1)

    sum_win = float(row.sum_win_gain or 0.0)
    sum_loss = float(row.sum_loss_drawdown or 0.0)
    profit_factor = round(sum_win / sum_loss, 2) if sum_loss > 0 else (99.0 if sum_win > 0 else 0.0)

    latest_date = row.latest_exit_date or row.latest_signal_date

    return {
        "total_signals": total_signals,
        "total_closed": total_closed,
        "total_open": total_open,
        "win_count": win_count,
        "loss_count": loss_count,
        "expired_count": expired_count,
        "win_rate": win_rate,
        "decisive_win_rate": decisive_win_rate,
        "avg_win_pct": avg_win_pct,
        "avg_loss_pct": avg_loss_pct,
        "avg_days_held": avg_days_held,
        "profit_factor": profit_factor,
        "latest_audit_date": str(latest_date) if latest_date else None,
    }


@router.get("/backtest/history")
@cached(ttl_seconds=300, prefix="signal")
def get_backtest_history(
    status: str = "ALL",
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db)
):
    """Mengambil daftar riwayat sinyal yang telah diaudit."""
    valid_statuses = {"ALL", "WIN", "LOSS", "OPEN"}
    status_filter = status.upper() if status.upper() in valid_statuses else "ALL"

    query_str = """
        SELECT 
            s.id, s.ticker, s.signal_date, s.entry_price, s.tp_price, s.sl_price,
            s.exit_price, s.exit_date, s.status, s.days_held, s.features_snapshot,
            CASE 
                WHEN s.exit_price IS NOT NULL AND s.entry_price > 0 
                THEN ROUND(((s.exit_price - s.entry_price) / s.entry_price) * 100.0, 2)
                ELSE NULL 
            END as pnl_pct
        FROM signals s
    """
    params = {"limit": limit, "offset": offset}

    if status_filter != "ALL":
        query_str += " WHERE s.status = :status_val"
        params["status_val"] = status_filter

    query_str += " ORDER BY s.signal_date DESC, (s.features_snapshot->>'composite_score')::numeric DESC NULLS LAST, s.ticker ASC LIMIT :limit OFFSET :offset"

    rows = db.execute(text(query_str), params).fetchall()

    history = []
    for r in rows:
        feat = r.features_snapshot if isinstance(r.features_snapshot, dict) else json.loads(r.features_snapshot or "{}")
        entry = float(r.entry_price) if r.entry_price is not None else 0.0
        tp = float(r.tp_price) if r.tp_price is not None else 0.0
        sl = float(r.sl_price) if r.sl_price is not None else 0.0
        calculated_rr = round((tp - entry) / (entry - sl), 2) if (entry > sl and sl > 0) else None
        rr_val = float(feat.get("rr_ratio")) if feat.get("rr_ratio") is not None else calculated_rr

        history.append({
            "id": r.id,
            "ticker": r.ticker,
            "signal_date": str(r.signal_date) if r.signal_date else None,
            "entry_price": entry,
            "tp_price": tp,
            "sl_price": sl,
            "exit_price": float(r.exit_price) if r.exit_price is not None else None,
            "exit_date": str(r.exit_date) if r.exit_date else None,
            "status": r.status or "UNKNOWN",
            "days_held": r.days_held if r.days_held is not None else 0,
            "pnl_pct": float(r.pnl_pct) if r.pnl_pct is not None else None,
            "composite_score": feat.get("composite_score", 0),
            "sm_score": feat.get("sm_score", 0),
            "sec_score": feat.get("sec_score", 0),
            "wyckoff_phase": feat.get("wyckoff_phase") or feat.get("wp", "-"),
            "wyckoff_name": feat.get("wyckoff_name", ""),
            "rr_ratio": rr_val,
        })

    return {
        "status_filter": status_filter,
        "count": len(history),
        "data": history
    }


@router.get("/outcomes/summary")
@cached(ttl_seconds=300, prefix="signal")
def get_signal_outcomes_summary(db: Session = Depends(get_db)):
    """Mengambil ringkasan metrik performa forward return multi-horizon untuk dataset AI."""
    q = text("""
        SELECT 
            COUNT(*) as total_evaluated,
            COUNT(CASE WHEN status = 'WIN' THEN 1 END) as count_win,
            COUNT(CASE WHEN status = 'LOSS' THEN 1 END) as count_loss,
            COUNT(CASE WHEN status = 'ACTIVE' THEN 1 END) as count_active,
            COUNT(CASE WHEN status = 'EXPIRED' THEN 1 END) as count_expired,
            ROUND(AVG(return_1d)::numeric, 2) as avg_ret_1d,
            ROUND(AVG(return_3d)::numeric, 2) as avg_ret_3d,
            ROUND(AVG(return_5d)::numeric, 2) as avg_ret_5d,
            ROUND(AVG(return_10d)::numeric, 2) as avg_ret_10d,
            ROUND(AVG(return_20d)::numeric, 2) as avg_ret_20d,
            ROUND(AVG(max_runup_20d)::numeric, 2) as avg_max_runup,
            ROUND(AVG(max_drawdown_20d)::numeric, 2) as avg_max_drawdown,
            ROUND(AVG(realized_pnl_pct)::numeric, 2) as avg_realized_pnl,
            COUNT(CASE WHEN return_5d > 0 THEN 1 END) as win_5d_count,
            COUNT(CASE WHEN return_5d IS NOT NULL THEN 1 END) as total_5d_count
        FROM signal_outcomes
    """)
    row = db.execute(q).fetchone()
    if not row:
        return {"total_evaluated": 0}

    tot_5d = row.total_5d_count or 0
    win_5d = row.win_5d_count or 0
    win_rate_5d = round((win_5d / tot_5d) * 100.0, 2) if tot_5d > 0 else 0.0

    return {
        "total_evaluated": row.total_evaluated or 0,
        "counts": {
            "win": row.count_win or 0,
            "loss": row.count_loss or 0,
            "active": row.count_active or 0,
            "expired": row.count_expired or 0
        },
        "returns": {
            "t1_pct": float(row.avg_ret_1d or 0.0),
            "t3_pct": float(row.avg_ret_3d or 0.0),
            "t5_pct": float(row.avg_ret_5d or 0.0),
            "t10_pct": float(row.avg_ret_10d or 0.0),
            "t20_pct": float(row.avg_ret_20d or 0.0),
            "win_rate_5d": win_rate_5d
        },
        "excursion_20d": {
            "max_runup_pct": float(row.avg_max_runup or 0.0),
            "max_drawdown_pct": float(row.avg_max_drawdown or 0.0)
        },
        "realized": {
            "avg_pnl_pct": float(row.avg_realized_pnl or 0.0)
        }
    }


@router.get("/outcomes/export")
def export_signal_outcomes_dataset(
    limit: int = 1000,
    status: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """Mengekspor dataset pembelajaran mesin (Fitur snapshot X + Label outcome Y) untuk pelatihan AI/XGBoost."""
    q_str = """
        SELECT 
            id, ticker, signal_date, entry_price, tp_price, sl_price, target_rr,
            return_1d, return_3d, return_5d, return_10d, return_20d,
            max_runup_20d, max_drawdown_20d, hit_tp, hit_sl,
            days_to_tp, days_to_sl, status, outcome_label,
            realized_pnl_pct, days_held, features_snapshot
        FROM signal_outcomes
    """
    params: dict[str, Any] = {"limit": limit}
    if status and status.upper() != "ALL":
        q_str += " WHERE status = :status_val"
        params["status_val"] = status.upper()

    q_str += " ORDER BY signal_date DESC, id ASC LIMIT :limit"

    rows = db.execute(text(q_str), params).fetchall()
    dataset = []
    for r in rows:
        feat = r.features_snapshot if isinstance(r.features_snapshot, dict) else (json.loads(r.features_snapshot) if r.features_snapshot else {})
        dataset.append({
            "id": r.id,
            "ticker": r.ticker,
            "signal_date": str(r.signal_date),
            "entry_price": float(r.entry_price),
            "target_rr": float(r.target_rr) if r.target_rr is not None else None,
            "return_1d": float(r.return_1d) if r.return_1d is not None else None,
            "return_3d": float(r.return_3d) if r.return_3d is not None else None,
            "return_5d": float(r.return_5d) if r.return_5d is not None else None,
            "return_10d": float(r.return_10d) if r.return_10d is not None else None,
            "return_20d": float(r.return_20d) if r.return_20d is not None else None,
            "max_runup_20d": float(r.max_runup_20d) if r.max_runup_20d is not None else None,
            "max_drawdown_20d": float(r.max_drawdown_20d) if r.max_drawdown_20d is not None else None,
            "status": r.status,
            "outcome_label": r.outcome_label,
            "realized_pnl_pct": float(r.realized_pnl_pct) if r.realized_pnl_pct is not None else None,
            "days_held": r.days_held,
            "features": feat
        })

    return {
        "count": len(dataset),
        "data": dataset
    }


@router.get("/active")
@cached(ttl_seconds=300, prefix="signal")
def get_active_signals(limit: int = 50, db: Session = Depends(get_db)):
    """Mengambil episode sinyal aktif (satu baris per ticker) diurutkan berdasarkan skor tertinggi.

    ``SIGNAL_EPISODE_VIEW`` default aktif dan hanya mengubah tampilan/read path.
    Matikan via ``FLAG_SIGNAL_EPISODE_VIEW=0`` untuk kembali ke daftar OPEN lama.
    """
    if get_flag("SIGNAL_EPISODE_VIEW", True):
        rows = fetch_active_episodes(db, limit)
    else:
        q = text("""
            SELECT
                s.id, s.ticker, s.signal_date, s.entry_price, s.tp_price, s.sl_price,
                s.status, s.days_held, s.features_snapshot,
                f.company_name, f.group_name,
                COALESCE(a.composite_score, (s.features_snapshot->>'composite_score')::numeric, 0) as real_composite_score,
                a.features_snapshot as daily_features
            FROM signals s
            LEFT JOIN (
                SELECT t.ticker,
                       t.name AS company_name,
                       COALESCE(cg.groups, t.sector) AS group_name
                FROM tickers t
                LEFT JOIN (
                    SELECT ticker, STRING_AGG(DISTINCT group_name, ' / ' ORDER BY group_name) AS groups
                    FROM ownership_staging.v_conglomerate_members
                    GROUP BY ticker
                ) cg ON cg.ticker = t.ticker
            ) f ON s.ticker = f.ticker
            LEFT JOIN analytics_daily_signals a ON (s.ticker = a.ticker AND s.signal_date = a.date)
            WHERE s.status = 'OPEN'
            ORDER BY s.signal_date DESC, real_composite_score DESC, s.ticker ASC
            LIMIT :limit
        """)
        rows = db.execute(q, {"limit": limit}).fetchall()
    data = []
    for r in rows:
        feat = r.features_snapshot if isinstance(r.features_snapshot, dict) else json.loads(r.features_snapshot or "{}")
        daily_feat = r.daily_features if isinstance(r.daily_features, dict) else (json.loads(r.daily_features) if r.daily_features else {})
        entry = float(r.entry_price) if r.entry_price is not None else 0.0
        tp = float(r.tp_price) if r.tp_price is not None else 0.0
        sl = float(r.sl_price) if r.sl_price is not None else 0.0
        target_gain = round(((tp - entry) / entry) * 100.0, 2) if entry > 0 else 0.0
        stop_risk = round(((entry - sl) / entry) * 100.0, 2) if entry > 0 else 0.0
        calc_rr = round(target_gain / stop_risk, 2) if stop_risk > 0 else 0.0
        rr = float(daily_feat.get("rr_ratio")) if daily_feat.get("rr_ratio") is not None else (float(feat.get("rr_ratio")) if feat.get("rr_ratio") is not None else calc_rr)

        comp_score = float(r.real_composite_score) if r.real_composite_score is not None else float(feat.get("composite_score", 0))

        prob = daily_feat.get("ml_win_prob")
        if prob is None:
            prob = feat.get("ml_win_prob")
        if prob is not None:
            prob = float(prob)
            if prob > 1.0:
                prob = round(prob / 100.0, 4)

        data.append({
            "id": r.id,
            "episode_id": getattr(r, "episode_id", None),
            "ticker": r.ticker,
            "company_name": r.company_name or r.ticker,
            "group_name": r.group_name or "-",
            "signal_date": str(r.signal_date) if r.signal_date else None,
            "entry_price": entry,
            "tp_price": tp,
            "sl_price": sl,
            "target_gain_pct": target_gain,
            "stop_risk_pct": stop_risk,
            "risk_reward_ratio": rr,
            "status": r.status or "OPEN",
            "days_held": r.days_held if r.days_held is not None else 0,
            "confirmation_count": int(getattr(r, "confirmation_count", 1) or 1),
            "last_confirmed_date": (
                str(r.latest_signal_date)
                if getattr(r, "latest_signal_date", None)
                else None
            ),
            "composite_score": int(round(comp_score)),
            "wyckoff_phase": daily_feat.get("wyckoff_phase") or feat.get("wp", "-"),
            "wyckoff_name": daily_feat.get("wyckoff_name") or feat.get("wyckoff_name", ""),
            "smart_money_notes": daily_feat.get("smart_money_notes") or feat.get("smart_money_notes", ""),
            "sector_notes": daily_feat.get("sector_notes") or feat.get("sector_notes", ""),
            "persistence_5d": float(daily_feat.get("persistence_5d", feat.get("persistence_5d", 0.5))),
            "turnover_idr": float(daily_feat.get("turnover_idr", feat.get("turnover_idr", 0))),
            "ml_win_prob": prob,
            "cmf": daily_feat.get("cmf") if daily_feat.get("cmf") is not None else feat.get("cmf_v"),
            "mfi": daily_feat.get("mfi") if daily_feat.get("mfi") is not None else feat.get("mfi_v"),
            "rsi": daily_feat.get("rsi") if daily_feat.get("rsi") is not None else feat.get("rsi_v"),
            "vcp_grade": daily_feat.get("vcp_grade") or feat.get("vcp_grade", "NONE"),
            "gate_notes": daily_feat.get("gate_notes") or feat.get("gate_notes", ""),
            "features": feat
        })
    return {
        "count": len(data),
        "data": data
    }


@router.get("/confluence-screener")
@cached(ttl_seconds=1800, prefix="confluence_v2")
def get_confluence_screener(
    universe_mode: str = "lq45",
    analysis_date: Optional[str] = None,
    window_days: int = 20,
    tickers: Optional[str] = None,
    min_conviction: float = 0.0,
    min_liquidity: float = 0.0,
    tag_filter: Optional[str] = None,
    signal_filter: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """Multi-parameter confluence screener combining bandarmology conviction, foreign flow HMM, and float stats."""
    raw_cache_key = f"confluence_raw_v3:{universe_mode}|{analysis_date}|{window_days}|{tickers}"
    cached_entry = cache.get(raw_cache_key)

    if cached_entry:
        raw_results = cached_entry["data"]
        meta_info = cached_entry["meta"]
    else:
        if tickers:
            ticker_list = [t.strip().upper() for t in tickers.split(",") if t.strip()]
        else:
            ticker_list = get_dynamic_universe(universe_mode)

        if not ticker_list:
            return {"count": 0, "meta": {}, "data": []}

        ticker_list = ticker_list[:100]

        analysis_ts = pd.Timestamp(analysis_date) if analysis_date else pd.Timestamp.today()
        cutoff_date = (analysis_ts - pd.Timedelta(days=window_days + 30)).strftime("%Y-%m-%d")
        end_date_str = analysis_ts.strftime("%Y-%m-%d")

        flow_df = storage.read_broker_flow(ticker_list, start_date=cutoff_date, end_date=end_date_str)
        act_df = storage.read_broker_activity(ticker_list, start_date=cutoff_date, end_date=end_date_str)
        px_df = storage.read_prices(ticker_list, start_date=cutoff_date, end_date=end_date_str)

        try:
            scan_10d = analysis.broker_alpha_scan(
                ticker_list, horizon=10, min_events=5, min_net_value=0,
                group_by=("ticker", "broker_code"),
                activity=act_df, price_df=px_df
            )
        except Exception:
            scan_10d = pd.DataFrame()

        q_meta = text("""
            SELECT t.ticker,
                   t.name AS company_name,
                   COALESCE(cg.groups, t.sector, '-') AS group_name,
                   s.free_float_pct
            FROM tickers t
            LEFT JOIN (
                SELECT ticker, STRING_AGG(DISTINCT group_name, ' / ' ORDER BY group_name) AS groups
                FROM ownership_staging.v_conglomerate_members
                WHERE ticker = ANY(:tickers)
                GROUP BY ticker
            ) cg ON cg.ticker = t.ticker
            LEFT JOIN (
                SELECT ticker,
                       CASE
                           WHEN COALESCE(SUM(CASE WHEN (name ILIKE 'Masyarakat%' OR name ILIKE 'Publik%') THEN pct ELSE 0 END), 0) > 0
                           THEN LEAST(100.0, COALESCE(SUM(CASE WHEN (name ILIKE 'Masyarakat%' OR name ILIKE 'Publik%') THEN pct ELSE 0 END), 0))
                           ELSE GREATEST(0.0, LEAST(100.0, 100.0 - COALESCE(SUM(CASE WHEN (is_controlling = true OR pct >= 5.0) AND NOT (name ILIKE 'Masyarakat%' OR name ILIKE 'Publik%') THEN pct ELSE 0 END), 0)))
                       END AS free_float_pct
                FROM company_shareholders
                WHERE ticker = ANY(:tickers)
                GROUP BY ticker
            ) s ON t.ticker = s.ticker
            WHERE t.ticker = ANY(:tickers)
        """)
        meta_rows = db.execute(q_meta, {"tickers": ticker_list}).fetchall()
        meta_map = {r.ticker: r for r in meta_rows}

        flow_groups = {t: sub for t, sub in flow_df.groupby("ticker")} if not flow_df.empty else {}
        act_groups = {t: sub for t, sub in act_df.groupby("ticker")} if not act_df.empty else {}
        px_groups = {t: sub for t, sub in px_df.groupby("ticker")} if not px_df.empty else {}

        raw_results = []
        for t in ticker_list:
            t_flow = flow_groups.get(t, pd.DataFrame())
            t_act = act_groups.get(t, pd.DataFrame())
            t_px = px_groups.get(t, pd.DataFrame())

            if t_flow.empty:
                continue

            t_flow = t_flow[t_flow["date"] <= analysis_ts].sort_values("date")
            if t_flow.empty:
                continue

            latest_flow = t_flow.iloc[-1]
            raw_sig = latest_flow.get("bandar_signal", "NEUTRAL")
            sig = str(raw_sig).replace("_", " ").title() if pd.notna(raw_sig) else "Neutral"

            curr_px = 0.0
            t_px_filtered = pd.DataFrame()
            if not t_px.empty:
                t_px_filtered = t_px[t_px["date"] <= analysis_ts].sort_values("date")
                if not t_px_filtered.empty and pd.notna(t_px_filtered.iloc[-1]["close"]):
                    curr_px = float(t_px_filtered.iloc[-1]["close"])

            foreign_5d = float(t_flow.tail(5)["foreign_net_broker"].fillna(0).sum())

            try:
                conv = _conviction_score(raw_sig, foreign_5d, scan_10d, t, prices=t_px_filtered, flow=t_flow)
                conv_score = float(conv.get("score", 50.0))
            except Exception:
                conv_score = 50.0

            bandar_avg = 0.0
            top_buyer = "-"
            top_seller = "-"
            smart_foreign_net = 0.0
            gorengan_net = 0.0

            if not t_act.empty:
                t_act_filtered = t_act[t_act["date"] <= analysis_ts].sort_values("date")
                if not t_act_filtered.empty:
                    latest_act_date = t_act_filtered["date"].max()
                    latest_act = t_act_filtered[t_act_filtered["date"] == latest_act_date]

                    buyers = latest_act[latest_act["net_value"] > 0].sort_values("net_value", ascending=False)
                    sellers = latest_act[latest_act["net_value"] < 0].sort_values("net_value", ascending=True)

                    if not buyers.empty:
                        top_buyer = str(buyers.iloc[0]["broker_code"])
                        b5 = buyers.head(5)
                        b_val = b5["buy_value"].sum()
                        b_lot = b5["buy_lot"].sum()
                        if b_lot > 0:
                            bandar_avg = round(float(b_val / (b_lot * 100)), 1)

                    if not sellers.empty:
                        top_seller = str(sellers.iloc[0]["broker_code"])

                    smart_foreign_net = float(latest_act[latest_act["broker_code"].isin(["AK", "BK", "KZ", "CS"])]["net_value"].sum())
                    gorengan_net = float(latest_act[latest_act["broker_code"].isin(["MG", "SQ", "CP", "EP", "XC", "YP"])]["net_value"].sum())

            if curr_px == 0.0 and bandar_avg > 0:
                curr_px = bandar_avg

            distance_pct = round(((curr_px - bandar_avg) / bandar_avg) * 100.0, 2) if bandar_avg > 0 else 0.0

            m = meta_map.get(t)
            comp_name = m.company_name if m and m.company_name else t
            group_name = m.group_name if m and m.group_name else "-"
            free_float = round(float(m.free_float_pct), 1) if m and m.free_float_pct is not None else 0.0
            fn_series = t_flow.tail(20)["foreign_net_broker"].fillna(0).astype(float).to_numpy()
            latest_fn = float(fn_series[-1]) if len(fn_series) > 0 else 0.0
            if len(fn_series) >= 5 and float(np.std(fn_series)) > 0:
                foreign_z = float((latest_fn - float(np.mean(fn_series))) / float(np.std(fn_series)))
            else:
                foreign_z = 0.0

            if latest_fn > 0:
                if foreign_z > 1.0:
                    foreign_hmm = "Strong Accumulation"
                elif foreign_z >= -0.3:
                    foreign_hmm = "Accumulation"
                else:
                    foreign_hmm = "Slowing Accumulation"
            elif latest_fn < 0:
                if foreign_z < -1.0:
                    foreign_hmm = "Strong Distribution"
                elif foreign_z <= 0.3:
                    foreign_hmm = "Distribution"
                else:
                    foreign_hmm = "Slowing Distribution"
            else:
                foreign_hmm = "Neutral / Transition"

            quick_tags = []
            raw_upper = str(raw_sig).upper()
            if conv_score >= 70 and "ACCUMULATION" in raw_upper and -5 <= distance_pct <= 5:
                quick_tags.append("GOLDEN_CONFLUENCE")
            if "ACCUMULATION" in raw_upper and distance_pct < 0:
                quick_tags.append("STEALTH_ACCUMULATION")
            if gorengan_net > 500_000_000 and abs(distance_pct) < 15:
                quick_tags.append("GORENGAN_MOMENTUM")
            if curr_px > bandar_avg and "DISTRIBUTION" in raw_upper:
                quick_tags.append("DISTRIBUTION_TRAP")
            if 0 < free_float <= 25.0:
                quick_tags.append("LOW_FLOAT")

            raw_results.append({
                "ticker": t,
                "company_name": comp_name,
                "group_name": group_name,
                "current_price": curr_px,
                "total_value": float(latest_flow.get("total_value", 0.0)) if pd.notna(latest_flow.get("total_value")) else 0.0,
                "signal": sig,
                "conviction_score": conv_score,
                "bandar_avg_price": bandar_avg,
                "bandar_price_distance_pct": distance_pct,
                "foreign_5d": foreign_5d,
                "smart_foreign_net": smart_foreign_net,
                "gorengan_net": gorengan_net,
                "foreign_hmm_state": foreign_hmm,
                "free_float_est": free_float,
                "top_buyer": top_buyer,
                "top_seller": top_seller,
                "quick_tags": quick_tags
            })

        raw_results.sort(key=lambda x: x["conviction_score"], reverse=True)
        meta_info = {
            "universe_mode": universe_mode,
            "window_days": window_days,
            "analysis_date": str(analysis_ts.date()),
            "cached": False
        }
        cache.set(raw_cache_key, {
            "data": raw_results,
            "meta": {**meta_info, "cached": True}
        }, ttl_seconds=3600)

    filtered = raw_results
    if min_conviction > 0:
        filtered = [x for x in filtered if x["conviction_score"] >= min_conviction]
    if min_liquidity > 0:
        filtered = [x for x in filtered if float(x.get("total_value", 0.0)) >= min_liquidity]
    if tag_filter:
        filtered = [x for x in filtered if tag_filter.upper() in x["quick_tags"]]
    if signal_filter:
        filtered = [x for x in filtered if signal_filter.lower() in x["signal"].lower()]

    return {
        "count": len(filtered),
        "meta": meta_info,
        "data": filtered
    }

