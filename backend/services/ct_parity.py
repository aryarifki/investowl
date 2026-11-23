"""Creative Trader behaviour parity for ownership research.

This module is read-only and operates exclusively on the quarantined
``ct_baseline`` schema. It intentionally keeps the signal pipeline untouched.

The public entry points are:

- :func:`search_investors`
- :func:`investor_detail`
- :func:`explorer`

All calculations mirror the Creative Trader snapshot semantics documented in
``/root/ct-recon/docs/07-spesifikasi-perhitungan.md``.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Iterable, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from services import ct_baseline as ct

ID_MONTH_ABBR = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "mei": 5,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "agu": 8,
    "ags": 8,
    "aug": 8,
    "sep": 9,
    "okt": 10,
    "oct": 10,
    "nov": 11,
    "des": 12,
    "dec": 12,
}

ID_MONTH_FULL = (
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)

TYPE_FULL = {
    "ID": "Individual",
    "CP": "Corporate",
    "MF": "Mutual Fund",
    "SC": "Securities Company",
    "IS": "Insurance",
    "PF": "Pension Fund",
    "FD": "Foundation",
    "IB": "Financial Institution",
}

INVESTOR_TYPE_OPTIONS_LOCAL = ("ID", "CP", "IB", "OTHER")
INVESTOR_TYPE_OPTIONS_FOREIGN = ("CP", "IB", "ID", "MF", "OTHER")
INVESTOR_SIG_CODES_LOCAL = {"ID", "CP", "IB"}
INVESTOR_SIG_CODES_FOREIGN = {"CP", "IB", "ID", "MF"}

OWNERSHIP_RANGES = (">10", "5-10", "1-5", "<1")
SID_RANGES = ("<1", "1-3", "3-10", ">10")
VALUE_RANGES = ("<5M", "5-100M", ">100M")
MKTCAP_TIERS = ("micro", "small", "midsmall", "mid", "big")
RETAIL_RANGES = ("<1", "1-3", "3-5")
PORTFOLIO_RANGES = ("<3", "3-10", ">10")

MKTCAP_LABELS = {
    "micro": "Micro Cap (<300 M)",
    "small": "Small Cap (300 M - 1 T)",
    "midsmall": "Mid-Small Cap (1 T - 5 T)",
    "mid": "Mid Cap (5 T - 50 T)",
    "big": "Big Cap (>50 T)",
}

STOCK_ADVANCED_LABELS = {
    "naikPorsi": "Big Player Menambah Porsi Bulan Ini",
    "aktifBeli": "Pembelian Aktif oleh Big Player",
    "buyback": "Emiten Buyback Bulan Ini",
    "mayoritas": "Pemegang Saham Mayoritas Menambah Porsi",
    "baru": "Masuknya Big Player Baru Bulan Ini",
    "retailTurun": "Kepemilikan Retail Menurun",
    "hiddenNaik": "Hidden Big Player Meningkat",
    "foreignNaik": "Kepemilikan Foreign Meningkat",
    "masukFlat": "Big Player Masuk (Harga Belum Naik Signifikan)",
    "foreign3Bulan": "Foreign Naik 3 Bulan Beruntun",
    "retail3Bulan": "Retail Keluar 3 Bulan Beruntun",
    "sid3Turun": "SID Turun 3 Bulan Beruntun",
    "sid3Naik": "SID Naik 3 Bulan Beruntun",
    "retailRendah": "Kepemilikan Retail Rendah",
}

INVESTOR_ADVANCED_LABELS = {
    "portofolioNaik": "Portofolio Investor Naik Bulan Ini",
    "portofolioTurun": "Portofolio Investor Turun Bulan Ini",
    "investorAktif": "Investor Aktif Bertransaksi Sebulan Terakhir",
    "investorNambah": "Investor Menambah Porsi Sebulan Terakhir",
}

CONDITION_LABELS = {
    "bertambah": "Net Buy / Bertambah",
    "berkurang": "Net Sell / Berkurang",
    "sidNaik": "SID Bertambah",
    "sidTurun": "SID Berkurang",
    **STOCK_ADVANCED_LABELS,
    **INVESTOR_ADVANCED_LABELS,
}


def _f(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _round(value: Any, digits: int = 4) -> Optional[float]:
    if value is None:
        return None
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def _clean(value: Any) -> str:
    return str(value or "").strip()


def normalize_for_match(value: Any) -> str:
    return " ".join(_clean(value).lower().replace(",", "").replace(".", "").split())


def normalize_company(value: Any) -> str:
    import re

    text_value = _clean(value).upper()
    text_value = re.sub(r"\(PERSERO\)", " ", text_value)
    text_value = re.sub(r"\bTBK\b", " ", text_value)
    text_value = re.sub(r"\bPT\b", " ", text_value)
    text_value = re.sub(r"[.,]", " ", text_value)
    return " ".join(text_value.split())


def _month_index(value: Any) -> Optional[int]:
    parts = _clean(value).split()
    if len(parts) < 2:
        return None
    return ID_MONTH_ABBR.get(parts[1].lower())


def _parse_full_date(value: Any) -> Optional[date]:
    parts = _clean(value).split()
    if len(parts) < 3:
        return None
    try:
        day = int(parts[0])
    except ValueError:
        return None
    month = None
    for index, name in enumerate(ID_MONTH_FULL, start=1):
        if name.lower() == parts[1].lower():
            month = index
            break
    try:
        year = int(parts[2])
    except ValueError:
        return None
    if month is None:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _add_month(value: date) -> date:
    if value.month == 12:
        return date(value.year + 1, 1, 1)
    return date(value.year, value.month + 1, 1)


def _gl_month_label(meta: dict[str, Any]) -> str:
    disclosure = _parse_full_date(meta.get("date_jun"))
    if not disclosure:
        return _clean(meta.get("date_jun")).replace("30 ", "")
    next_month = _add_month(disclosure)
    return f"{ID_MONTH_FULL[next_month.month - 1]} {next_month.year}"


def _row_delta_pct(row: dict[str, Any]) -> float:
    status = _clean(row.get("status")).lower()
    pct_jun = _f(row.get("pct_jun"))
    pct_mei = _f(row.get("pct_mei"))
    if status == "new":
        return pct_jun
    if status == "out":
        return -pct_mei
    return pct_jun - pct_mei


def _bucket_pct(abs_value: float) -> str:
    if abs_value > 10:
        return ">10"
    if abs_value >= 5:
        return "5-10"
    if abs_value >= 1:
        return "1-5"
    return "<1"


def _bucket_sid_pct(abs_value: float) -> str:
    if abs_value > 10:
        return ">10"
    if abs_value >= 3:
        return "3-10"
    if abs_value >= 1:
        return "1-3"
    return "<1"


def _bucket_value(abs_value: float) -> str:
    if abs_value > 100:
        return ">100M"
    if abs_value >= 5:
        return "5-100M"
    return "<5M"


def _bucket_mktcap(value: Optional[float]) -> Optional[str]:
    if value is None or value <= 0:
        return None
    if value < 300:
        return "micro"
    if value < 1000:
        return "small"
    if value < 5000:
        return "midsmall"
    if value < 50000:
        return "mid"
    return "big"


def _bucket_retail(value: float) -> str:
    if value < 1:
        return "<1"
    if value < 3:
        return "1-3"
    return "3-5"


def _bucket_portfolio(abs_pct: float) -> str:
    if abs_pct < 3:
        return "<3"
    if abs_pct < 10:
        return "3-10"
    return ">10"


def _pass_mktcap(entry: dict[str, Any], tier: str) -> bool:
    bucket = _bucket_mktcap(entry.get("mktcap_b"))
    return bucket is not None and bucket == tier


def _pct_history_delta(
    entry: dict[str, Any], metric: str, month_keys: list[str]
) -> Optional[dict[str, float]]:
    if len(month_keys) < 2:
        return None
    history = entry.get("pct_history") or {}
    last_key, prev_key = month_keys[-1], month_keys[-2]
    last = (history.get(last_key) or {}).get(metric)
    prev = (history.get(prev_key) or {}).get(metric)
    if last is None or prev is None:
        return None
    return {"delta": _f(last) - _f(prev), "latest": _f(last)}


def _pct_history_trend3(
    entry: dict[str, Any], metric: str, month_keys: list[str]
) -> Optional[dict[str, Any]]:
    if len(month_keys) < 4:
        return None
    history = entry.get("pct_history") or {}
    keys = month_keys[-4:]
    values = []
    for key in keys:
        value = (history.get(key) or {}).get(metric)
        if value is None:
            return None
        values.append(_f(value))
    rising = values[0] < values[1] < values[2] < values[3]
    falling = values[0] > values[1] > values[2] > values[3]
    return {
        "rising": rising,
        "falling": falling,
        "delta": values[3] - values[0],
        "latest": values[3],
    }


def _sid_trend3(
    entry_sid: dict[str, int], periods: list[str]
) -> Optional[dict[str, Any]]:
    if len(periods) < 4:
        return None
    keys = periods[-4:]
    values = []
    for key in keys:
        value = entry_sid.get(key)
        if value is None or value <= 0:
            return None
        values.append(int(value))
    rising = values[0] < values[1] < values[2] < values[3]
    falling = values[0] > values[1] > values[2] > values[3]
    return {
        "rising": rising,
        "falling": falling,
        "delta_pct": (values[3] / values[0] - 1) * 100,
        "diff": values[3] - values[0],
        "latest": values[3],
    }


def _investor_lf(holdings: list[dict[str, Any]]) -> str:
    for row in holdings:
        lf = _clean(row.get("lf"))
        if lf:
            return lf
    return ""


def _lf_label(lf: str) -> str:
    parts = _clean(lf).split()
    if len(parts) < 2:
        return lf
    return f"{parts[0]} {TYPE_FULL.get(parts[1], parts[1])}"


def _investor_type_parts(lf: str) -> Optional[tuple[str, str]]:
    parts = _clean(lf).split()
    if len(parts) < 2:
        return None
    return parts[0], parts[1]


def _pass_investor_type(
    lf: str, origin: str, selected_types: set[str]
) -> bool:
    local_all = set(INVESTOR_TYPE_OPTIONS_LOCAL).issubset(selected_types)
    foreign_all = set(INVESTOR_TYPE_OPTIONS_FOREIGN).issubset(selected_types)
    parts = _investor_type_parts(lf)
    if not parts:
        # CT keeps both type groups selected in its UI state. A missing label
        # therefore passes when every type of the active origin is selected.
        active_options = (
            INVESTOR_TYPE_OPTIONS_LOCAL
            if origin == "Local"
            else INVESTOR_TYPE_OPTIONS_FOREIGN
        )
        return set(active_options).issubset(selected_types)
    type_origin, code = parts
    if type_origin != origin:
        return False
    significant = (
        INVESTOR_SIG_CODES_LOCAL if type_origin == "Local" else INVESTOR_SIG_CODES_FOREIGN
    )
    category = code if code in significant else "OTHER"
    if type_origin == "Local" and not local_all and category not in selected_types:
        return False
    if type_origin == "Foreign" and not foreign_all and category not in selected_types:
        return False
    return True


def _parse_set(value: Optional[str], allowed: Iterable[str], default: set[str]) -> set[str]:
    if value is None or not _clean(value):
        return set(default)
    items = {item.strip() for item in value.split(",") if item.strip()}
    allowed_set = set(allowed)
    invalid = items - allowed_set
    if invalid:
        raise ValueError(f"Nilai filter tidak dikenal: {', '.join(sorted(invalid))}")
    return items


def _t5_date(row: dict[str, Any], year: int) -> Optional[date]:
    month = row.get("month_num")
    day = row.get("day_num")
    if month and day:
        try:
            return date(year, int(month), int(day))
        except ValueError:
            return None
    parsed = _parse_full_date(row.get("date"))
    if parsed:
        return parsed
    return None


def _t5_payload(row: dict[str, Any], ticker: Optional[str] = None) -> dict[str, Any]:
    return {
        "ticker": ticker or row.get("ticker"),
        "date": row.get("date"),
        "broker": row.get("broker"),
        "name": row.get("name"),
        "action": row.get("action"),
        "change_lot": _round(row.get("change_lot"), 4),
        "value_m": _round(row.get("value_m"), 4),
        "lot_after": _round(row.get("lot_after"), 4),
        "pct_juli": _round(row.get("pct_juli"), 4),
    }


def load_context(db: Session) -> Optional[dict[str, Any]]:
    """Load the CT snapshot into compact, read-only indexes."""
    if not ct.ct_available(db):
        return None

    snapshot = ct.snapshot_meta(db) or {}
    meta = snapshot.get("meta") or {}
    pct_months = meta.get("pct_months") or []
    month_keys = [
        str(item.get("key"))
        for item in pct_months
        if isinstance(item, dict) and item.get("key")
    ]
    month_labels = {
        str(item.get("key")): str(item.get("label") or item.get("key"))
        for item in pct_months
        if isinstance(item, dict) and item.get("key")
    }

    now_date = _parse_full_date(meta.get("last_update_date")) or _parse_full_date(
        meta.get("date_jun")
    ) or date.today()
    disclosure_date = _parse_full_date(meta.get("date_jun"))

    tickers: dict[str, dict[str, Any]] = {}
    for row in db.execute(
        text(
            f"""
            SELECT ticker, issuer, konglo, badge, free_float, mktcap_b,
                   sec_num, price, sl_ribu_lot, pct_sl, badges
            FROM {ct.SCHEMA}.ticker_meta
            """
        )
    ).fetchall():
        tickers[str(row[0]).upper()] = {
            "ticker": str(row[0]).upper(),
            "issuer": row[1] or str(row[0]).upper(),
            "konglo": row[2] if row[2] != "-" else None,
            "badge": row[3],
            "badges": list(row[10]) if row[10] is not None else ([row[3]] if row[3] else []),
            "free_float": _round(row[4]),
            "mktcap_b": _round(row[5]),
            "sec_num": _round(row[6]),
            "price": _round(row[7]),
            "sl_ribu_lot": _round(row[8]),
            "pct_sl": _round(row[9]),
            "rows": [],
            "pct_history": {},
            "sid": {},
        }

    for row in db.execute(
        text(
            f"""
            SELECT ticker, name, lf, sl_mei, pct_mei, sl_jun, pct_jun, status
            FROM {ct.SCHEMA}.holders
            ORDER BY ticker, COALESCE(pct_jun, pct_mei) DESC NULLS LAST, name
            """
        )
    ).fetchall():
        ticker = str(row[0]).upper()
        entry = tickers.get(ticker)
        if not entry:
            continue
        entry["rows"].append(
            {
                "ticker": ticker,
                "name": _clean(row[1]),
                "lf": _clean(row[2]),
                "sl_mei": _round(row[3]),
                "pct_mei": _round(row[4]),
                "sl_jun": _round(row[5]),
                "pct_jun": _round(row[6]),
                "status": _clean(row[7]).lower() or "both",
            }
        )

    for row in db.execute(
        text(
            f"""
            SELECT ticker, month_key, month_index, pct_asing, pct_asing_lt1, pct_ritel
            FROM {ct.SCHEMA}.pct_history
            ORDER BY ticker, month_index ASC NULLS LAST, month_key ASC
            """
        )
    ).fetchall():
        ticker = str(row[0]).upper()
        entry = tickers.get(ticker)
        if not entry:
            continue
        entry["pct_history"][str(row[1])] = {
            "pct_asing": _round(row[3]),
            "pct_asing_lt1": _round(row[4]),
            "pct_ritel": _round(row[5]),
        }

    sid_periods: set[str] = set()
    for row in db.execute(
        text(
            f"""
            SELECT ticker, period, sid
            FROM {ct.SCHEMA}.sid_history
            ORDER BY ticker, period ASC
            """
        )
    ).fetchall():
        ticker = str(row[0]).upper()
        entry = tickers.get(ticker)
        if not entry:
            continue
        period = str(row[1])
        entry["sid"][period] = int(row[2])
        sid_periods.add(period)

    ohlc: dict[str, dict[str, Any]] = {}
    for row in db.execute(
        text(f"SELECT ticker, date, close FROM {ct.SCHEMA}.ohlc_latest")
    ).fetchall():
        ohlc[str(row[0]).upper()] = {
            "date": row[1].isoformat() if row[1] else None,
            "close": _round(row[2]),
        }

    t5_by_ticker: dict[str, list[dict[str, Any]]] = {ticker: [] for ticker in tickers}
    t5_by_name: dict[str, list[dict[str, Any]]] = {}
    for row in db.execute(
        text(
            f"""
            SELECT ticker, sort_order, date_label, day_num, month_num, broker,
                   name, action, change_lot, value_m, lot_after, pct_juli
            FROM {ct.SCHEMA}.t5_transactions
            ORDER BY month_num DESC NULLS LAST, day_num DESC NULLS LAST,
                     ticker ASC, sort_order ASC
            """
        )
    ).fetchall():
        ticker = str(row[0]).upper()
        item = {
            "ticker": ticker,
            "sort_order": int(row[1] or 0),
            "date": row[2],
            "day_num": int(row[3]) if row[3] is not None else None,
            "month_num": int(row[4]) if row[4] is not None else None,
            "broker": row[5],
            "name": _clean(row[6]),
            "action": _clean(row[7]).upper(),
            "change_lot": _round(row[8]),
            "value_m": _round(row[9]),
            "lot_after": _round(row[10]),
            "pct_juli": _round(row[11]),
        }
        t5_by_ticker.setdefault(ticker, []).append(item)
        if item["name"]:
            t5_by_name.setdefault(item["name"], []).append(item)

    investor_holdings: dict[str, list[dict[str, Any]]] = {}
    for row in db.execute(
        text(
            f"""
            SELECT name, ticker, issuer, lf, sl_mei, pct_mei, sl_jun, pct_jun, status
            FROM {ct.SCHEMA}.investor_holdings
            -- Preserve Creative Trader's by_investor order. The importer inserts
            -- rows in that order, and CT uses the first row's lf for type filters
            -- and renders portfolio rows in this same order.
            ORDER BY ctid
            """
        )
    ).fetchall():
        name = _clean(row[0])
        if not name:
            continue
        investor_holdings.setdefault(name, []).append(
            {
                "name": name,
                "ticker": str(row[1]).upper(),
                "issuer": row[2],
                "lf": _clean(row[3]),
                "sl_mei": _round(row[4]),
                "pct_mei": _round(row[5]),
                "sl_jun": _round(row[6]),
                "pct_jun": _round(row[7]),
                "status": _clean(row[8]).lower() or "both",
            }
        )

    investor_index: dict[str, float] = {}
    for row in db.execute(
        text(f"SELECT name, total FROM {ct.SCHEMA}.investor_index")
    ).fetchall():
        name = _clean(row[0])
        if name:
            investor_index[name] = _f(row[1])

    if not month_keys:
        month_keys = sorted(
            {
                key
                for entry in tickers.values()
                for key in entry["pct_history"].keys()
            }
        )
    if not month_labels:
        month_labels = {key: key for key in month_keys}

    month_prev = _clean(meta.get("month_prev")) or (
        month_labels.get(month_keys[-2], "") if len(month_keys) >= 2 else ""
    )
    month_curr = _clean(meta.get("month_curr")) or (
        month_labels.get(month_keys[-1], "") if month_keys else ""
    )

    max_t5_date: Optional[date] = None
    for row_list in t5_by_ticker.values():
        for tx in row_list:
            tx_date = _t5_date(tx, now_date.year)
            if tx_date and (max_t5_date is None or tx_date > max_t5_date):
                max_t5_date = tx_date
    t5_anchor_date = min(now_date, max_t5_date) if max_t5_date else now_date
    gl_ref_date = _add_month(disclosure_date) if disclosure_date else t5_anchor_date

    return {
        "meta": meta,
        "month_keys": month_keys,
        "month_labels": month_labels,
        "month_prev": month_prev,
        "month_curr": month_curr,
        "last_update_date": meta.get("last_update_date"),
        "gl_month": _gl_month_label(meta),
        "now_date": now_date,
        "t5_anchor_date": t5_anchor_date,
        "gl_year": gl_ref_date.year,
        "gl_month_num": gl_ref_date.month,
        "disclosure_date": disclosure_date,
        "year": now_date.year,
        "tickers": tickers,
        "sid_periods": sorted(sid_periods),
        "ohlc": ohlc,
        "t5_by_ticker": t5_by_ticker,
        "t5_by_name": t5_by_name,
        "investor_holdings": investor_holdings,
        "investor_index": investor_index,
    }


def _lookup_investor(
    context: dict[str, Any], name: str
) -> Optional[tuple[str, list[dict[str, Any]]]]:
    holdings = context["investor_holdings"]
    if name in holdings:
        return name, holdings[name]
    lowered = name.lower()
    for candidate, rows in holdings.items():
        if candidate.lower() == lowered:
            return candidate, rows
    return None


def investor_gl(
    context: dict[str, Any], name: str, holdings: list[dict[str, Any]]
) -> Optional[dict[str, Any]]:
    """Peak-capital G/L, mirroring Creative Trader's GL-month T5 semantics."""
    gl_year = context["gl_year"]
    gl_month_num = context["gl_month_num"]
    year = context["year"]
    tickers = context["tickers"]
    ohlc = context["ohlc"]
    t5_by_ticker = context["t5_by_ticker"]
    t5_by_name = context["t5_by_name"]
    name_lower = _clean(name).lower()

    modal = 0.0
    modal_awal = 0.0
    shares_now = 0.0
    market_now = 0.0
    has_data = False
    month_txs: list[dict[str, Any]] = []
    seen_tickers: set[str] = set()

    for row in holdings:
        ticker = str(row.get("ticker") or "").upper()
        seen_tickers.add(ticker)
        entry = tickers.get(ticker) or {}
        price_last = entry.get("price")
        latest = ohlc.get(ticker) or {}
        close = latest.get("close")
        price_now = close if close is not None and _f(close) >= 1 else price_last
        if not price_last or price_now is None:
            continue

        base_shares = 0.0 if _clean(row.get("status")).lower() == "out" else _f(row.get("sl_jun"))
        base_modal = base_shares * _f(price_last)
        modal += base_modal
        modal_awal += base_modal
        shares = base_shares

        for tx in t5_by_ticker.get(ticker, []):
            if _clean(tx.get("name")).lower() != name_lower:
                continue
            tx_date = _t5_date(tx, year)
            if (
                not tx_date
                or tx_date.month != gl_month_num
                or tx_date.year != gl_year
            ):
                continue
            change_shares = _f(tx.get("change_lot")) * 100.0
            shares += change_shares
            value_rp = _f(tx.get("value_m")) * 1_000_000_000.0
            is_buy = change_shares >= 0
            modal += value_rp if is_buy else -value_rp
            month_txs.append({"date": tx_date, "value_rp": value_rp, "is_buy": is_buy})

        shares_now += shares
        market_now += shares * _f(price_now)
        has_data = True

    # Include T5 transactions on tickers not yet listed in investor_holdings
    inv_t5_rows = list(t5_by_name.get(name, []))
    if not inv_t5_rows:
        for cand_name, cand_rows in t5_by_name.items():
            if cand_name.lower() == name_lower:
                inv_t5_rows = list(cand_rows)
                break
    extra_by_ticker: dict[str, list[dict[str, Any]]] = {}
    for tx in inv_t5_rows:
        tk = str(tx.get("ticker") or "").upper()
        if not tk or tk in seen_tickers:
            continue
        tx_date = _t5_date(tx, year)
        if not tx_date or tx_date.month != gl_month_num or tx_date.year != gl_year:
            continue
        extra_by_ticker.setdefault(tk, []).append({**tx, "_tx_date": tx_date})

    for tk, txs in extra_by_ticker.items():
        entry = tickers.get(tk) or {}
        latest = ohlc.get(tk) or {}
        close = latest.get("close")
        price_now = close if close is not None and _f(close) >= 1 else entry.get("price")
        if price_now is None:
            continue
        shares = 0.0
        for tx in txs:
            change_shares = _f(tx.get("change_lot")) * 100.0
            shares += change_shares
            value_rp = _f(tx.get("value_m")) * 1_000_000_000.0
            is_buy = change_shares >= 0
            modal += value_rp if is_buy else -value_rp
            month_txs.append({"date": tx["_tx_date"], "value_rp": value_rp, "is_buy": is_buy})
        shares_now += shares
        market_now += shares * _f(price_now)
        has_data = True

    month_txs.sort(key=lambda item: item["date"])
    cash = 0.0
    min_cash = 0.0
    for tx in month_txs:
        cash += -tx["value_rp"] if tx["is_buy"] else tx["value_rp"]
        min_cash = min(min_cash, cash)

    peak_basis = modal_awal + abs(min_cash)
    if not has_data or peak_basis <= 0:
        return None

    gl = market_now - modal
    gl_pct = (gl / peak_basis * 100.0) if peak_basis > 0 else None
    return {
        "modal": modal,
        "modal_awal": modal_awal,
        "peak_basis": peak_basis,
        "market_now": market_now,
        "gl": gl,
        "gl_pct": gl_pct,
        "share_count": shares_now,
    }


