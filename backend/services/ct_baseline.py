"""Read-only helpers for the quarantined Creative Trader baseline.

The ``ct_baseline`` schema is populated by
``backend/scripts/import_ct_baseline.py``. Nothing in this module writes to the
database and nothing here is imported by the signal pipeline. Callers should use
these helpers for ownership parity features only, and must keep the existing
SMtracker read layer as the primary source when the baseline is absent.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

SCHEMA = "ct_baseline"
DEFAULT_MONTH_ORDER = ("mei", "jun", "jul", "agu", "sep")

GROUP_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "barito group": (
        "Konglomerasi energi, petrokimia, dan tambang.",
        "Prajogo Pangestu",
    ),
    "salim group": (
        "Konglomerasi konsumen, agribisnis, ritel, dan infrastruktur.",
        "Anthoni Salim",
    ),
    "astra group": (
        "Konglomerasi otomotif, alat berat, agribisnis, dan jasa keuangan.",
        "PT Astra International Tbk",
    ),
    "djarum group": (
        "Konglomerasi perbankan, menara telekomunikasi, dan ritel digital.",
        "Robert Budi Hartono & Michael Hartono",
    ),
    "sinarmas group": (
        "Konglomerasi pulp & paper, agribisnis, energi, dan properti.",
        "Widjaja Family",
    ),
    "sinarmas land": (
        "Konglomerasi properti dan real estat.",
        "Widjaja Family",
    ),
    "lippo group": (
        "Konglomerasi properti, kesehatan, ritel, dan telekomunikasi.",
        "Riady Family",
    ),
    "mnc group": (
        "Konglomerasi media, hiburan, dan jasa keuangan.",
        "Hary Tanoesoedibjo",
    ),
    "bakrie group": (
        "Konglomerasi sumber daya alam, energi, infrastruktur, dan media.",
        "Bakrie & Brothers",
    ),
    "thohir group": (
        "Konglomerasi energi, pertambangan, dan investasi.",
        "Garibaldi Thohir",
    ),
    "emtek group": (
        "Konglomerasi media, teknologi digital, dan kesehatan.",
        "Eddy Kusnadi Sariaatmadja",
    ),
    "ciputra group": (
        "Konglomerasi properti, konstruksi, dan real estat.",
        "Ciputra Family",
    ),
    "rajawali group": (
        "Konglomerasi properti, agribisnis, dan infrastruktur.",
        "Peter Sondakh",
    ),
    "panin group": (
        "Konglomerasi jasa keuangan dan perbankan.",
        "Panin Family",
    ),
    "saratoga group": (
        "Konglomerasi investasi, energi, dan infrastruktur.",
        "Saratoga Investama Sedaya",
    ),
    "tancorp group": (
        "Konglomerasi konsumen, distribusi, dan investasi.",
        "Tancorp",
    ),
    "aguan group": (
        "Konglomerasi properti, infrastruktur, dan konsumen.",
        "Sugianto Kusuma",
    ),
    "triputra group": (
        "Konglomerasi agribisnis, energi, dan manufaktur.",
        "Triputra Group",
    ),
    "ltk group": (
        "Konglomerasi energi dan pertambangan.",
        "Low Tuck Kwong",
    ),
    "mayapada group": (
        "Konglomerasi kesehatan, properti, dan jasa keuangan.",
        "Dato Sri Tahir",
    ),
    "alfa group": (
        "Konglomerasi ritel, distribusi, dan konsumen.",
        "Alfa Group",
    ),
    "ssi group": (
        "Konglomerasi media, hiburan, dan investasi.",
        "SSI Group",
    ),
    "haji isam group": (
        "Konglomerasi energi dan pertambangan.",
        "Haji Isam",
    ),
    "hashim group": (
        "Konglomerasi teknologi, telekomunikasi, dan investasi.",
        "Hashim Djojohadikusumo",
    ),
    "northstar group": (
        "Konglomerasi jasa keuangan dan investasi.",
        "Northstar Group",
    ),
    "harita group": (
        "Konglomerasi pertambangan nikel dan bauksit.",
        "Lim Family",
    ),
    "ct corp group": (
        "Konglomerasi media, perbankan, dan konsumen.",
        "Chairul Tanjung",
    ),
    "kresna group": (
        "Konglomerasi jasa keuangan dan investasi.",
        "Kresna Group",
    ),
    "hapsoro group": (
        "Konglomerasi energi, pertambangan, dan infrastruktur.",
        "Hapsoro Group",
    ),
}


def ct_available(db: Session) -> bool:
    """Return True when the quarantined baseline exists in this database."""
    try:
        return bool(
            db.execute(text(f"SELECT to_regclass('{SCHEMA}.ticker_meta')")).scalar()
        )
    except Exception:
        return False


def _slug(value: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return clean or "group"


def _f(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _round(value: Any, digits: int = 2) -> float | None:
    if value is None:
        return None
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def snapshot_meta(db: Session) -> dict[str, Any]:
    if not ct_available(db):
        return {}
    rows = db.execute(
        text(f"SELECT key, value FROM {SCHEMA}.snapshot_meta")
    ).fetchall()
    return {str(row[0]): row[1] for row in rows}


def month_order(db: Session) -> list[str]:
    meta = (snapshot_meta(db) or {}).get("pct_months") or []
    keys = [str(item.get("key")) for item in meta if isinstance(item, dict) and item.get("key")]
    return keys or list(DEFAULT_MONTH_ORDER)


def month_labels(db: Session) -> dict[str, str]:
    meta = (snapshot_meta(db) or {}).get("pct_months") or []
    return {
        str(item.get("key")): str(item.get("label") or item.get("key"))
        for item in meta
        if isinstance(item, dict) and item.get("key")
    }


def ticker_meta_map(
    db: Session, tickers: Iterable[str]
) -> dict[str, dict[str, Any]]:
    tickers = sorted({str(t).upper().strip() for t in tickers if t})
    if not tickers or not ct_available(db):
        return {}
    rows = db.execute(
        text(
            f"""
            SELECT ticker, issuer, konglo, badge, free_float, mktcap_b,
                   sec_num, price, sl_ribu_lot, pct_sl, pie, badges
            FROM {SCHEMA}.ticker_meta
            WHERE ticker = ANY(:tickers)
            """
        ),
        {"tickers": tickers},
    ).fetchall()
    res = {
        str(row[0]): {
            "ticker": str(row[0]),
            "issuer": row[1],
            "konglo": row[2] if row[2] and row[2] != "-" else None,
            "badge": row[3],
            "badges": list(row[11]) if row[11] is not None else ([row[3]] if row[3] else []),
            "free_float": _f(row[4]) if row[4] is not None else None,
            "mktcap_b": _f(row[5]) if row[5] is not None else None,
            "sec_num": _f(row[6]) if row[6] is not None else None,
            "price": _f(row[7]) if row[7] is not None else None,
            "sl_ribu_lot": _f(row[8]) if row[8] is not None else None,
            "pct_sl": _f(row[9]) if row[9] is not None else None,
            "pie": row[10] or {},
        }
        for row in rows
    }
    missing_konglo = [t for t, d in res.items() if not d.get("konglo")]
    if missing_konglo:
        try:
            cm_rows = db.execute(
                text(
                    """
                    SELECT ticker, group_name
                    FROM ownership_staging.v_conglomerate_members
                    WHERE ticker = ANY(:tickers)
                    """
                ),
                {"tickers": missing_konglo},
            ).fetchall()
            for r in cm_rows:
                if str(r[0]) in res and r[1]:
                    res[str(r[0])]["konglo"] = str(r[1])
        except Exception:
            db.rollback()
    return res


def holders(db: Session, ticker: str) -> list[dict[str, Any]]:
    ticker = str(ticker).upper().strip()
    if not ticker or not ct_available(db):
        return []
    rows = db.execute(
        text(
            f"""
            SELECT name, lf, sl_mei, pct_mei, sl_jun, pct_jun, status
            FROM {SCHEMA}.holders
            WHERE ticker = :ticker
            ORDER BY COALESCE(pct_jun, pct_mei) DESC NULLS LAST, name ASC
            """
        ),
        {"ticker": ticker},
    ).fetchall()
    return [
        {
            "name": str(row[0]),
            "lf": row[1],
            "sl_mei": _f(row[2]) if row[2] is not None else None,
            "pct_mei": _f(row[3]) if row[3] is not None else None,
            "sl_jun": _f(row[4]) if row[4] is not None else None,
            "pct_jun": _f(row[5]) if row[5] is not None else None,
            "status": row[6],
        }
        for row in rows
    ]


def pct_history(db: Session, ticker: str) -> list[dict[str, Any]]:
    ticker = str(ticker).upper().strip()
    if not ticker or not ct_available(db):
        return []
    rows = db.execute(
        text(
            f"""
            SELECT month_key, month_index, pct_asing, pct_asing_lt1, pct_ritel
            FROM {SCHEMA}.pct_history
            WHERE ticker = :ticker
            ORDER BY month_index ASC NULLS LAST, month_key ASC
            """
        ),
        {"ticker": ticker},
    ).fetchall()
    return [
        {
            "month_key": str(row[0]),
            "month_index": int(row[1]) if row[1] is not None else None,
            "pct_asing": _f(row[2]) if row[2] is not None else None,
            "pct_asing_lt1": _f(row[3]) if row[3] is not None else None,
            "pct_ritel": _f(row[4]) if row[4] is not None else None,
        }
        for row in rows
    ]


def latest_pct_map(
    db: Session, tickers: Iterable[str]
) -> dict[str, dict[str, Any]]:
    tickers = sorted({str(t).upper().strip() for t in tickers if t})
    if not tickers or not ct_available(db):
        return {}
    rows = db.execute(
        text(
            f"""
            SELECT DISTINCT ON (ticker)
                   ticker, month_key, pct_asing, pct_asing_lt1, pct_ritel
            FROM {SCHEMA}.pct_history
            WHERE ticker = ANY(:tickers)
            ORDER BY ticker, month_index DESC NULLS LAST, month_key DESC
            """
        ),
        {"tickers": tickers},
    ).fetchall()
    return {
        str(row[0]): {
            "month_key": str(row[1]),
            "pct_asing": _f(row[2]) if row[2] is not None else None,
            "pct_asing_lt1": _f(row[3]) if row[3] is not None else None,
            "pct_ritel": _f(row[4]) if row[4] is not None else None,
        }
        for row in rows
    }


def holder_aggregates(
    db: Session, tickers: Iterable[str]
) -> dict[str, dict[str, Any]]:
    tickers = sorted({str(t).upper().strip() for t in tickers if t})
    if not tickers or not ct_available(db):
        return {}
    rows = db.execute(
        text(
            f"""
            SELECT ticker,
                   COUNT(*)::int AS holder_count,
                   COALESCE(SUM(COALESCE(pct_jun, pct_mei)), 0) AS total_pct,
                   COALESCE(MAX(COALESCE(pct_jun, pct_mei)), 0) AS max_pct
            FROM {SCHEMA}.holders
            WHERE ticker = ANY(:tickers)
            GROUP BY ticker
            """
        ),
        {"tickers": tickers},
    ).fetchall()
    return {
        str(row[0]): {
            "holder_count": int(row[1] or 0),
            "total_pct": _f(row[2]),
            "max_pct": _f(row[3]),
        }
        for row in rows
    }


def sid_history(db: Session, ticker: str) -> list[dict[str, Any]]:
    ticker = str(ticker).upper().strip()
    if not ticker or not ct_available(db):
        return []
    rows = db.execute(
        text(
            f"""
            SELECT period, sid
            FROM {SCHEMA}.sid_history
            WHERE ticker = :ticker
            ORDER BY period ASC
            """
        ),
        {"ticker": ticker},
    ).fetchall()
    result: list[dict[str, Any]] = []
    previous: Optional[int] = None
    for row in rows:
        sid = int(row[1])
        change = sid - previous if previous is not None else None
        change_pct = (
            round((change / previous) * 100.0, 2)
            if previous not in (None, 0) and change is not None
            else None
        )
        result.append(
            {
                "period": str(row[0]),
                "sid": sid,
                "change": change,
                "change_pct": change_pct,
            }
        )
        previous = sid
    return result


def latest_sid_map(db: Session, tickers: Iterable[str]) -> dict[str, int]:
    tickers = sorted({str(t).upper().strip() for t in tickers if t})
    if not tickers or not ct_available(db):
        return {}
    rows = db.execute(
        text(
            f"""
            SELECT DISTINCT ON (ticker) ticker, sid
            FROM {SCHEMA}.sid_history
            WHERE ticker = ANY(:tickers)
            ORDER BY ticker, period DESC
            """
        ),
        {"tickers": tickers},
    ).fetchall()
    return {str(row[0]): int(row[1]) for row in rows}


def t5_rows(
    db: Session,
    tickers: Optional[Iterable[str]] = None,
    *,
    limit: int = 200,
) -> list[dict[str, Any]]:
    if not ct_available(db):
        return []
    clean = sorted({str(t).upper().strip() for t in (tickers or []) if t})
    params: dict[str, Any] = {"limit": max(1, min(int(limit), 1000))}
    where = ""
    if clean:
        where = "WHERE ticker = ANY(:tickers)"
        params["tickers"] = clean
    rows = db.execute(
        text(
            f"""
            SELECT ticker, date_label, broker, name, action, change_lot,
                   value_m, lot_after, pct_juli
            FROM {SCHEMA}.t5_transactions
            {where}
            ORDER BY month_num DESC NULLS LAST, day_num DESC NULLS LAST,
                     ticker ASC, sort_order ASC
            LIMIT :limit
            """
        ),
        params,
    ).fetchall()
    return [
        {
            "ticker": str(row[0]),
            "date": row[1],
            "broker": row[2],
            "name": row[3],
            "action": row[4],
            "change_lot": _f(row[5]) if row[5] is not None else None,
            "value_m": _f(row[6]) if row[6] is not None else None,
            "lot_after": _f(row[7]) if row[7] is not None else None,
            "pct_juli": _f(row[8]) if row[8] is not None else None,
        }
        for row in rows
    ]


def t5_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    buy = [row for row in rows if str(row.get("action") or "").upper() == "BUY"]
    sell = [row for row in rows if str(row.get("action") or "").upper() == "SELL"]
    buy_value = sum(_f(row.get("value_m")) for row in buy)
    sell_value = sum(_f(row.get("value_m")) for row in sell)
    return {
        "count": len(rows),
        "buy_count": len(buy),
        "sell_count": len(sell),
        "buy_value_m": round(buy_value, 4),
        "sell_value_m": round(sell_value, 4),
        "net_value_m": round(buy_value - sell_value, 4),
    }


def groups(db: Session) -> dict[str, dict[str, Any]]:
    try:
        rows = db.execute(
            text(
                """
                SELECT v.group_name, count(*) AS ticker_count,
                       array_agg(v.ticker ORDER BY v.ticker) AS tickers,
                       COALESCE(s.logo_url, c.logo_url) AS logo_url,
                       COALESCE(s.catalog_code, c.catalog_code) AS catalog_code
                FROM ownership_staging.v_conglomerate_members v
                LEFT JOIN ownership_staging.stockbit_conglomerate_catalogs s ON s.slug = v.group_slug
                LEFT JOIN ownership_staging.conglomerate_groups c ON c.slug = v.group_slug
                GROUP BY v.group_name, COALESCE(s.logo_url, c.logo_url), COALESCE(s.catalog_code, c.catalog_code)
                ORDER BY count(*) DESC, v.group_name ASC
                """
            )
        ).fetchall()
        if rows:
            result: dict[str, dict[str, Any]] = {}
            for row in rows:
                name = str(row[0])
                tickers = [str(ticker) for ticker in (row[2] or [])]
                logo_url = row[3]
                catalog_code = row[4]
                group_id = _slug(name)
                base = group_id
                suffix = 2
                while group_id in result:
                    group_id = f"{base}-{suffix}"
                    suffix += 1
                description, hub = GROUP_DESCRIPTIONS.get(
                    name.lower(),
                    (f"Konglomerasi {name}.", name.removesuffix(" Group")),
                )
                result[group_id] = {
                    "id": group_id,
                    "name": name,
                    "description": description,
                    "hub_entity": hub,
                    "logo_url": logo_url,
                    "catalog_code": catalog_code,
                    "patterns": [],
                    "known_tickers": tickers,
                    "group_name": name,
                    "ticker_count": len(tickers),
                    "source": "ownership_staging.v_conglomerate_members",
                }
            return result
    except Exception:
        db.rollback()

    if not ct_available(db):
        return {}
    rows = db.execute(
        text(
            f"""
            SELECT g.group_name, g.ticker_count,
                   array_agg(m.ticker ORDER BY m.ticker) AS tickers
            FROM {SCHEMA}.groups g
            JOIN {SCHEMA}.group_members m ON m.group_name = g.group_name
            GROUP BY g.group_name, g.ticker_count
            ORDER BY g.ticker_count DESC, g.group_name ASC
            """
        )
    ).fetchall()

    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = str(row[0])
        tickers = [str(ticker) for ticker in (row[2] or [])]
        group_id = _slug(name)
        base = group_id
        suffix = 2
        while group_id in result:
            group_id = f"{base}-{suffix}"
            suffix += 1
        description, hub = GROUP_DESCRIPTIONS.get(
            name.lower(),
            (f"Konglomerasi {name}.", name.removesuffix(" Group")),
        )
        result[group_id] = {
            "id": group_id,
            "name": name,
            "description": description,
            "hub_entity": hub,
            "patterns": [],
            "known_tickers": tickers,
            "group_name": name,
            "ticker_count": int(row[1] or len(tickers)),
        }
    return result


def get_group(db: Session, group_id: str) -> Optional[dict[str, Any]]:
    all_groups = groups(db)
    key = str(group_id).lower().strip()
    if key in all_groups:
        return all_groups[key]
    if key.endswith("-group") and key[:-6] in all_groups:
        return all_groups[key[:-6]]
    if f"{key}-group" in all_groups:
        return all_groups[f"{key}-group"]
    alias_map = {
        "barito": "prajogo-pangestu",
        "barito-group": "prajogo-pangestu",
        "prajogo": "prajogo-pangestu",
        "djarum-group": "djarum",
        "salim-group": "salim",
        "astra-group": "astra",
        "bakrie-group": "bakrie",
        "sinarmas-group": "sinarmas",
        "lippo-group": "lippo",
        "emtek-group": "emtek",
        "panin-group": "panin",
        "saratoga-group": "saratoga",
        "harita-group": "harita",
        "mnc-group": "mnc",
        "thohir-group": "thohir",
        "haji-isam-group": "haji-isam",
        "danantara-group": "danantara",
        "triputra": "tp-rachmat",
        "triputra-group": "tp-rachmat",
        "bayan": "low-tuck-kwong",
        "bayan-group": "low-tuck-kwong",
        "ltk": "low-tuck-kwong",
        "ltk-group": "low-tuck-kwong",
    }
    target_key = alias_map.get(key)
    if target_key and target_key in all_groups:
        return all_groups[target_key]
    return None


def investor_holdings(db: Session, name: str) -> list[dict[str, Any]]:
    name = (name or "").strip()
    if not name or not ct_available(db):
        return []
    rows = db.execute(
        text(
            f"""
            SELECT name, ticker, issuer, lf, sl_mei, pct_mei, sl_jun, pct_jun, status
            FROM {SCHEMA}.investor_holdings
            WHERE name = :name
            ORDER BY COALESCE(pct_jun, pct_mei) DESC NULLS LAST, ticker ASC
            """
        ),
        {"name": name},
    ).fetchall()
    return [
        {
            "name": str(row[0]),
            "ticker": str(row[1]),
            "issuer": row[2],
            "lf": row[3],
            "sl_mei": _f(row[4]) if row[4] is not None else None,
            "pct_mei": _f(row[5]) if row[5] is not None else None,
            "sl_jun": _f(row[6]) if row[6] is not None else None,
            "pct_jun": _f(row[7]) if row[7] is not None else None,
            "status": row[8],
        }
        for row in rows
    ]


def search_investor_names(
    db: Session, query: str, *, limit: int = 20
) -> list[dict[str, Any]]:
    """Search the baseline investor index, including names missing from it."""
    term = (query or "").strip()
    if not ct_available(db):
        return []
    like = f"%{term}%"
    rows = db.execute(
        text(
            f"""
            SELECT name, total
            FROM {SCHEMA}.investor_index
            WHERE name ILIKE :like
            ORDER BY total DESC NULLS LAST, name ASC
            LIMIT :limit
            """
        ),
        {"like": like, "limit": max(1, min(int(limit), 100))},
    ).fetchall()
    seen = {str(row[0]) for row in rows}
    extra = db.execute(
        text(
            f"""
            SELECT name, NULL::double precision AS total
            FROM {SCHEMA}.investor_holdings
            WHERE name ILIKE :like AND name <> ALL(:seen)
            GROUP BY name
            ORDER BY name ASC
            LIMIT :limit
            """
        ),
        {"like": like, "seen": list(seen) or [""], "limit": max(1, min(int(limit), 100))},
    ).fetchall()
    return [
        {"name": str(row[0]), "total": _f(row[1]) if row[1] is not None else None}
        for row in list(rows) + list(extra)
    ]


def get_ihsg_composition(db: Session) -> dict[str, Any] | None:
    """Return CT baseline macro ownership composition and Top 20 for IHSG."""
    if not ct_available(db):
        return None
    try:
        months_rows = db.execute(
            text(
                f"""
                SELECT month_key, total_trn, foreign_named_trn, foreign_hidden_trn,
                       local_nonret_trn, retail_trn
                FROM {SCHEMA}.ihsg_month
                """
            )
        ).fetchall()
        payload_rows = db.execute(
            text(f"SELECT key, value FROM {SCHEMA}.ihsg_payload")
        ).fetchall()
    except Exception:
        db.rollback()
        return None

    if not months_rows and not payload_rows:
        return None

    months: dict[str, dict[str, Any]] = {}
    for r in months_rows:
        tot = _f(r[1]) or 0.0
        months[str(r[0])] = {
            "total_trn": tot,
            "foreign_named_trn": _f(r[2]),
            "foreign_named_pct": _round((_f(r[2]) or 0.0) / tot * 100, 2) if tot else 0.0,
            "foreign_hidden_trn": _f(r[3]),
            "foreign_hidden_pct": _round((_f(r[3]) or 0.0) / tot * 100, 2) if tot else 0.0,
            "local_nonret_trn": _f(r[4]),
            "local_nonret_pct": _round((_f(r[4]) or 0.0) / tot * 100, 2) if tot else 0.0,
            "retail_trn": _f(r[5]),
            "retail_pct": _round((_f(r[5]) or 0.0) / tot * 100, 2) if tot else 0.0,
        }

    payloads: dict[str, Any] = {}
    for r in payload_rows:
        payloads[str(r[0])] = r[1]

    top20_raw = payloads.get("top20_jun") or []
    pie_extra = payloads.get("pie_extra") or {}

    top20_tickers = [row.get("ticker") for row in top20_raw if row.get("ticker")]
    top20_meta = ticker_meta_map(db, top20_tickers)

    top20: list[dict[str, Any]] = []
    for rank, row in enumerate(top20_raw, start=1):
        t = str(row.get("ticker") or "").upper().strip()
        m = top20_meta.get(t, {})
        top20.append(
            {
                "rank": rank,
                "ticker": t,
                "issuer": row.get("issuer"),
                "badges": m.get("badges") or [],
                "conglomerate": m.get("konglo"),
                "foreign_named_trn": _f(row.get("foreign_named_trn")),
                "foreign_named_pct": _f(row.get("foreign_named_pct")),
                "foreign_hidden_trn": _f(row.get("foreign_hidden_trn")),
                "foreign_hidden_pct": _f(row.get("foreign_hidden_pct")),
                "local_nonret_trn": _f(row.get("local_nonret_trn")),
                "local_nonret_pct": _f(row.get("local_nonret_pct")),
                "retail_trn": _f(row.get("retail_trn")),
                "retail_pct": _f(row.get("retail_pct")),
            }
        )

    jun = months.get("jun", {})
    scriptless_trn = jun.get("total_trn") or 0.0
    warkat_trn = _f(pie_extra.get("warkat_trn")) or 0.0
    total_mktcap_trn = _f(pie_extra.get("total_mktcap_trn")) or (scriptless_trn + warkat_trn)

    donut_scripless = [
        {
            "label": "Scriptless (C-BEST)",
            "value_trn": scriptless_trn,
            "pct": _round(scriptless_trn / total_mktcap_trn * 100, 2) if total_mktcap_trn else 0.0,
            "color": "#1DB87A",
        },
        {
            "label": "Warkat (Fisik)",
            "value_trn": warkat_trn,
            "pct": _round(warkat_trn / total_mktcap_trn * 100, 2) if total_mktcap_trn else 0.0,
            "color": "#64748B",
        },
    ]

    fn = jun.get("foreign_named_trn") or 0.0
    fh = jun.get("foreign_hidden_trn") or 0.0
    for_tot = fn + fh
    ln = jun.get("local_nonret_trn") or 0.0
    rt = jun.get("retail_trn") or 0.0

    donut_investor_type = [
        {
            "label": "Foreign (Asing)",
            "value_trn": _round(for_tot, 2),
            "pct": _round(for_tot / scriptless_trn * 100, 2) if scriptless_trn else 0.0,
            "color": "#3B82F6",
        },
        {
            "label": "Local Non-Retail",
            "value_trn": _round(ln, 2),
            "pct": _round(ln / scriptless_trn * 100, 2) if scriptless_trn else 0.0,
            "color": "#10B981",
        },
        {
            "label": "Retail",
            "value_trn": _round(rt, 2),
            "pct": _round(rt / scriptless_trn * 100, 2) if scriptless_trn else 0.0,
            "color": "#F59E0B",
        },
    ]

    n_for_ge50 = int(pie_extra.get("n_foreign_ge50") or 180)
    n_tot_tickers = int(pie_extra.get("n_tickers") or 1005)
    n_for_lt50 = max(0, n_tot_tickers - n_for_ge50)

    donut_foreign_distribution = [
        {
            "label": "Asing ≥ 50%",
            "count": n_for_ge50,
            "pct": _round(n_for_ge50 / n_tot_tickers * 100, 2) if n_tot_tickers else 0.0,
            "color": "#8B5CF6",
        },
        {
            "label": "Asing < 50%",
            "count": n_for_lt50,
            "pct": _round(n_for_lt50 / n_tot_tickers * 100, 2) if n_tot_tickers else 0.0,
            "color": "#06B6D4",
        },
    ]

    mei = months.get("mei", {})
    summary_comparison = [
        {
            "category": "Total Saham Scriptless",
            "prev_trn": mei.get("total_trn"),
            "curr_trn": jun.get("total_trn"),
            "diff_trn": _round((jun.get("total_trn") or 0) - (mei.get("total_trn") or 0), 2),
            "pct": 100.0,
        },
        {
            "category": "Foreign Named",
            "prev_trn": mei.get("foreign_named_trn"),
            "curr_trn": jun.get("foreign_named_trn"),
            "diff_trn": _round((jun.get("foreign_named_trn") or 0) - (mei.get("foreign_named_trn") or 0), 2),
            "pct": jun.get("foreign_named_pct"),
        },
        {
            "category": "Foreign Hidden Player",
            "prev_trn": mei.get("foreign_hidden_trn"),
            "curr_trn": jun.get("foreign_hidden_trn"),
            "diff_trn": _round((jun.get("foreign_hidden_trn") or 0) - (mei.get("foreign_hidden_trn") or 0), 2),
            "pct": jun.get("foreign_hidden_pct"),
        },
        {
            "category": "Local Non-Retail",
            "prev_trn": mei.get("local_nonret_trn"),
            "curr_trn": jun.get("local_nonret_trn"),
            "diff_trn": _round((jun.get("local_nonret_trn") or 0) - (mei.get("local_nonret_trn") or 0), 2),
            "pct": jun.get("local_nonret_pct"),
        },
        {
            "category": "Retail",
            "prev_trn": mei.get("retail_trn"),
            "curr_trn": jun.get("retail_trn"),
            "diff_trn": _round((jun.get("retail_trn") or 0) - (mei.get("retail_trn") or 0), 2),
            "pct": jun.get("retail_pct"),
        },
    ]

    return {
        "months": months,
        "summary_comparison": summary_comparison,
        "donuts": {
            "scripless_vs_warkat": donut_scripless,
            "investor_type": donut_investor_type,
            "foreign_distribution": donut_foreign_distribution,
        },
        "top20": top20,
        "total_mktcap_trn": total_mktcap_trn,
        "warkat_trn": warkat_trn,
        "n_tickers": n_tot_tickers,
        "n_foreign_ge50": n_for_ge50,
    }
