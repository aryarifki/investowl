"""Market Forensics & Foreign Exodus Radar Router."""
from __future__ import annotations

import logging
from typing import List, Dict, Any
import numpy as np
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from core.cache import TTLCache
from core.feature_flags import get_flag

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/forensic", tags=["Market Forensics"])
forensic_cache = TTLCache(maxsize=32, ttl_seconds=300.0, redis_prefix="forensic")


@router.post("/refresh")
def refresh_forensic_cache() -> Dict[str, Any]:
    """Invalidasi seluruh cache forensic/radar agar data langsung sinkron dengan ingest terbaru."""
    forensic_cache.clear()
    return {"status": "ok", "message": "Forensic cache cleared successfully."}


# Kamus pemetaan kode broker asing ke nama institusi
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


def _evaluate_market_state(timeline: List[Dict[str, Any]]) -> str:
    """Evaluasi status pasar menggunakan state machine v3.2 (Quantitative Recalibration):
    NORMAL, WARNING, CRASH, BOTTOMING, RECOVERY_TESTING, CONFIRMED_BOTTOM.
    
    Logika PRD v3.2 (Data-Driven Calibration):
    - NORMAL: Daily Net Flow > -1.0 Trillion IDR (~85% hari bursa).
    - WARNING: Cumulative 5-day Net Flow <= -2.0 Trillion IDR (Hidden Distribution), atau Daily Flow <= -1.0 Trillion IDR (P15 outflow).
    - CRASH (Forced Liquidation / Panic):
      * Single-day massive outflow <= -2.50 Trillion IDR (P3 extreme outflow), ATAU
      * Cumulative 3-day outflow <= -3.00 Trillion IDR (Slow Bleed Crisis),
      keduanya mengaktifkan crash latch-on sampai terjadi konfirmasi pemulihan institusional.
      Exit (P0-3): latch dilepas ke WARNING bila tidak ada crash-trigger DAN tidak ada
      low harga baru selama EXIT_QUIET_SESSIONS (8) sesi; harga < low episode x 0,98
      mengembalikan status ke CRASH (recovery gagal).
    - BOTTOMING (Capitulation Trigger): Setelah CRASH, 2 hari berturut-turut positif dengan institutional conviction
      (threshold >= max(300 Miliar IDR, 3% * cumulative_exodus)) dan salah satu dari:
      * Climactic Absorption (>= +1.20 Trillion IDR / P99 inflow), ATAU
      * Price Stabilization (close >= prev * 0.99).
    - RECOVERY_TESTING (Post-Bottoming Validation): Jendela pengawasan 5 hari perdagangan bursa.
      IHSG harus bertahan di atas level bottoming (toleransi support breakdown 2%).
      Kumulatif aliran dana pemulihan harus mencapai minimal 5% dari total eksodus krisis.
      Jika jebol support, memicu FALSE BOTTOM (kembali ke CRASH dengan memori eksodus dipulihkan penuh).
    - CONFIRMED_BOTTOM: Berhasil melewati 5 hari pengujian pemulihan dengan aliran dana institusional memadai dan harga bertahan.
    """
    if not timeline:
        return "NORMAL"

    # Ambang batas terkalibrasi secara kuantitatif (Distribusi Statis 1.031 Hari Bursa)
    CRASH_1D_THRESHOLD = -2.50 * 1e12       # P3 (~3% hari terburuk / genuine crisis)
    CRASH_3D_THRESHOLD = -3.00 * 1e12       # 3-day cumulative crash (slow bleed crisis)
    WARNING_1D_THRESHOLD = -1.00 * 1e12     # P15 (~15% hari tekanan jual signifikan)
    WARNING_5D_THRESHOLD = -2.00 * 1e12     # 5-day cumulative hidden distribution (tangkap slow bleed lebih awal)
    CONVICTION_FLOOR = 300_000_000_000      # 300 Miliar IDR (selektif, hindari false bottoming)
    CLIMACTIC_THRESHOLD = 1.20 * 1e12       # P99 (1% hari akumulasi terbaik)
    # P0-3: 8 = p75 jarak antar crash-trigger (7) + 1, basis 1.031 sesi.
    EXIT_QUIET_SESSIONS = 8
    # P0-2: ambang pemulihan relatif inflow 5-hari terbaik (audit F.1 #2),
    # bukan persentase kedalaman exodus. Nilai harus identik dengan scanner.py.
    RECOVERY_REL_FRACTION = 0.60
    RECOVERY_FLOOR_FLOW = 1.00e12
    CONVICTION_REL_FRACTION = 0.15

    # Follow-up P0-7: mode ambang 3/5-hari — nilai identik dengan scanner.py.
    # `hybrid_p5_p15` = min(lantai absolut, persentil bergulir point-in-time).
    EXODUS_THRESHOLD_MODE_DEFAULT = "absolute"
    EXODUS_THRESHOLD_MODE_HYBRID = "hybrid_p5_p15"
    EXODUS_THRESHOLD_WINDOW = 252
    EXODUS_THRESHOLD_MIN_OBS = 60
    EXODUS_PCTL_3D = 5.0
    EXODUS_PCTL_5D = 15.0

    exit_fix = bool(get_flag("EXODUS_EXIT_FIX", True))
    recovery_fix = bool(get_flag("EXODUS_RECOVERY_FIX", True))
    threshold_mode = str(
        get_flag("EXODUS_THRESHOLD_MODE", EXODUS_THRESHOLD_MODE_DEFAULT)
    ).strip().lower()
    flow_3d_history: List[float] = []
    flow_5d_history: List[float] = []
    in_crash_mode = False
    consec_positive = 0
    cumulative_exodus = 0.0
    state = "NORMAL"
    # P0-2: inflow 5-hari terbaik yang sudah terlihat (point-in-time)
    best_5d_inflow = 0.0

    # Post-bottoming monitoring variables
    recovery_test_counter = 0
    bottom_reference_price = 0.0
    bottom_reference_exodus = 0.0
    cumulative_recovery_flow = 0.0

    # P0-3: memori episode krisis untuk exit & re-entry berbasis harga
    episode_low = 0.0
    sessions_since_low = 0
    sessions_since_trigger = 0

    for i in range(len(timeline)):
        row = timeline[i]
        flow = row["daily_flow"]
        ihsg = row["ihsg_close"]

        # Hitung aliran kumulatif 3 hari (slow bleed) dan 5 hari (hidden distribution)
        start_3d = max(0, i - 2)
        flow_3d = sum(r["daily_flow"] for r in timeline[start_3d : i + 1])

        start_5d = max(0, i - 4)
        flow_5d = sum(r["daily_flow"] for r in timeline[start_5d : i + 1])
        # P0-2: jangkar inflow historis — hanya data yang sudah terlihat
        best_5d_inflow = max(best_5d_inflow, flow_5d)
        base_ihsg = timeline[start_5d]["ihsg_close"]
        ihsg_drop_5d = ((ihsg - base_ihsg) / base_ihsg) * 100.0 if base_ihsg > 0 else 0.0

        # Follow-up P0-7: ambang hybrid hanya dari data sebelum hari ini.
        thr_3d = CRASH_3D_THRESHOLD
        thr_5d = WARNING_5D_THRESHOLD
        if threshold_mode == EXODUS_THRESHOLD_MODE_HYBRID:
            if len(flow_3d_history) >= EXODUS_THRESHOLD_MIN_OBS:
                thr_3d = min(
                    thr_3d,
                    float(np.percentile(flow_3d_history[-EXODUS_THRESHOLD_WINDOW:], EXODUS_PCTL_3D)),
                )
            if len(flow_5d_history) >= EXODUS_THRESHOLD_MIN_OBS:
                thr_5d = min(
                    thr_5d,
                    float(np.percentile(flow_5d_history[-EXODUS_THRESHOLD_WINDOW:], EXODUS_PCTL_5D)),
                )

        is_crash_trigger = (flow <= CRASH_1D_THRESHOLD) or (flow_3d <= thr_3d)

        # P0-3: recovery gagal — harga menembus low episode > 2% -> kembali CRASH
        if (exit_fix and not in_crash_mode and episode_low > 0
                and ihsg < episode_low * 0.98):
            in_crash_mode = True
            sessions_since_trigger = 0
            sessions_since_low = 0
            episode_low = ihsg

        if is_crash_trigger:
            if not in_crash_mode or episode_low <= 0:
                episode_low = ihsg
                sessions_since_low = 0
            in_crash_mode = True
            sessions_since_trigger = 0
        else:
            sessions_since_trigger += 1

        if in_crash_mode:
            if ihsg < episode_low:
                episode_low = ihsg
                sessions_since_low = 0
            elif not is_crash_trigger:
                sessions_since_low += 1

        # Lacak akumulasi eksodus modal asing selama mode crash aktif (hanya hitung outflow riil < 0)
        if in_crash_mode and flow < 0:
            cumulative_exodus += flow

        if flow > 0:
            consec_positive += 1
        else:
            consec_positive = 0

        # Prioritas 1: CRASH (single day massive outflow <= -2.5T atau cumulative 3-day <= -3.0T)
        if is_crash_trigger:
            state = "CRASH"
            recovery_test_counter = 0
            cumulative_recovery_flow = 0.0
        # Prioritas 2: Post-bottoming RECOVERY TESTING (countdown 5 hari bursa)
        elif recovery_test_counter > 0:
            cumulative_recovery_flow += flow

            # Cek jika IHSG jebol support (> 2% di bawah level bottoming reference)
            if ihsg < bottom_reference_price * 0.98:
                state = "CRASH"  # FALSE BOTTOM!
                in_crash_mode = True
                recovery_test_counter = 0
                # Pulihkan memori krisis asli
                cumulative_exodus = -bottom_reference_exodus
                cumulative_recovery_flow = 0.0
                consec_positive = 0  # Reset konsekutif agar tidak langsung re-trigger besok
            # Hari terakhir pengawasan (countdown = 1)
            elif recovery_test_counter == 1:
                if recovery_fix:
                    # P0-2: 60% inflow 5-hari terbaik (point-in-time)
                    recovery_threshold = max(
                        RECOVERY_FLOOR_FLOW,
                        RECOVERY_REL_FRACTION * best_5d_inflow,
                    )
                else:
                    recovery_threshold = 0.05 * bottom_reference_exodus
                if cumulative_recovery_flow >= recovery_threshold and ihsg >= bottom_reference_price:
                    state = "CONFIRMED_BOTTOM"
                    in_crash_mode = False
                    cumulative_exodus = 0.0  # Pemulihan terkonfirmasi penuh
                else:
                    state = "CRASH"  # Recovery gagal / tidak cukup kuat
                    in_crash_mode = True
                    cumulative_exodus = -bottom_reference_exodus
                recovery_test_counter = 0
            else:
                recovery_test_counter -= 1
                state = "RECOVERY_TESTING"
        # Prioritas 3: BOTTOMING (setelah krisis, 2 hari positif dengan conviction & absorpsi/stabilisasi)
        elif in_crash_mode and consec_positive >= 2:
            prev_flow = timeline[i - 1]["daily_flow"] if i > 0 else 0.0
            if recovery_fix:
                conviction_thresh = max(
                    CONVICTION_FLOOR,
                    CONVICTION_REL_FRACTION * best_5d_inflow,
                )
            else:
                conviction_thresh = max(CONVICTION_FLOOR, 0.03 * abs(cumulative_exodus))
            has_conviction = (flow >= conviction_thresh) or ((flow + prev_flow) >= 2.0 * conviction_thresh)

            # Dual-path konfirmasi: Climactic Absorption (>= 1.2T) atau Price Stabilization (close >= prev * 0.99)
            prev_ihsg = timeline[i - 1]["ihsg_close"] if i > 0 else ihsg
            is_climactic_absorption = flow >= CLIMACTIC_THRESHOLD
            price_stabilizing = (ihsg >= prev_ihsg * 0.99)

            if has_conviction and (is_climactic_absorption or price_stabilizing):
                state = "BOTTOMING"
                bottom_reference_price = ihsg
                bottom_reference_exodus = abs(cumulative_exodus)
                recovery_test_counter = 5
                cumulative_recovery_flow = 0.0
            else:
                state = "CRASH"
        elif (exit_fix and in_crash_mode
                and sessions_since_trigger >= EXIT_QUIET_SESSIONS
                and sessions_since_low >= EXIT_QUIET_SESSIONS):
            # P0-3: impuls krisis berhenti (tanpa trigger & tanpa low baru 8 sesi)
            state = "WARNING"
            in_crash_mode = False
            cumulative_exodus = 0.0
            consec_positive = 0
        elif in_crash_mode:
            # Tetap terkunci di status CRASH selama krisis belum terkonfirmasi pulih
            state = "CRASH"
        # Prioritas 4: WARNING (distribusi tersembunyi akumulasi 5 hari <= -3.0T, penurunan IHSG < 3%)
        elif flow_5d <= thr_5d and abs(ihsg_drop_5d) < 3.0:
            state = "WARNING"
        elif flow <= WARNING_1D_THRESHOLD:
            state = "WARNING"
        # Prioritas 5: NORMAL (Daily Net Flow > -1.0T)
        else:
            state = "NORMAL"

        # Simpan status harian pada masing-masing data point timeline (UX improvement)
        row["market_state"] = state
        flow_3d_history.append(flow_3d)
        flow_5d_history.append(flow_5d)

    return state


