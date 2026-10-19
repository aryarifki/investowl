"""Market Forensics & Foreign Exodus Radar Router."""
from __future__ import annotations

import logging
from typing import List, Dict, Any
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from core.cache import TTLCache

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
    """Evaluasi status pasar menggunakan state machine v3.1:
    NORMAL, WARNING, CRASH, BOTTOMING, RECOVERY_TESTING, CONFIRMED_BOTTOM.
    
    Logika PRD v3.1:
    - NORMAL: Daily Net Flow > -1 Trillion IDR.
    - WARNING (Hidden Distribution): Cumulative 5-day Net Flow < -5 Trillion IDR, but IHSG drop < 3%, atau Daily Flow <= -1T.
    - CRASH (Forced Liquidation): Any single day where Daily Net Flow <= -5 Trillion IDR (outflow), with crash latch-on.
    - BOTTOMING (Capitulation Trigger): After a CRASH state, 2 consecutive positive days with institutional conviction
      (threshold >= max(1.0T, 3% * cumulative_exodus)) and either climactic absorption (>= 5.0T) or price stabilization (close >= prev * 0.99).
    - RECOVERY_TESTING (Post-Bottoming Validation): 5 trading days monitoring window.
      IHSG must hold above bottom price (>2% buffer). Cumulative net flow must reach threshold (>= 5% of original exodus).
      If price breaks support, triggers FALSE BOTTOM (returns to CRASH with restored memory).
    - CONFIRMED_BOTTOM: Successfully completed 5 days recovery testing with sufficient institutional inflow and price holding.
    """
    if not timeline:
        return "NORMAL"

    # 1 unit patokan = 1 Triliun IDR (1e12). Hardcoded untuk mencegah time bomb false crash saat pasar tenang.
    unit = 1e12

    in_crash_mode = False
    consec_positive = 0
    cumulative_exodus = 0.0
    state = "NORMAL"

    # Post-bottoming monitoring variables
    recovery_test_counter = 0
    bottom_reference_price = 0.0
    bottom_reference_exodus = 0.0
    cumulative_recovery_flow = 0.0

    for i in range(len(timeline)):
        row = timeline[i]
        flow = row["daily_flow"]
        ihsg = row["ihsg_close"]

        # Hitung aliran 5 hari dan persentase perubahan IHSG 5 hari
        start_idx = max(0, i - 4)
        flow_5d = sum(r["daily_flow"] for r in timeline[start_idx : i + 1])
        base_ihsg = timeline[start_idx]["ihsg_close"]
        ihsg_drop_5d = ((ihsg - base_ihsg) / base_ihsg) * 100.0 if base_ihsg > 0 else 0.0

        # Lacak akumulasi eksodus modal asing selama mode crash aktif
        if flow <= (-5.0 * unit):
            in_crash_mode = True
            cumulative_exodus += flow
        elif in_crash_mode and flow < 0:
            cumulative_exodus += flow

        if flow > 0:
            consec_positive += 1
        else:
            consec_positive = 0

        # Prioritas 1: CRASH (single day massive outflow <= -5 unit)
        if flow <= (-5.0 * unit):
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
            conviction_thresh = max(1.0 * unit, 0.03 * abs(cumulative_exodus))
            has_conviction = (flow >= conviction_thresh) or ((flow + prev_flow) >= 2.0 * conviction_thresh)

            # Dual-path konfirmasi: Climactic Absorption (>= 5T) atau Price Stabilization (close >= prev * 0.99)
            prev_ihsg = timeline[i - 1]["ihsg_close"] if i > 0 else ihsg
            is_climactic_absorption = flow >= (5.0 * unit)
            price_stabilizing = (ihsg >= prev_ihsg * 0.99)

            if has_conviction and (is_climactic_absorption or price_stabilizing):
                state = "BOTTOMING"
                bottom_reference_price = ihsg
                bottom_reference_exodus = abs(cumulative_exodus)
                recovery_test_counter = 5
                cumulative_recovery_flow = 0.0
            else:
                state = "CRASH"
        elif in_crash_mode:
            # Tetap terkunci di status CRASH selama krisis belum terkonfirmasi pulih
            state = "CRASH"
        # Prioritas 4: WARNING (distribusi tersembunyi akumulasi 5 hari <= -5 unit, penurunan IHSG < 3%)
        elif flow_5d <= (-5.0 * unit) and abs(ihsg_drop_5d) < 3.0:
            state = "WARNING"
        elif flow <= (-1.0 * unit):
            state = "WARNING"
        # Prioritas 5: NORMAL (Daily Net Flow > -1 unit)
        else:
            state = "NORMAL"

        # Simpan status harian pada masing-masing data point timeline (UX improvement)
        row["market_state"] = state

    return state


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
        # 1. Query Makro: IHSG Close dan True Foreign Net Flow (prices + idx_index_summary)
        # Math: SUM((foreign_buy - foreign_sell) * VWAP/close) in IDR. Aliran negatif = capital outflow (exodus).
        q_macro = text("""
            WITH latest_dates AS (
                SELECT DISTINCT date FROM prices ORDER BY date DESC LIMIT :days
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
            JOIN latest_dates ld ON p.date = ld.date
            LEFT JOIN idx_index_summary s ON p.date = s.date AND s.index_code = 'COMPOSITE'
            GROUP BY p.date, s.close
            ORDER BY p.date ASC
        """)
        rows = db.execute(q_macro, {"days": days}).fetchall()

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