def _investor_t5(name: str, context: dict[str, Any]) -> list[dict[str, Any]]:
    rows = list(context["t5_by_name"].get(name, []))
    if not rows:
        lowered = name.lower()
        for candidate, items in context["t5_by_name"].items():
            if candidate.lower() == lowered:
                rows = list(items)
                break
    rows.sort(key=lambda item: _clean(item.get("ticker")))
    rows.sort(
        key=lambda item: _t5_date(item, context["year"]) or date.min,
        reverse=True,
    )
    return rows


def _period_payload(context: dict[str, Any]) -> dict[str, Any]:
    return {
        "last_update_date": context["last_update_date"],
        "month_prev": context["month_prev"],
        "month_curr": context["month_curr"],
        "gl_month": context["gl_month"],
        "month_labels": context["month_labels"],
        "month_keys": context["month_keys"],
    }


def search_investors(
    db: Session, query: str = "", *, limit: int = 12
) -> dict[str, Any]:
    context = load_context(db)
    if not context:
        return {"query": query, "count": 0, "results": [], "source": "unavailable"}

    term = _clean(query).lower()
    names = set(context["investor_index"]) | set(context["investor_holdings"])
    results: list[dict[str, Any]] = []
    for name in names:
        if term and term not in name.lower():
            continue
        holdings = context["investor_holdings"].get(name) or []
        lf = _investor_lf(holdings)
        total_pct = sum(
            _f(row.get("pct_jun")) if row.get("pct_jun") is not None else _f(row.get("pct_mei"))
            for row in holdings
        )
        results.append(
            {
                "name": name,
                "lf": lf,
                "lf_label": _lf_label(lf),
                "ticker_count": len(holdings),
                "total_pct": round(total_pct, 4),
                "total": context["investor_index"].get(name),
                "in_index": name in context["investor_index"],
            }
        )

    results.sort(
        key=lambda item: (
            item["total"] is None,
            -_f(item["total"]),
            item["name"].lower(),
        )
    )
    limited = results[: max(1, min(int(limit), 100))]
    return {
        "query": query,
        "count": len(limited),
        "total_matches": len(results),
        "results": limited,
        "source": "ct_baseline",
        "period": _period_payload(context),
        "data_quality": {
            "ct_baseline": True,
            "includes_names_missing_from_index": any(
                not item["in_index"] for item in limited
            ),
            "notes": [
                "Autocomplete menggabungkan investor_index dan investor_holdings.",
                "Nama yang tidak ada di investor_index tetap dapat ditemukan.",
            ],
        },
    }