def _exodus_lookback_limit(days: int, threshold_mode: str) -> int:
    """Jumlah sesi yang diambil untuk menghitung state Exodus.

    Mode `absolute` mempertahankan perilaku lama: state dihitung pada window
    tampilan (`days`). Mode `hybrid_p5_p15` butuh konteks histori yang sama
    dengan scanner (persentil 252 sesi + latch P0-3), jadi seluruh histori
    diambil dan hanya `days` terakhir yang ditampilkan.
    """
    mode = str(threshold_mode or "absolute").strip().lower()
    return 5000 if mode == "hybrid_p5_p15" else days


@router.get("/foreign-exodus")
def get_foreign_exodus_radar(
    days: int = Query(default=45, ge=10, le=90),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Endpoint radar kapital asing dan korelasi IHSG (Foreign Exodus Radar)."""
    cache_key = f"foreign_exodus:{days}"
    cached_data = forensic_cache.get(cache_key)
    if cached_data is not None:
        return cached_data

    try:
        threshold_mode = str(get_flag("EXODUS_THRESHOLD_MODE", "absolute"))
        lookback_limit = _exodus_lookback_limit(days, threshold_mode)

        # 1. Query Makro: IHSG Close dan True Foreign Net Flow (prices + idx_index_summary)
        # Math: SUM((foreign_buy - foreign_sell) * VWAP/close) in IDR. Aliran negatif = capital outflow (exodus).
        # P1 #17: Optimasi q_macro dengan index pushdown (p.date >= min_d.min_date) dan lookup kalender index summary (speedup 7x-12x)
        q_macro = text("""
            WITH latest_dates AS (
                SELECT date FROM idx_index_summary WHERE index_code = 'COMPOSITE' ORDER BY date DESC LIMIT :lookback
            ),
            target_dates AS (
                SELECT date FROM latest_dates
                UNION ALL
                SELECT date FROM (SELECT DISTINCT date FROM prices ORDER BY date DESC LIMIT :lookback) p_dates
                WHERE NOT EXISTS (SELECT 1 FROM latest_dates)
            ),
            min_d AS (
                SELECT MIN(date) as min_date FROM target_dates
            )
            SELECT p.date,
                   ROUND(s.close, 2) as ihsg_close,
                   SUM((p.foreign_buy - p.foreign_sell) * 
                       CASE 
                           WHEN p.volume > 0 AND p.value > 0 THEN (p.value / p.volume)
                           ELSE COALESCE(p.close, 0)
                       END
                   ) as daily_flow
            FROM prices p
            CROSS JOIN min_d
            JOIN target_dates ld ON p.date = ld.date
            LEFT JOIN idx_index_summary s ON p.date = s.date AND s.index_code = 'COMPOSITE'
            WHERE p.date >= min_d.min_date
            GROUP BY p.date, s.close
            ORDER BY p.date ASC
        """)
        rows = db.execute(q_macro, {"lookback": lookback_limit}).fetchall()

        timeline: List[Dict[str, Any]] = []
        running_cumulative = 0.0

        for r in rows:
            d_flow = float(r.daily_flow) if r.daily_flow is not None else 0.0
            running_cumulative += d_flow
            ihsg_val = float(r.ihsg_close) if r.ihsg_close is not None else 0.0

            timeline.append({
                "date": str(r.date),
                "ihsg_close": ihsg_val,
                "daily_flow": d_flow,
                "cumulative_flow": running_cumulative
            })

        # Forward-fill data IHSG yang 0/null (misal tanggal libur idx_index_summary)
        last_valid_ihsg = 0.0
        for item in timeline:
            if item["ihsg_close"] > 0:
                last_valid_ihsg = item["ihsg_close"]
            elif last_valid_ihsg > 0:
                item["ihsg_close"] = last_valid_ihsg

        # Backward-fill jika tanggal awal timeline bernilai 0/null
        last_valid_ihsg = 0.0
        for item in reversed(timeline):
            if item["ihsg_close"] > 0:
                last_valid_ihsg = item["ihsg_close"]
            elif last_valid_ihsg > 0:
                item["ihsg_close"] = last_valid_ihsg

        # Hitung IHSG terkini dan persentase perubahan harian
        ihsg_current = timeline[-1]["ihsg_close"] if timeline else 0.0
        ihsg_prev = timeline[-2]["ihsg_close"] if len(timeline) > 1 else ihsg_current
        ihsg_change_pct = (
            round(((ihsg_current - ihsg_prev) / ihsg_prev) * 100.0, 2)
            if ihsg_prev > 0
            else 0.0
        )

        # 2. Hitung State Machine (sekaligus mengisi field 'market_state' di tiap row timeline)
        market_state = _evaluate_market_state(timeline)

        # Mode hybrid menghitung state pada seluruh histori; tampilkan hanya `days`
        # sesi terakhir dan rebase cumulative_flow agar grafik tetap per window.
        if len(timeline) > days:
            start = len(timeline) - days
            base_cum = timeline[start - 1]["cumulative_flow"] if start > 0 else 0.0
            timeline = timeline[start:]
            for row in timeline:
                row["cumulative_flow"] -= base_cum

        # 3. Query Mikro: Top 5 Broker Asing dengan Net Sell Tertinggi (14 hari terakhir)
        q_culprits = text("""
            SELECT broker_code, SUM(net_value) as net_sell_idr
            FROM broker_activity
            WHERE (participant_type ILIKE '%asing%' OR broker_code IN ('ZP','AK','BK','RX','TP','KZ','YU','CS','CG','ML','MS','DB'))
              AND net_value < 0 
              AND date >= (SELECT MAX(date) - INTERVAL '14 days' FROM broker_activity)
            GROUP BY broker_code
            ORDER BY net_sell_idr ASC
            LIMIT 5
        """)
        culprit_rows = db.execute(q_culprits).fetchall()

        culprit_brokers: List[Dict[str, Any]] = []
        for cr in culprit_rows:
            code = str(cr.broker_code).strip().upper()
            name = BROKER_NAME_MAP.get(code, f"Broker {code}")
            culprit_brokers.append({
                "broker_code": code,
                "broker_name": name,
                "net_sell_idr": float(cr.net_sell_idr) if cr.net_sell_idr is not None else 0.0
            })

        result = {
            "market_state": market_state,
            "ihsg_current": ihsg_current,
            "ihsg_change_pct": ihsg_change_pct,
            "timeline": timeline,
            "culprit_brokers": culprit_brokers
        }

        forensic_cache.set(cache_key, result)
        return result

    except Exception as e:
        logger.error(f"Error executing get_foreign_exodus_radar: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to generate foreign exodus radar: {str(e)}")
