"""Foreign Smart Money Forensic Engine (On-Demand SQL + Redis, Zero Daily Batch).

Menggantikan batch HMM + VAR + Louvain (`etl_foreign_flow.py`) dengan 4 modul
forensic yang langsung menjawab modal riil asing, dampak & divergensi arus,
tarik-ulur antar pelaku pasar (Asing vs Institusi Lokal vs Ritel), dan
validasi kepemilikan resmi KSEI/T5.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from services.foreign_analytics import compute_broker_heatmap, compute_foreign_hhi


def _finite(value: Any, default: float = 0.0) -> float:
    """Konversi ke float sambil menyaring None/NaN/Inf."""
    if value is None:
        return default
    try:
        num = float(value)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _finite_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        num = float(value)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _compute_pearson(x_vals: list[float], y_vals: list[float]) -> float:
    if len(x_vals) < 3 or len(x_vals) != len(y_vals):
        return 0.0
    x = np.asarray(x_vals, dtype=float)
    y = np.asarray(y_vals, dtype=float)
    std_x = float(np.std(x))
    std_y = float(np.std(y))
    if std_x <= 0.0 or std_y <= 0.0:
        return 0.0
    corr = float(np.corrcoef(x, y)[0, 1])
    return round(corr, 3) if math.isfinite(corr) else 0.0


def _classify_counterparty(participant_type: str, tax_category: str | None) -> str:
    cat = (tax_category or "").strip().lower()
    if cat in ("retail", "semi_ritel"):
        return "retail"
    if participant_type == "Asing":
        return "foreign"
    return "local_inst"


def _evaluate_divergence(
    price_change_pct: float,
    net_flow_window: float,
    total_turnover_window: float = 0.0,
) -> tuple[str, str, str, str]:
    deadband = max(50_000_000.0, 0.005 * max(0.0, float(total_turnover_window or 0.0)))
    if abs(net_flow_window) < deadband:
        return (
            "NEUTRAL",
            "Netral / Konsolidasi",
            "neutral",
            "Arus modal asing relatif kecil dan berada di bawah ambang materialitas sepanjang window.",
        )
    if net_flow_window > 0:
        if price_change_pct <= 2.0:
            return (
                "SILENT_ABSORPTION",
                "Silent Absorption (Serok Bawah)",
                "positive",
                "Asing mengakumulasi bersih sementara harga masih tertekan atau sideways.",
            )
        return (
            "MARKUP_CONFIRMATION",
            "Markup Confirmation",
            "positive",
            "Kenaikan harga dikonfirmasi oleh akumulasi bersih modal asing.",
        )
    if net_flow_window < 0:
        if price_change_pct >= -2.0:
            return (
                "HIDDEN_DISTRIBUTION",
                "Hidden Distribution",
                "warning",
                "Harga tampak ditahan/naik, namun modal asing mencatat distribusi bersih.",
            )
        return (
            "EXODUS_CAPITULATION",
            "Exodus / Kapitulasi Asing",
            "negative",
            "Penurunan harga disertai tekanan jual bersih dari investor asing.",
        )
    return (
        "NEUTRAL",
        "Netral / Seimbang",
        "neutral",
        "Arus modal asing berada pada posisi seimbang sepanjang window.",
    )


def _evaluate_counterparty_verdict(
    foreign_total: float, local_inst_total: float, retail_total: float
) -> tuple[str, str]:
    if foreign_total > 0 and local_inst_total > 0 and retail_total < 0:
        return "Big Money Kompak Akumulasi ← Ritel", "positive"
    if foreign_total < 0 and local_inst_total < 0 and retail_total > 0:
        return "Big Money Kompak Keluar → Ritel", "negative"
    if foreign_total > 0 and retail_total < 0 and abs(retail_total) >= abs(local_inst_total):
        return "Asing Akumulasi ← Ritel Melepas", "positive"
    if foreign_total > 0 and local_inst_total < 0:
        return "Asing Akumulasi ← Institusi Lokal Melepas", "positive"
    if foreign_total < 0 and retail_total > 0 and retail_total >= local_inst_total:
        return "Asing Distribusi → Ritel Menampung", "negative"
    if foreign_total < 0 and local_inst_total > 0:
        return "Asing Distribusi → Institusi Lokal Menyerap", "warning"
    return "Tarik-Ulur Asing vs Institusi Lokal", "neutral"


def compute_foreign_forensic(
    db: Session,
    ticker: str,
    lookback_days: int = 20,
) -> dict[str, Any]:
    """Hitung 4 modul Foreign Smart Money Forensic secara read-only on-demand."""
    tk = ticker.upper().strip()

    # 1. Resolusi Metadata dari tickers + ownership_staging.v_conglomerate_members
    meta_row = db.execute(
        text("""
            SELECT t.name, t.sector, cg.groups
            FROM public.tickers t
            LEFT JOIN (
                SELECT ticker, STRING_AGG(DISTINCT group_name, ' / ' ORDER BY group_name) AS groups
                FROM ownership_staging.v_conglomerate_members
                WHERE ticker = :ticker
                GROUP BY ticker
            ) cg ON cg.ticker = t.ticker
            WHERE t.ticker = :ticker
        """),
        {"ticker": tk},
    ).fetchone()

    company_name = (
        str(meta_row.name).strip()
        if meta_row and meta_row.name
        else f"PT {tk} Tbk"
    )
    sector_name = (
        str(meta_row.sector).strip()
        if meta_row and meta_row.sector
        else None
    )
    group_name = (
        str(meta_row.groups).strip()
        if meta_row and meta_row.groups
        else (sector_name or "Independen / Non-Afiliasi")
    )

    # 2. Macro daily series (broker_flow JOIN prices)
    rows_macro = db.execute(
        text("""
            SELECT bf.date, bf.foreign_net_broker, bf.total_value, p.close, p.value AS price_value
            FROM public.broker_flow bf
            LEFT JOIN public.prices p ON bf.ticker = p.ticker AND bf.date = p.date
            WHERE bf.ticker = :ticker
            ORDER BY bf.date DESC
            LIMIT :limit
        """),
        {"ticker": tk, "limit": lookback_days},
    ).fetchall()

    if len(rows_macro) < 10:
        raise ValueError(
            f"Riwayat transaksi emiten '{tk}' belum mencukupi untuk analitik forensik (min. 10 hari bursa)."
        )

    rows_sorted = list(reversed(rows_macro))
    raw_dates: list[date] = [r.date for r in rows_sorted]
    dates: list[str] = [str(d) for d in raw_dates]
    foreign_net: list[float] = [_finite(r.foreign_net_broker) for r in rows_sorted]
    total_values: list[float] = [_finite(r.total_value) for r in rows_sorted]
    price_values: list[float] = [_finite(getattr(r, "price_value", None)) for r in rows_sorted]

    closes: list[float] = []
    last_close = 0.0
    for r in rows_sorted:
        c = _finite(r.close)
        if c > 0:
            last_close = c
        closes.append(last_close)
    first_pos_close = next((c for c in closes if c > 0), 0.0)
    if first_pos_close > 0:
        closes = [first_pos_close if c <= 0 else c for c in closes]

    start_date = raw_dates[0]
    end_date = raw_dates[-1]
    latest_close = closes[-1] if closes else 0.0

    # 3. Satu query terpadu broker_activity + broker_taxonomy
    rows_act = db.execute(
        text("""
            SELECT
                ba.date,
                ba.broker_code,
                ba.participant_type,
                ba.buy_value,
                ba.sell_value,
                ba.net_value,
                ba.buy_lot,
                ba.sell_lot,
                bt.name AS broker_name,
                bt.category AS tax_category
            FROM public.broker_activity ba
            LEFT JOIN public.broker_taxonomy bt ON bt.code = ba.broker_code
            WHERE ba.ticker = :ticker
              AND ba.date >= :start_date
              AND ba.date <= :end_date
            ORDER BY ba.date ASC
        """),
        {"ticker": tk, "start_date": start_date, "end_date": end_date},
    ).fetchall()

    # Inisialisasi agregator per tanggal & per broker
    foreign_daily_buy_val: dict[str, float] = {d: 0.0 for d in dates}
    foreign_daily_buy_lot: dict[str, float] = {d: 0.0 for d in dates}
    foreign_daily_turnover: dict[str, float] = {d: 0.0 for d in dates}
    cp_daily: dict[str, dict[str, float]] = {
        d: {"foreign": 0.0, "local_inst": 0.0, "retail": 0.0} for d in dates
    }

    foreign_broker_agg: dict[str, dict[str, Any]] = {}
    micro_rows_asing: list[dict[str, Any]] = []

    for r in rows_act:
        d_str = str(r.date)
        code = str(r.broker_code or "").strip()
        ptype = str(r.participant_type or "").strip()
        buy_val = _finite(r.buy_value)
        sell_val = _finite(r.sell_value)
        net_val = _finite(r.net_value)
        buy_lot = _finite(r.buy_lot)
        sell_lot = _finite(r.sell_lot)
        b_name = str(r.broker_name).strip() if r.broker_name else code

        cp_bucket = _classify_counterparty(ptype, r.tax_category)
        if d_str in cp_daily:
            cp_daily[d_str][cp_bucket] += net_val

        if cp_bucket == "foreign":
            if d_str in foreign_daily_buy_val:
                if buy_lot > 0 and buy_val > 0:
                    foreign_daily_buy_val[d_str] += buy_val
                    foreign_daily_buy_lot[d_str] += buy_lot
                foreign_daily_turnover[d_str] += buy_val + sell_val

            micro_rows_asing.append(
                {"date": d_str, "broker_code": code, "net_value": net_val}
            )

            agg = foreign_broker_agg.get(code)
            if agg is None:
                agg = {
                    "broker_code": code,
                    "broker_name": b_name,
                    "net_value": 0.0,
                    "net_lot": 0.0,
                    "buy_value": 0.0,
                    "sell_value": 0.0,
                    "buy_lot": 0.0,
                    "sell_lot": 0.0,
                    "vwap_buy_value": 0.0,
                    "vwap_buy_lot": 0.0,
                    "vwap_sell_value": 0.0,
                    "vwap_sell_lot": 0.0,
                    "dates": set(),
                }
                foreign_broker_agg[code] = agg
            agg["net_value"] += net_val
            agg["net_lot"] += buy_lot - sell_lot
            agg["buy_value"] += buy_val
            agg["sell_value"] += sell_val
            agg["buy_lot"] += buy_lot
            agg["sell_lot"] += sell_lot
            if buy_lot > 0 and buy_val > 0:
                agg["vwap_buy_value"] += buy_val
                agg["vwap_buy_lot"] += buy_lot
            if sell_lot > 0 and sell_val > 0:
                agg["vwap_sell_value"] += sell_val
                agg["vwap_sell_lot"] += sell_lot
            agg["dates"].add(d_str)

    # ── MODUL 1: Foreign Cost Basis & Inventory Tracker ──────────────────────
    cum_foreign_net: list[float] = []
    foreign_vwap: list[float | None] = []
    run_net = 0.0
    cum_buy_val = 0.0
    cum_buy_shares = 0.0
    total_buy_val = 0.0
    total_buy_lot = 0.0
    total_sell_val = 0.0
    total_sell_lot = 0.0
    total_vwap_buy_val = 0.0
    total_vwap_buy_lot = 0.0
    total_vwap_sell_val = 0.0
    total_vwap_sell_lot = 0.0

    for d_str, fnet in zip(dates, foreign_net):
        run_net += fnet
        cum_foreign_net.append(round(run_net, 2))
        b_val = foreign_daily_buy_val[d_str]
        b_lot = foreign_daily_buy_lot[d_str]
        cum_buy_val += b_val
        cum_buy_shares += b_lot * 100.0
        if cum_buy_shares > 0 and cum_buy_val > 0:
            vwap_val = cum_buy_val / cum_buy_shares
            foreign_vwap.append(round(vwap_val, 2) if math.isfinite(vwap_val) else None)
        else:
            foreign_vwap.append(None)

    for agg in foreign_broker_agg.values():
        total_buy_val += agg["buy_value"]
        total_buy_lot += agg["buy_lot"]
        total_sell_val += agg["sell_value"]
        total_sell_lot += agg["sell_lot"]
        total_vwap_buy_val += agg["vwap_buy_value"]
        total_vwap_buy_lot += agg["vwap_buy_lot"]
        total_vwap_sell_val += agg["vwap_sell_value"]
        total_vwap_sell_lot += agg["vwap_sell_lot"]

    avg_buy_price = (
        round(total_vwap_buy_val / (total_vwap_buy_lot * 100.0), 2)
        if total_vwap_buy_lot > 0 and total_vwap_buy_val > 0
        else 0.0
    )
    avg_sell_price = (
        round(total_vwap_sell_val / (total_vwap_sell_lot * 100.0), 2)
        if total_vwap_sell_lot > 0 and total_vwap_sell_val > 0
        else 0.0
    )
    price_vs_vwap_pct = (
        round(((latest_close - avg_buy_price) / avg_buy_price) * 100.0, 2)
        if avg_buy_price > 0 and latest_close > 0
        else 0.0
    )
    total_net_value = sum(foreign_net)
    floating_pnl_pct: float | None = price_vs_vwap_pct if total_net_value > 0 else None
    total_net_lot = round((total_buy_lot - total_sell_lot), 2)
    peak_cum_net = max([0.0] + cum_foreign_net)
    if peak_cum_net > 0:
        retention_pct = round(max(0.0, min(100.0, (cum_foreign_net[-1] / peak_cum_net) * 100.0)), 1)
    else:
        retention_pct = 0.0

    if total_net_value < 0:
        position_status = "Distribusi / Net Sell"
    elif total_net_value == 0:
        position_status = "Netral / Seimbang"
    elif price_vs_vwap_pct >= 0:
        position_status = "Floating Profit"
    else:
        position_status = "Underwater (Rugi)"

    def _format_broker_entry(item: dict[str, Any]) -> dict[str, Any]:
        b_avg = (
            round(item["vwap_buy_value"] / (item["vwap_buy_lot"] * 100.0), 2)
            if item["vwap_buy_lot"] > 0 and item["vwap_buy_value"] > 0
            else 0.0
        )
        s_avg = (
            round(item["vwap_sell_value"] / (item["vwap_sell_lot"] * 100.0), 2)
            if item["vwap_sell_lot"] > 0 and item["vwap_sell_value"] > 0
            else 0.0
        )
        if item["net_value"] > 0:
            pnl: float | None = (
                round(((latest_close - b_avg) / b_avg) * 100.0, 2)
                if b_avg > 0 and latest_close > 0
                else 0.0
            )
        else:
            pnl = None
        return {
            "broker_code": item["broker_code"],
            "broker_name": item["broker_name"],
            "net_value": round(item["net_value"], 2),
            "net_lot": round(item["net_lot"], 0),
            "buy_value": round(item["buy_value"], 2),
            "sell_value": round(item["sell_value"], 2),
            "avg_buy_price": b_avg,
            "avg_sell_price": s_avg,
            "floating_pnl_pct": pnl,
            "active_days": len(item["dates"]),
        }

    top_holders = [
        _format_broker_entry(x)
        for x in sorted(
            (v for v in foreign_broker_agg.values() if v["net_value"] > 0),
            key=lambda v: v["net_value"],
            reverse=True,
        )[:5]
    ]
    top_sellers = [
        _format_broker_entry(x)
        for x in sorted(
            (v for v in foreign_broker_agg.values() if v["net_value"] < 0),
            key=lambda v: v["net_value"],
        )[:5]
    ]

    cost_basis = {
        "latest_close": round(latest_close, 2),
        "avg_buy_price": avg_buy_price,
        "avg_sell_price": avg_sell_price,
        "floating_pnl_pct": floating_pnl_pct,
        "price_vs_vwap_pct": price_vs_vwap_pct,
        "total_net_value": round(total_net_value, 2),
        "total_net_lot": total_net_lot,
        "peak_cum_net_value": round(peak_cum_net, 2),
        "inventory_retention_pct": retention_pct,
        "position_status": position_status,
        "top_holders": top_holders,
        "top_sellers": top_sellers,
    }

    # ── MODUL 2: Foreign Impact & Divergence Radar ───────────────────────────
    fp_badge = None
    fp_score = None
    avg_trans_10d = None
    te_part_map: dict[str, float] = {}
    try:
        sc_row = db.execute(
            text("""
                SELECT
                    screener_summary->>'fpBadge' AS fp_badge,
                    screener_summary->>'fpScoreLatest' AS fp_score,
                    screener_summary->>'avgTransValue10d' AS avg_trans_10d
                FROM terminal_engine.foreign_flow_screener
                WHERE ticker = :ticker
            """),
            {"ticker": tk},
        ).fetchone()
        if sc_row:
            fp_badge = str(sc_row.fp_badge) if sc_row.fp_badge else None
            fp_score = _finite_or_none(sc_row.fp_score)
            avg_trans_10d = _finite_or_none(sc_row.avg_trans_10d)

        te_rows = db.execute(
            text("""
                SELECT date_iso, partisipasi_asing
                FROM terminal_engine.foreign_flow_daily
                WHERE ticker = :ticker
                  AND date_iso >= :start_date
                  AND date_iso <= :end_date
                ORDER BY date_iso ASC
            """),
            {"ticker": tk, "start_date": start_date, "end_date": end_date},
        ).fetchall()
        for tr in te_rows:
            p_val = _finite_or_none(tr.partisipasi_asing)
            if p_val is not None:
                te_part_map[str(tr.date_iso)] = round(p_val, 2)
    except Exception:
        pass

    participation_series: list[float] = []
    for d_str, tv, pv in zip(dates, total_values, price_values):
        if d_str in te_part_map:
            participation_series.append(te_part_map[d_str])
        else:
            px_val = pv if pv > 0 else tv
            if px_val > 0:
                est_part = min(100.0, (foreign_daily_turnover[d_str] / (2.0 * px_val)) * 100.0)
                participation_series.append(round(est_part, 2))
            else:
                participation_series.append(0.0)

    avg_participation_pct = (
        round(sum(participation_series) / len(participation_series), 2)
        if participation_series
        else 0.0
    )

    if not fp_badge:
        if avg_participation_pct >= 30.0:
            fp_badge = "HFP"
        elif avg_participation_pct >= 10.0:
            fp_badge = "MFP"
        else:
            fp_badge = "LFP"

    ret_pairs_x: list[float] = []
    ret_pairs_y: list[float] = []
    for idx in range(1, len(closes)):
        if closes[idx - 1] > 0 and closes[idx] > 0:
            daily_ret = (closes[idx] - closes[idx - 1]) / closes[idx - 1]
            denom = price_values[idx] if price_values[idx] > 0 else total_values[idx]
            flow_norm = (foreign_net[idx] / denom) if denom > 0 else foreign_net[idx]
            ret_pairs_x.append(flow_norm)
            ret_pairs_y.append(daily_ret)
    foreign_price_corr = max(-1.0, min(1.0, _compute_pearson(ret_pairs_x, ret_pairs_y)))
    price_change_pct = (
        round(((closes[-1] - closes[0]) / closes[0]) * 100.0, 2)
        if closes and closes[0] > 0
        else 0.0
    )

    buy_days = sum(1 for x in foreign_net if x > 0)
    sell_days = sum(1 for x in foreign_net if x < 0)
    consistency_pct = round((max(buy_days, sell_days) / len(foreign_net)) * 100.0, 1)

    streak_days = 0
    for x in reversed(foreign_net):
        if x > 0 and streak_days >= 0:
            streak_days += 1
        elif x < 0 and streak_days <= 0:
            streak_days -= 1
        else:
            break

    abs_sum = sum(abs(x) for x in foreign_net)
    max_single_day_abs = max((abs(x) for x in foreign_net), default=0.0)
    max_single_day_share = (
        round((max_single_day_abs / abs_sum) * 100.0, 1)
        if abs_sum > 0
        else 0.0
    )
    crossing_warning = bool(
        abs_sum > 0
        and len(foreign_net) >= 10
        and max_single_day_share > 45.0
        and max_single_day_abs >= 1_000_000_000.0
    )

    div_state, div_label, div_tone, div_summary = _evaluate_divergence(
        price_change_pct, total_net_value, total_turnover_window=sum(total_values)
    )

    f_arr = np.asarray(foreign_net, dtype=float)
    std_val = float(np.std(f_arr))
    zscore = float((f_arr[-1] - float(np.mean(f_arr))) / std_val) if std_val > 0 else 0.0
    if not math.isfinite(zscore):
        zscore = 0.0

    impact_divergence = {
        "divergence_state": div_state,
        "divergence_label": div_label,
        "divergence_tone": div_tone,
        "summary_text": div_summary,
        "foreign_power_badge": fp_badge,
        "foreign_power_score": round(fp_score, 1) if fp_score is not None else None,
        "avg_trans_10d_m": round(avg_trans_10d, 2) if avg_trans_10d is not None else None,
        "avg_participation_pct": avg_participation_pct,
        "foreign_price_corr": foreign_price_corr,
        "price_change_pct": price_change_pct,
        "net_flow_window": round(total_net_value, 2),
        "buy_days": buy_days,
        "sell_days": sell_days,
        "total_days": len(foreign_net),
        "streak_days": streak_days,
        "consistency_pct": consistency_pct,
        "max_single_day_share_pct": max_single_day_share,
        "crossing_warning": crossing_warning,
    }

    # ── MODUL 3: Foreign vs Local Inst vs Retail Tug-of-War ──────────────────
    cp_foreign_series: list[float] = []
    cp_local_inst_series: list[float] = []
    cp_retail_series: list[float] = []
    cum_cp_foreign: list[float] = []
    cum_cp_local_inst: list[float] = []
    cum_cp_retail: list[float] = []
    acc_f = acc_li = acc_r = 0.0

    for d_str in dates:
        row_cp = cp_daily[d_str]
        f_v = round(row_cp["foreign"], 2)
        li_v = round(row_cp["local_inst"], 2)
        r_v = round(row_cp["retail"], 2)
        cp_foreign_series.append(f_v)
        cp_local_inst_series.append(li_v)
        cp_retail_series.append(r_v)
        acc_f += f_v
        acc_li += li_v
        acc_r += r_v
        cum_cp_foreign.append(round(acc_f, 2))
        cum_cp_local_inst.append(round(acc_li, 2))
        cum_cp_retail.append(round(acc_r, 2))

    matchup_verdict, matchup_tone = _evaluate_counterparty_verdict(acc_f, acc_li, acc_r)
    hhi_score = compute_foreign_hhi([v["net_value"] for v in foreign_broker_agg.values()])
    if not math.isfinite(hhi_score):
        hhi_score = 0.0
    heatmap_data = compute_broker_heatmap(micro_rows_asing, top_n=15)

    counterparty = {
        "dates": dates,
        "foreign_net": cp_foreign_series,
        "local_inst_net": cp_local_inst_series,
        "retail_net": cp_retail_series,
        "cum_foreign": cum_cp_foreign,
        "cum_local_inst": cum_cp_local_inst,
        "cum_retail": cum_cp_retail,
        "totals": {
            "foreign": round(acc_f, 2),
            "local_inst": round(acc_li, 2),
            "retail": round(acc_r, 2),
            "unreported_residual": round(-(acc_f + acc_li + acc_r), 2),
        },
        "matchup_verdict": matchup_verdict,
        "matchup_tone": matchup_tone,
        "foreign_hhi": round(hhi_score, 4),
    }

    # ── MODUL 4: KSEI Reality Check & T5 >1% ─────────────────────────────────
    ksei_history: list[dict[str, Any]] = []
    t5_recent: list[dict[str, Any]] = []
    try:
        ksei_rows = db.execute(
            text("""
                SELECT period_date, pct_asing, pct_asing_gt1, pct_asing_lt1,
                       pct_ritel_pure, pct_local_institution
                FROM ownership_staging.v_composition_ksei_normalized
                WHERE ticker = :ticker
                ORDER BY period_date DESC
                LIMIT 6
            """),
            {"ticker": tk},
        ).fetchall()
        for kr in reversed(ksei_rows):
            ksei_history.append({
                "period_date": str(kr.period_date),
                "pct_asing": round(_finite(kr.pct_asing), 2),
                "pct_asing_gt1": round(_finite(kr.pct_asing_gt1), 2),
                "pct_asing_lt1": round(_finite(kr.pct_asing_lt1), 2),
                "pct_ritel_pure": round(_finite(kr.pct_ritel_pure), 2),
                "pct_local_institution": round(_finite(kr.pct_local_institution), 2),
            })

        t5_rows = db.execute(
            text("""
                SELECT movement_date, investor_name, broker, action, change_lot, value_m, price
                FROM ownership_staging.v_t5_transactions
                WHERE ticker = :ticker
                ORDER BY movement_date DESC
                LIMIT 8
            """),
            {"ticker": tk},
        ).fetchall()
        for tr in t5_rows:
            t5_recent.append({
                "date": str(tr.movement_date),
                "investor_name": str(tr.investor_name or "-"),
                "broker": str(tr.broker or "-"),
                "action": str(tr.action or "-"),
                "change_lot": round(_finite(tr.change_lot), 0),
                "value_m": round(_finite(tr.value_m), 2),
                "price": round(_finite(tr.price), 0),
            })
    except Exception:
        pass

    latest_ksei = ksei_history[-1] if ksei_history else None
    delta_1m_pp = (
        round(ksei_history[-1]["pct_asing"] - ksei_history[-2]["pct_asing"], 2)
        if len(ksei_history) >= 2
        else None
    )
    delta_3m_pp = (
        round(ksei_history[-1]["pct_asing"] - ksei_history[-4]["pct_asing"], 2)
        if len(ksei_history) >= 4
        else None
    )

    if delta_1m_pp is None or total_net_value == 0:
        alignment_status = "Data KSEI Terbatas"
    elif abs(delta_1m_pp) < 0.05:
        alignment_status = "KSEI Relatif Stabil"
    elif (total_net_value > 0 and delta_1m_pp > 0) or (total_net_value < 0 and delta_1m_pp < 0):
        alignment_status = "Searah (Konfirmasi KSEI)"
    else:
        alignment_status = "Divergen (Rotasi/Arbitrase Broker)"

    ksei_reality = {
        "latest_period": latest_ksei["period_date"] if latest_ksei else None,
        "latest_pct_asing": latest_ksei["pct_asing"] if latest_ksei else None,
        "pct_asing_gt1": latest_ksei["pct_asing_gt1"] if latest_ksei else None,
        "pct_asing_lt1": latest_ksei["pct_asing_lt1"] if latest_ksei else None,
        "latest_pct_ritel_pure": latest_ksei["pct_ritel_pure"] if latest_ksei else None,
        "delta_1m_pp": delta_1m_pp,
        "delta_3m_pp": delta_3m_pp,
        "alignment_status": alignment_status,
        "history": ksei_history,
        "t5_recent": t5_recent,
    }

    return {
        "ticker": tk,
        "company": {
            "name": company_name,
            "group": group_name,
            "sector": sector_name or "-",
        },
        "lookback_days": lookback_days,
        "latest_date": dates[-1],
        "features": {
            "foreign_hhi": round(hhi_score, 4),
            "foreign_zscore": round(zscore, 2),
            "foreign_power_badge": fp_badge,
            "foreign_power_score": impact_divergence["foreign_power_score"],
            "foreign_avg_cost": avg_buy_price,
            "floating_pnl_pct": floating_pnl_pct,
            "divergence_state": div_state,
            "streak_days": streak_days,
        },
        "timeseries": {
            "dates": dates,
            "close_prices": closes,
            "foreign_net": foreign_net,
            "cum_foreign_net": cum_foreign_net,
            "foreign_vwap": foreign_vwap,
            "participation_pct": participation_series,
        },
        "models": {
            "broker_heatmap": heatmap_data,
        },
        "cost_basis": cost_basis,
        "impact_divergence": impact_divergence,
        "counterparty": counterparty,
        "ksei_reality": ksei_reality,
    }