def investor_detail(db: Session, name: str) -> Optional[dict[str, Any]]:
    context = load_context(db)
    if not context:
        return None
    lookup = _lookup_investor(context, name)
    if not lookup:
        return None
    canonical_name, holdings = lookup

    total_value_m = 0.0
    buy_value_m = 0.0
    sell_value_m = 0.0
    buy_count = 0
    sell_count = 0
    enriched: list[dict[str, Any]] = []

    for row in holdings:
        ticker = str(row.get("ticker") or "").upper()
        meta = context["tickers"].get(ticker) or {}
        price = _f(meta.get("price"))
        status = _clean(row.get("status")).lower() or "both"
        sl_mei = _f(row.get("sl_mei"))
        sl_jun = _f(row.get("sl_jun"))
        diff = sl_jun - sl_mei
        value_m = (sl_jun * price / 1_000_000_000.0) if sl_jun and price else None

        if sl_jun and price:
            total_value_m += sl_jun * price / 1_000_000_000.0

        if diff > 0:
            buy_count += 1
            if price:
                buy_value_m += diff * price / 1_000_000_000.0
        elif diff < 0:
            sell_count += 1
            if price:
                sell_value_m += abs(diff) * price / 1_000_000_000.0

        enriched.append(
            {
                **row,
                "ticker": ticker,
                "issuer": row.get("issuer") or meta.get("issuer") or ticker,
                "price": price or None,
                "market_cap_b": meta.get("mktcap_b"),
                "value_m": _round(value_m, 4),
                "delta_lot": _round(diff / 100.0, 4),
                "delta_shares": _round(diff, 4),
                "delta_pct": _round(
                    (_f(row.get("pct_jun")) - _f(row.get("pct_mei"))), 4
                ),
                "is_treasury": normalize_company(row.get("name")) == normalize_company(row.get("issuer")),
            }
        )

    gl = investor_gl(context, canonical_name, holdings)
    transactions = [_t5_payload(row) for row in _investor_t5(canonical_name, context)]
    lf = _investor_lf(holdings)
    net_value_m = buy_value_m - sell_value_m

    notes = [
        "Portofolio, T5, dan G/L berasal dari baseline CT yang diisolasi di schema ct_baseline.",
        "G/L memakai basis peak-capital: modal awal + defisit kas terdalam pada transaksi bulan berjalan.",
        "Nilai transaksi bukan harga eksekusi; tidak ada biaya transaksi, pajak, atau dividen.",
    ]

    return {
        "name": canonical_name,
        "lf": lf,
        "lf_label": _lf_label(lf),
        "summary": {
            "ticker_count": len(holdings),
            "total_value_m": _round(total_value_m, 4),
            "gl_rp_m": _round(gl["gl"] / 1_000_000_000.0, 4) if gl else None,
            "gl_pct": _round(gl["gl_pct"], 4) if gl else None,
            "buy_value_m": _round(buy_value_m, 4),
            "buy_count": buy_count,
            "sell_value_m": _round(sell_value_m, 4),
            "sell_count": sell_count,
            "net_value_m": _round(net_value_m, 4),
            "peak_basis_m": _round(gl["peak_basis"] / 1_000_000_000.0, 4) if gl else None,
        },
        "period": _period_payload(context),
        "holdings": enriched,
        "transactions": transactions,
        "t5_summary": ct.t5_summary(transactions),
        "data_quality": {
            "periodized_holdings": True,
            "t5_transactions": bool(transactions),
            "gl": gl is not None,
            "market_cap": True,
            "ct_baseline": True,
            "notes": notes,
        },
    }


# ---------------------------------------------------------------------------
# Explorer
# ---------------------------------------------------------------------------


def _validate_condition(mode: str, category: str, condition: str) -> list[str]:
    if category == "kepemilikan":
        if mode == "stocks":
            valid = ["bertambah", "berkurang", "sidNaik", "sidTurun"]
        else:
            valid = ["bertambah", "berkurang"]
    elif category == "transaksi":
        valid = ["bertambah", "berkurang"]
    elif category == "advanced":
        valid = (
            list(STOCK_ADVANCED_LABELS)
            if mode == "stocks"
            else list(INVESTOR_ADVANCED_LABELS)
        )
    else:
        raise ValueError("Kategori explorer tidak dikenal")
    if condition not in valid:
        raise ValueError(f"Kondisi '{condition}' tidak valid untuk mode/kategori ini")
    return valid


def _sort_rows(
    rows: list[dict[str, Any]],
    sort: str,
    order: str,
    *,
    default: str,
    getters: dict[str, Any],
) -> list[dict[str, Any]]:
    key = _clean(sort) or default
    if key == "default":
        key = default
    if key not in getters:
        raise ValueError(f"Urutan '{sort}' tidak dikenal")
    getter = getters[key]
    reverse = _clean(order).lower() != "asc"

    def sort_key(row: dict[str, Any]) -> Any:
        value = getter(row)
        if isinstance(value, str):
            return value.lower()
        if isinstance(value, (int, float)):
            return float(value)
        return str(value)

    non_null = [row for row in rows if getter(row) is not None]
    nulls = [row for row in rows if getter(row) is None]
    non_null.sort(key=sort_key, reverse=reverse)
    return non_null + nulls


def _stock_common(entry: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    ticker = entry["ticker"]
    latest = context["ohlc"].get(ticker) or {}
    price = entry.get("price")
    close = latest.get("close")
    mtd = None
    if price and close is not None and _f(price) != 0:
        mtd = (_f(close) - _f(price)) / _f(price) * 100.0
    return {
        "ticker": ticker,
        "name": entry.get("issuer") or ticker,
        "issuer": entry.get("issuer") or ticker,
        "market_cap_b": _round(entry.get("mktcap_b"), 2),
        "price": _round(price, 4),
        "close": _round(close, 4),
        "mtd_pct": _round(mtd, 4),
        "badges": entry.get("badges") or [],
        "badge": entry.get("badge"),
        "conglomerate": entry.get("konglo"),
        "konglo": entry.get("konglo"),
    }


def _stock_sid_row(
    entry: dict[str, Any], context: dict[str, Any], condition: str
) -> Optional[dict[str, Any]]:
    periods = context["sid_periods"]
    if len(periods) < 2:
        return None
    prev_key, last_key = periods[-2], periods[-1]
    sid = entry.get("sid") or {}
    prev, last = sid.get(prev_key), sid.get(last_key)
    if prev is None or last is None or prev <= 0:
        return None
    net = (last / prev - 1.0) * 100.0
    if net == 0:
        return None
    if (net > 0) != (condition == "sidNaik"):
        return None
    return {
        **_stock_common(entry, context),
        "net_pct": _round(net, 4),
        "sid_change": int(last - prev),
        "sid": int(last),
        "sid_prev": int(prev),
        "period_prev": prev_key,
        "period_last": last_key,
    }


def _stock_ownership_row(
    entry: dict[str, Any], context: dict[str, Any], condition: str
) -> Optional[dict[str, Any]]:
    net = sum(_row_delta_pct(row) for row in entry.get("rows") or [])
    if net == 0:
        return None
    if (net > 0) != (condition == "bertambah"):
        return None
    return {
        **_stock_common(entry, context),
        "net_pct": _round(net, 4),
        "holder_count": len(entry.get("rows") or []),
    }


def _stock_transaction_row(
    entry: dict[str, Any], context: dict[str, Any], condition: str
) -> Optional[dict[str, Any]]:
    transactions = context["t5_by_ticker"].get(entry["ticker"]) or []
    net = 0.0
    for tx in transactions:
        action = _clean(tx.get("action")).upper()
        if action == "BUY":
            net += _f(tx.get("value_m"))
        elif action == "SELL":
            net -= _f(tx.get("value_m"))
    if net == 0:
        return None
    if (net > 0) != (condition == "bertambah"):
        return None
    return {
        **_stock_common(entry, context),
        "net_value_m": _round(net, 4),
        "count": len(transactions),
    }


def _stock_advanced_row(
    key: str, entry: dict[str, Any], context: dict[str, Any]
) -> Optional[dict[str, Any]]:
    ticker = entry["ticker"]
    rows = entry.get("rows") or []
    transactions = context["t5_by_ticker"].get(ticker) or []
    now_date = context["now_date"]
    t5_anchor_date = context["t5_anchor_date"]
    gl_year = context["gl_year"]
    gl_month_num = context["gl_month_num"]
    year = context["year"]
    month_keys = context["month_keys"]

    def t5_in_days(max_days: int, names: Optional[set[str]] = None) -> tuple[Optional[float], int]:
        net = 0.0
        count = 0
        found = False
        lowered_names = {n.lower() for n in names} if names is not None else None
        for tx in transactions:
            if lowered_names is not None and _clean(tx.get("name")).lower() not in lowered_names:
                continue
            tx_date = _t5_date(tx, year)
            if not tx_date:
                continue
            diff_days = (t5_anchor_date - tx_date).days
            if diff_days < 0 or diff_days > max_days:
                continue
            found = True
            count += 1
            action = _clean(tx.get("action")).upper()
            if action == "BUY":
                net += _f(tx.get("value_m"))
            elif action == "SELL":
                net -= _f(tx.get("value_m"))
        return (net if found else None), count

    def t5_current_month() -> tuple[Optional[float], int]:
        net = 0.0
        count = 0
        found = False
        for tx in transactions:
            tx_date = _t5_date(tx, year)
            if (
                not tx_date
                or tx_date.month != gl_month_num
                or tx_date.year != gl_year
            ):
                continue
            found = True
            count += 1
            action = _clean(tx.get("action")).upper()
            if action == "BUY":
                net += _f(tx.get("value_m"))
            elif action == "SELL":
                net -= _f(tx.get("value_m"))
        return (net if found else None), count

    if key == "naikPorsi":
        net = sum(_row_delta_pct(row) for row in rows)
        if net <= 0.1:
            return None
        return {**_stock_common(entry, context), "pct_change": _round(net, 4)}

    if key == "aktifBeli":
        by_investor: dict[str, dict[str, Any]] = {}
        for tx in transactions:
            tx_date = _t5_date(tx, year)
            if (
                not tx_date
                or tx_date.month != gl_month_num
                or tx_date.year != gl_year
            ):
                continue
            name = _clean(tx.get("name"))
            if not name:
                continue
            group = by_investor.setdefault(
                name, {"count": 0, "net": 0.0, "last": None}
            )
            group["count"] += 1
            action = _clean(tx.get("action")).upper()
            if action == "BUY":
                group["net"] += _f(tx.get("value_m"))
            elif action == "SELL":
                group["net"] -= _f(tx.get("value_m"))
            if not group["last"] or tx_date > group["last"]:
                group["last"] = tx_date
        best = None
        for name, group in by_investor.items():
            if group["count"] <= 5 or not group["last"]:
                continue
            diff_days = (t5_anchor_date - group["last"]).days
            if diff_days < 0 or diff_days > 5 or group["net"] <= 0:
                continue
            if not best or group["net"] > best["net"]:
                best = {"name": name, **group}
        if not best:
            return None
        return {
            **_stock_common(entry, context),
            "count": int(best["count"]),
            "net_value_m": _round(best["net"], 4),
            "holder_name": best["name"],
        }

    if key == "buyback":
        treasury_rows = [
            row
            for row in rows
            if normalize_company(row.get("name"))
            == normalize_company(entry.get("issuer"))
        ]
        if not treasury_rows:
            return None
        pct_change = sum(_row_delta_pct(row) for row in treasury_rows)
        names = {_clean(row.get("name")) for row in treasury_rows}
        net30, _ = t5_in_days(30, names)
        if not (pct_change > 0) and not (net30 is not None and net30 > 0):
            return None
        return {
            **_stock_common(entry, context),
            "pct_change": _round(pct_change, 4),
            "net_value_m": _round(net30 or 0.0, 4),
        }

    if key == "mayoritas":
        candidates = [
            row for row in rows if _clean(row.get("status")).lower() != "new"
        ]
        if not candidates:
            return None
        largest = max(candidates, key=lambda row: _f(row.get("pct_jun")))
        if _f(largest.get("pct_jun")) < 10:
            return None
        pct_change = _row_delta_pct(largest)
        if pct_change <= 0:
            return None
        net30, _ = t5_in_days(30, {_clean(largest.get("name"))})
        return {
            **_stock_common(entry, context),
            "pct_change": _round(pct_change, 4),
            "net_value_m": _round(net30 or 0.0, 4),
            "holder_name": _clean(largest.get("name")),
        }

    if key == "baru":
        new_rows = [
            row for row in rows if _clean(row.get("status")).lower() == "new"
        ]
        if not new_rows:
            return None
        return {
            **_stock_common(entry, context),
            "pct_change": _round(sum(_row_delta_pct(row) for row in new_rows), 4),
        }

    if key in {"retailTurun", "hiddenNaik", "foreignNaik"}:
        metric = {
            "retailTurun": "pct_ritel",
            "hiddenNaik": "pct_asing_lt1",
            "foreignNaik": "pct_asing",
        }[key]
        delta = _pct_history_delta(entry, metric, month_keys)
        if not delta:
            return None
        if key == "retailTurun" and delta["delta"] > -0.1:
            return None
        if key in {"hiddenNaik", "foreignNaik"} and delta["delta"] < 0.1:
            return None
        return {
            **_stock_common(entry, context),
            "pct_change": _round(delta["delta"], 4),
            "latest": _round(delta["latest"], 4),
        }

    if key == "masukFlat":
        pct_change = sum(_row_delta_pct(row) for row in rows)
        if pct_change <= 0.1:
            return None
        net_month, _ = t5_current_month()
        if net_month is None or net_month <= 0:
            return None
        common = _stock_common(entry, context)
        mtd = common.get("mtd_pct")
        if mtd is not None and mtd >= 2:
            return None
        return {**common, "pct_change": _round(pct_change, 4), "net_value_m": _round(net_month, 4)}

    if key in {"foreign3Bulan", "retail3Bulan"}:
        metric = "pct_asing" if key == "foreign3Bulan" else "pct_ritel"
        trend = _pct_history_trend3(entry, metric, month_keys)
        if not trend:
            return None
        if key == "foreign3Bulan" and not trend["rising"]:
            return None
        if key == "retail3Bulan" and not trend["falling"]:
            return None
        return {
            **_stock_common(entry, context),
            "pct_change": _round(trend["delta"], 4),
            "latest": _round(trend["latest"], 4),
        }

    if key in {"sid3Turun", "sid3Naik"}:
        trend = _sid_trend3(entry.get("sid") or {}, context["sid_periods"])
        if not trend:
            return None
        if key == "sid3Turun" and not trend["falling"]:
            return None
        if key == "sid3Naik" and not trend["rising"]:
            return None
        return {
            **_stock_common(entry, context),
            "pct_change": _round(trend["delta_pct"], 4),
            "sid_change": int(trend["diff"]),
            "latest": int(trend["latest"]),
        }

    if key == "retailRendah":
        latest = None
        history = entry.get("pct_history") or {}
        if month_keys:
            latest = (history.get(month_keys[-1]) or {}).get("pct_ritel")
        if latest is None or _f(latest) >= 5:
            return None
        if _f(entry.get("mktcap_b")) <= 0:
            return None
        return {**_stock_common(entry, context), "latest": _round(latest, 4)}

    return None


def _investor_ownership_rows(
    context: dict[str, Any],
    condition: str,
    ranges: set[str],
    origin: str,
    selected_types: set[str],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for name, holdings in context["investor_holdings"].items():
        lf = _investor_lf(holdings)
        if not _pass_investor_type(lf, origin, selected_types):
            continue
        matches = []
        for row in holdings:
            delta = _row_delta_pct(row)
            if delta == 0:
                continue
            if (delta > 0) != (condition == "bertambah"):
                continue
            if _bucket_pct(abs(delta)) not in ranges:
                continue
            matches.append(
                {
                    "ticker": str(row.get("ticker") or "").upper(),
                    "issuer": row.get("issuer"),
                    "delta": _round(delta, 4),
                }
            )
        if not matches:
            continue
        matches.sort(key=lambda item: abs(_f(item["delta"])), reverse=True)
        results.append(
            {
                "name": name,
                "lf": lf,
                "lf_label": _lf_label(lf),
                "ticker_count": len(holdings),
                "matches": matches,
                "match_count": len(matches),
                "best": matches[0]["delta"],
            }
        )
    results.sort(key=lambda item: (abs(_f(item["best"])), item["match_count"]), reverse=True)
    return results


def _investor_transaction_rows(
    context: dict[str, Any],
    condition: str,
    value_range: str,
    origin: str,
    selected_types: set[str],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for name, transactions in context["t5_by_name"].items():
        holdings = context["investor_holdings"].get(name) or []
        lf = _investor_lf(holdings)
        if not _pass_investor_type(lf, origin, selected_types):
            continue
        net = 0.0
        tickers: set[str] = set()
        for tx in transactions:
            action = _clean(tx.get("action")).upper()
            if action == "BUY":
                net += _f(tx.get("value_m"))
            elif action == "SELL":
                net -= _f(tx.get("value_m"))
            tickers.add(str(tx.get("ticker") or "").upper())
        if net == 0:
            continue
        if (net > 0) != (condition == "bertambah"):
            continue
        if _bucket_value(abs(net)) != value_range:
            continue
        results.append(
            {
                "name": name,
                "lf": lf,
                "lf_label": _lf_label(lf),
                "net_value_m": _round(net, 4),
                "count": len(transactions),
                "ticker_count": len(tickers),
                "tickers": sorted(tickers),
            }
        )
    results.sort(key=lambda item: abs(_f(item["net_value_m"])), reverse=True)
    return results


def _investor_advanced_rows(
    key: str,
    context: dict[str, Any],
    ranges: set[str],
    origin: str,
    selected_types: set[str],
) -> list[dict[str, Any]]:
    now_date = context["now_date"]
    year = context["year"]
    results: list[dict[str, Any]] = []

    if key in {"investorAktif", "investorNambah"}:
        t5_anchor_date = context["t5_anchor_date"]

        for name, transactions in context["t5_by_name"].items():
            holdings = context["investor_holdings"].get(name) or []
            lf = _investor_lf(holdings)
            if not _pass_investor_type(lf, origin, selected_types):
                continue
            count = 0
            net = 0.0
            abs_value = 0.0
            by_ticker: dict[str, float] = {}
            for tx in transactions:
                tx_date = _t5_date(tx, year)
                if not tx_date:
                    continue
                diff_days = (t5_anchor_date - tx_date).days
                if diff_days < 0 or diff_days > 30:
                    continue
                count += 1
                action = _clean(tx.get("action")).upper()
                value = _f(tx.get("value_m"))
                signed = value if action == "BUY" else -value if action == "SELL" else 0.0
                net += signed
                abs_value += abs(value)
                ticker = str(tx.get("ticker") or "").upper()
                by_ticker[ticker] = by_ticker.get(ticker, 0.0) + signed

            if key == "investorAktif":
                if count < 5:
                    continue
                results.append(
                    {
                        "name": name,
                        "lf": lf,
                        "lf_label": _lf_label(lf),
                        "count": count,
                        "net_value_m": _round(net, 4),
                        "abs_value_m": _round(abs_value, 4),
                        "tickers": sorted(by_ticker),
                    }
                )
            else:
                if net < 5:
                    continue
                tickers = [
                    {"ticker": ticker, "net_value_m": _round(value, 4)}
                    for ticker, value in sorted(
                        by_ticker.items(), key=lambda item: item[1], reverse=True
                    )
                ]
                results.append(
                    {
                        "name": name,
                        "lf": lf,
                        "lf_label": _lf_label(lf),
                        "net_value_m": _round(net, 4),
                        "count": count,
                        "tickers": tickers,
                    }
                )
        if key == "investorAktif":
            results.sort(key=lambda item: item["count"], reverse=True)
        else:
            results.sort(key=lambda item: _f(item["net_value_m"]), reverse=True)
        return results

    direction = "naik" if key == "portofolioNaik" else "turun"
    for name, holdings in context["investor_holdings"].items():
        lf = _investor_lf(holdings)
        if not _pass_investor_type(lf, origin, selected_types):
            continue
        gl = investor_gl(context, name, holdings)
        if not gl or gl.get("gl_pct") is None:
            continue
        pct = _f(gl["gl_pct"])
        if direction == "naik" and pct <= 0:
            continue
        if direction == "turun" and pct >= 0:
            continue
        if _bucket_portfolio(abs(pct)) not in ranges:
            continue
        results.append(
            {
                "name": name,
                "lf": lf,
                "lf_label": _lf_label(lf),
                "gl_rp_m": _round(gl["gl"] / 1_000_000_000.0, 4),
                "pct": _round(pct, 4),
                "ticker_count": len(holdings),
            }
        )
    results.sort(key=lambda item: abs(_f(item["pct"])), reverse=True)
    return results


def explorer(
    db: Session,
    *,
    mode: str = "stocks",
    category: str = "kepemilikan",
    condition: str = "bertambah",
    ranges: Optional[str] = None,
    mktcap_tier: str = "big",
    transaksi_range: str = "<5M",
    investor_origin: str = "Local",
    investor_types: Optional[str] = None,
    retail_ranges: Optional[str] = None,
    portfolio_ranges: Optional[str] = None,
    sort: str = "default",
    order: str = "desc",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    context = load_context(db)
    if not context:
        return {
            "mode": mode,
            "category": category,
            "condition": condition,
            "count": 0,
            "total": 0,
            "results": [],
            "source": "unavailable",
            "data_quality": {"ct_baseline": False, "notes": ["Baseline CT tidak tersedia."]},
        }

    mode = mode if mode in {"stocks", "investors"} else "stocks"
    category = category if category in {"kepemilikan", "transaksi", "advanced"} else "kepemilikan"
    valid_conditions = _validate_condition(mode, category, condition)
    if mktcap_tier not in MKTCAP_TIERS:
        raise ValueError("Tier market cap tidak dikenal")
    if category == "transaksi" and transaksi_range not in VALUE_RANGES:
        raise ValueError("Rentang transaksi tidak dikenal")
    if investor_origin not in {"Local", "Foreign"}:
        raise ValueError("Asal investor tidak dikenal")

    if investor_types is None or not _clean(investor_types):
        selected_types = (
            set(INVESTOR_TYPE_OPTIONS_LOCAL)
            if investor_origin == "Local"
            else set(INVESTOR_TYPE_OPTIONS_FOREIGN)
        )
    else:
        selected_types = {
            item.strip().upper()
            for item in investor_types.split(",")
            if item.strip()
        }
        allowed_types = (
            set(INVESTOR_TYPE_OPTIONS_LOCAL)
            if investor_origin == "Local"
            else set(INVESTOR_TYPE_OPTIONS_FOREIGN)
        )
        if not selected_types.issubset(allowed_types):
            raise ValueError("Tipe investor tidak dikenal untuk origin ini")

    ownership_ranges = (
        _parse_set(ranges, OWNERSHIP_RANGES, {">10"})
        if category == "kepemilikan" and condition not in {"sidNaik", "sidTurun"}
        else set(OWNERSHIP_RANGES)
    )
    sid_ranges = (
        _parse_set(ranges, SID_RANGES, {">10"})
        if category == "kepemilikan" and condition in {"sidNaik", "sidTurun"}
        else set(SID_RANGES)
    )
    retail_buckets = _parse_set(retail_ranges, RETAIL_RANGES, set(RETAIL_RANGES))
    portfolio_buckets = _parse_set(
        portfolio_ranges, PORTFOLIO_RANGES, set(PORTFOLIO_RANGES)
    )

    results: list[dict[str, Any]]
    default_sort = "ticker"
    getters: dict[str, Any] = {
        "ticker": lambda row: row.get("ticker"),
        "name": lambda row: row.get("name"),
        "net": lambda row: row.get("net_pct", row.get("net_value_m")),
        "sid": lambda row: row.get("net_pct"),
        "mtd": lambda row: row.get("mtd_pct"),
        "count": lambda row: row.get("count"),
        "market_cap": lambda row: row.get("market_cap_b"),
        "best": lambda row: row.get("best"),
        "matches": lambda row: row.get("match_count"),
        "pct": lambda row: row.get("pct"),
        "gl": lambda row: row.get("gl_rp_m"),
        "ticker_count": lambda row: row.get("ticker_count"),
        "latest": lambda row: row.get("latest"),
        # Creative Trader's SID headers sort by absolute amount or absolute
        # percentage, depending on how many times the header is clicked.
        "sid_amount": lambda row: abs(_f(row.get("sid_change"))),
        "sid_pct": lambda row: abs(_f(row.get("net_pct"))),
        "sid_value": lambda row: row.get("sid"),
        "sid_change": lambda row: abs(_f(row.get("sid_change"))),
        "abs_value": lambda row: row.get("abs_value_m"),
    }

    if category == "kepemilikan" and mode == "stocks":
        if condition in {"sidNaik", "sidTurun"}:
            rows = []
            for entry in context["tickers"].values():
                row = _stock_sid_row(entry, context, condition)
                if not row:
                    continue
                if _bucket_sid_pct(abs(_f(row["net_pct"]))) not in sid_ranges:
                    continue
                if not _pass_mktcap(entry, mktcap_tier):
                    continue
                rows.append(row)
            results = rows
            default_sort = "sid"
        else:
            rows = []
            for entry in context["tickers"].values():
                row = _stock_ownership_row(entry, context, condition)
                if not row:
                    continue
                if _bucket_pct(abs(_f(row["net_pct"]))) not in ownership_ranges:
                    continue
                if not _pass_mktcap(entry, mktcap_tier):
                    continue
                rows.append(row)
            results = rows
            default_sort = "net"
        results.sort(key=lambda row: abs(_f(row.get("net_pct"))), reverse=True)

    elif category == "kepemilikan":
        results = _investor_ownership_rows(
            context, condition, ownership_ranges, investor_origin, selected_types
        )
        default_sort = "best"
        getters["matches"] = lambda row: row.get("match_count")

    elif category == "transaksi" and mode == "stocks":
        rows = []
        for entry in context["tickers"].values():
            row = _stock_transaction_row(entry, context, condition)
            if not row:
                continue
            if _bucket_value(abs(_f(row["net_value_m"]))) != transaksi_range:
                continue
            if not _pass_mktcap(entry, mktcap_tier):
                continue
            rows.append(row)
        results = rows
        default_sort = "net"
        getters["net"] = lambda row: row.get("net_value_m")
        results.sort(key=lambda row: abs(_f(row.get("net_value_m"))), reverse=True)

    elif category == "transaksi":
        results = _investor_transaction_rows(
            context, condition, transaksi_range, investor_origin, selected_types
        )
        default_sort = "net"
        getters["net"] = lambda row: row.get("net_value_m")

    elif category == "advanced" and mode == "stocks":
        rows = []
        for entry in context["tickers"].values():
            if condition != "retailRendah" and not _pass_mktcap(entry, mktcap_tier):
                continue
            row = _stock_advanced_row(condition, entry, context)
            if not row:
                continue
            if condition == "retailRendah":
                latest = _f(row.get("latest"))
                if _bucket_retail(latest) not in retail_buckets:
                    continue
            rows.append(row)
        results = rows
        default_sort = "ticker"
        getters["pct"] = lambda row: row.get("pct_change")
        getters["net"] = lambda row: row.get("net_value_m", row.get("pct_change"))
        results.sort(key=lambda row: _clean(row.get("ticker")))

    elif category == "advanced":
        results = _investor_advanced_rows(
            condition,
            context,
            portfolio_buckets,
            investor_origin,
            selected_types,
        )
        default_sort = {
            "investorAktif": "count",
            "investorNambah": "net",
            "portofolioNaik": "pct",
            "portofolioTurun": "pct",
        }.get(condition, "name")

    else:
        results = []

    if sort and _clean(sort) not in {"default", ""}:
        results = _sort_rows(
            results, sort, order, default=default_sort, getters=getters
        )
    elif _clean(sort) in {"default", ""}:
        # Keep the CT default ordering, which is computed above.
        pass

    total = len(results)
    page = results[max(0, offset) : max(0, offset) + max(1, min(limit, 200))]

    condition_options = [
        {
            "id": key,
            "label": CONDITION_LABELS.get(key, key),
            "category": category,
        }
        for key in valid_conditions
    ]

    return {
        "mode": mode,
        "category": category,
        "condition": condition,
        "condition_label": CONDITION_LABELS.get(condition, condition),
        "count": len(page),
        "total": total,
        "limit": max(1, min(limit, 200)),
        "offset": max(0, offset),
        "results": page,
        "conditions": condition_options,
        "sorts": [
            {"id": key, "label": key.replace("_", " ").title()} for key in getters
        ],
        "filters": {
            "ownership_ranges": list(OWNERSHIP_RANGES),
            "sid_ranges": list(SID_RANGES),
            "value_ranges": list(VALUE_RANGES),
            "mktcap_tiers": [
                {"id": key, "label": MKTCAP_LABELS[key]} for key in MKTCAP_TIERS
            ],
            "retail_ranges": list(RETAIL_RANGES),
            "portfolio_ranges": list(PORTFOLIO_RANGES),
            "investor_origins": ["Local", "Foreign"],
            "investor_types": {
                "Local": list(INVESTOR_TYPE_OPTIONS_LOCAL),
                "Foreign": list(INVESTOR_TYPE_OPTIONS_FOREIGN),
            },
        },
        "period": _period_payload(context),
        "source": "ct_baseline",
        "data_quality": {
            "ct_baseline": True,
            "periodized_holdings": True,
            "t5_transactions": True,
            "gl": True,
            "market_cap": True,
            "notes": [
                "Explorer CT dihitung server-side dari baseline quarantined.",
                "T5 dan G/L tidak masuk ke jalur sinyal.",
                "Default origin investor adalah Local; ubah ke Foreign untuk melihat investor asing.",
            ],
        },
    }
