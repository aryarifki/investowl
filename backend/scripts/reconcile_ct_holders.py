"""Read-only reconciliation of CT holder slots against Exodus staging.

CT's ``mei``/``jun`` holder columns are resolved through
``ct_baseline.snapshot_meta.meta`` (currently 31 Aug / 30 Sep 2026), not their
legacy key names. Names are normalized and reviewed aliases are applied before
matching.

Usage (from ``/root/investowl/backend``)::

    ./venv/bin/python scripts/seed_holder_aliases.py
    ./venv/bin/python scripts/reconcile_ct_holders.py
    ./venv/bin/python scripts/reconcile_ct_holders.py --tickers GOTO,ASII,ADRO
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import psycopg2
from psycopg2.extras import RealDictCursor

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from config import settings  # noqa: E402
from services.ownership_parity import ct_holder_periods  # noqa: E402
from services.ownership_staging import (  # noqa: E402
    canonical_holder_name,
    load_alias_map,
    normalize_holder_name,
)

PCT_TOLERANCE = 0.011
SHARE_TOLERANCE = 1
DEFAULT_JSON_OUT = "/tmp/opencode/ownership_parity_report.json"


def _split(value: str | None) -> list[str] | None:
    if not value:
        return None
    items = [item.strip().upper() for item in value.split(",") if item.strip()]
    return items or None


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fetch(conn, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]


def _group(
    rows: list[dict[str, Any]],
    *,
    pct_key: str,
    alias_map: dict[str, str],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Group rows by canonical name, ignoring zero/null pct rows.

    CT contains historical duplicate rows around name changes (e.g. Yulisar K
    and Yulisar Khiat). They map to one canonical; the highest non-zero pct wins
    for the slot and the duplicate is reported separately.
    """
    grouped: dict[str, dict[str, Any]] = {}
    zero: list[dict[str, Any]] = []
    for row in rows:
        name = str(row.get("name") or "")
        pct = _num(row.get(pct_key))
        canonical = canonical_holder_name(name, alias_map)
        if pct is None or pct <= 0:
            zero.append(
                {
                    "name": name,
                    "canonical": canonical,
                    "pct": pct,
                    "investor_id": row.get("investor_id"),
                }
            )
            continue

        entry = grouped.setdefault(
            canonical,
            {
                "canonical": canonical,
                "name": name,
                "pct": pct,
                "row": dict(row),
                "rows": [],
            },
        )
        entry["rows"].append(dict(row))
        if pct > entry["pct"]:
            entry["name"] = name
            entry["pct"] = pct
            entry["row"] = dict(row)
    return grouped, zero


def _reconcile(
    conn,
    *,
    ticker: str,
    slot: str,
    report_date,
    alias_map: dict[str, str],
) -> dict[str, Any]:
    ct_rows = _fetch(
        conn,
        """
        SELECT name, pct_mei, sl_mei, pct_jun, sl_jun
        FROM ct_baseline.holders
        WHERE ticker = %s
        """,
        (ticker,),
    )
    exo_rows = _fetch(
        conn,
        """
        SELECT investor_id, name, pct, scripless, total_shares
        FROM ownership_staging.holders
        WHERE ticker = %s AND report_date = %s
        """,
        (ticker, report_date),
    )

    ct_grouped, ct_zero = _group(ct_rows, pct_key=f"pct_{slot}", alias_map=alias_map)
    exo_grouped, exo_zero = _group(exo_rows, pct_key="pct", alias_map=alias_map)

    matched: list[dict[str, Any]] = []
    ct_only: list[dict[str, Any]] = []
    exo_only: list[dict[str, Any]] = []
    alias_hits: set[str] = set()

    for canonical in sorted(set(ct_grouped) | set(exo_grouped)):
        c = ct_grouped.get(canonical)
        e = exo_grouped.get(canonical)
        if c and e:
            c_sl = _num(c["row"].get(f"sl_{slot}"))
            e_scripless = _num(e["row"].get("scripless"))
            delta_shares = None
            if c_sl is not None and c_sl > 0 and e_scripless is not None:
                delta_shares = c_sl - e_scripless
            if canonical != normalize_holder_name(c["name"]):
                alias_hits.add(canonical)
            if canonical != normalize_holder_name(e["name"]):
                alias_hits.add(canonical)
            matched.append(
                {
                    "canonical": canonical,
                    "ct_name": c["name"],
                    "exo_name": e["name"],
                    "ct_pct": c["pct"],
                    "exo_pct": e["pct"],
                    "delta_pct": c["pct"] - e["pct"],
                    "ct_sl": c_sl,
                    "exo_scripless": e_scripless,
                    "delta_shares": delta_shares,
                    "ct_rows": c["rows"],
                    "exo_rows": e["rows"],
                }
            )
        elif c:
            ct_only.append(
                {
                    "canonical": canonical,
                    "ct_name": c["name"],
                    "ct_pct": c["pct"],
                    "ct_sl": _num(c["row"].get(f"sl_{slot}")),
                    "ct_rows": c["rows"],
                }
            )
        else:
            exo_only.append(
                {
                    "canonical": canonical,
                    "exo_name": e["name"],
                    "exo_pct": e["pct"],
                    "exo_scripless": _num(e["row"].get("scripless")),
                    "exo_rows": e["rows"],
                }
            )

    pct_mismatches = [
        item for item in matched if abs(item["delta_pct"]) > PCT_TOLERANCE
    ]
    share_mismatches = [
        item
        for item in matched
        if item["delta_shares"] is not None
        and abs(item["delta_shares"]) > SHARE_TOLERANCE
    ]
    share_unavailable = [
        item
        for item in matched
        if item["ct_sl"] is None or item["ct_sl"] == 0
    ]
    ct_duplicates = [
        {
            "canonical": canonical,
            "rows": entry["rows"],
        }
        for canonical, entry in ct_grouped.items()
        if len(entry["rows"]) > 1
    ]
    exo_duplicates = [
        {
            "canonical": canonical,
            "rows": entry["rows"],
        }
        for canonical, entry in exo_grouped.items()
        if len(entry["rows"]) > 1
    ]

    max_abs_pct_delta = (
        max(abs(item["delta_pct"]) for item in matched) if matched else None
    )
    exact = len(matched) - len(
        {
            item["canonical"]
            for item in pct_mismatches + share_mismatches
        }
    )

    return {
        "ticker": ticker,
        "slot": slot,
        "report_date": report_date.isoformat(),
        "ct_rows": len(ct_rows),
        "ct_nonzero": len(ct_grouped),
        "ct_zero": len(ct_zero),
        "ct_zero_names": [item["name"] for item in ct_zero],
        "exo_rows": len(exo_rows),
        "exo_nonzero": len(exo_grouped),
        "exo_zero": len(exo_zero),
        "matched": len(matched),
        "exact": exact,
        "pct_mismatches": pct_mismatches,
        "share_mismatches": share_mismatches,
        "share_unavailable": share_unavailable,
        "ct_only": ct_only,
        "exo_only": exo_only,
        "ct_duplicates": ct_duplicates,
        "exo_duplicates": exo_duplicates,
        "max_abs_pct_delta": max_abs_pct_delta,
        "alias_hits": sorted(alias_hits),
    }


def _print_summary(rows: list[dict[str, Any]], alias_count: int) -> None:
    print(f"Aliases loaded: {alias_count}")
    print(
        f"{'Ticker':<7} {'Slot':<4} {'Date':<11} "
        f"{'CTnz':>4} {'EXOnz':>5} {'Match':>5} {'Exact':>5} "
        f"{'PctD':>4} {'ShrD':>4} {'CTonly':>6} {'EXOonly':>7} {'MaxPctD':>8}"
    )
    for item in rows:
        max_delta = item["max_abs_pct_delta"]
        print(
            f"{item['ticker']:<7} {item['slot']:<4} {item['report_date']:<11} "
            f"{item['ct_nonzero']:>4} {item['exo_nonzero']:>5} "
            f"{item['matched']:>5} {item['exact']:>5} "
            f"{len(item['pct_mismatches']):>4} {len(item['share_mismatches']):>4} "
            f"{len(item['ct_only']):>6} {len(item['exo_only']):>7} "
            f"{'' if max_delta is None else f'{max_delta:.4f}':>8}"
        )


def _print_residuals(rows: list[dict[str, Any]], *, verbose: bool) -> None:
    printed_header = False
    for item in rows:
        issues = (
            item["pct_mismatches"]
            or item["share_mismatches"]
            or item["ct_only"]
            or item["exo_only"]
            or item["ct_duplicates"]
            or item["exo_duplicates"]
        )
        if not issues and not verbose:
            continue
        if not printed_header:
            print("\nResiduals:")
            printed_header = True
        print(f"  {item['ticker']} {item['slot']} {item['report_date']}")
        if verbose:
            print(
                f"    rows: CT={item['ct_rows']} (nonzero {item['ct_nonzero']}, "
                f"zero {item['ct_zero']}), EXO={item['exo_rows']} "
                f"(nonzero {item['exo_nonzero']})"
            )
            if item["ct_zero_names"]:
                print(f"    CT zero: {', '.join(item['ct_zero_names'])}")
        for mismatch in item["pct_mismatches"]:
            print(
                f"    PCT    {mismatch['ct_name']} / {mismatch['exo_name']}: "
                f"CT {mismatch['ct_pct']:.2f} vs EXO {mismatch['exo_pct']:.2f} "
                f"(delta {mismatch['delta_pct']:+.2f})"
            )
        for mismatch in item["share_mismatches"]:
            print(
                f"    SHARES {mismatch['ct_name']} / {mismatch['exo_name']}: "
                f"CT sl {mismatch['ct_sl']:.0f} vs EXO scripless "
                f"{mismatch['exo_scripless']:.0f} "
                f"(delta {mismatch['delta_shares']:+.0f})"
            )
        for row in item["ct_only"]:
            print(f"    CT_ONLY  {row['ct_name']} {row['ct_pct']:.2f}")
        for row in item["exo_only"]:
            ids = ",".join(str(r.get("investor_id")) for r in row["exo_rows"])
            print(f"    EXO_ONLY {row['exo_name']} {row['exo_pct']:.2f} id={ids}")
        for row in item["ct_duplicates"]:
            names = ", ".join(str(r.get("name")) for r in row["rows"])
            print(f"    CT_DUP   {names}")
        for row in item["exo_duplicates"]:
            names = ", ".join(str(r.get("name")) for r in row["rows"])
            print(f"    EXO_DUP  {names}")


def _has_strict_failure(rows: list[dict[str, Any]]) -> bool:
    for item in rows:
        if (
            item["pct_mismatches"]
            or item["share_mismatches"]
            or item["ct_only"]
            or item["exo_only"]
            or item["ct_duplicates"]
            or item["exo_duplicates"]
        ):
            return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Reconcile CT holder slots against Exodus staging"
    )
    parser.add_argument("--tickers", help="Comma-separated ticker filter")
    parser.add_argument(
        "--json-out",
        default=DEFAULT_JSON_OUT,
        help=f"JSON report path (default: {DEFAULT_JSON_OUT})",
    )
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit 1 on any mismatch, unmatched canonical, or duplicate",
    )
    args = parser.parse_args()

    conn = psycopg2.connect(settings.DATABASE_URL)
    conn.autocommit = True
    try:
        alias_map = load_alias_map(conn)
        periods = ct_holder_periods(conn)
        tickers = _split(args.tickers)
        if not tickers:
            tickers = [
                row["ticker"]
                for row in _fetch(
                    conn,
                    "SELECT DISTINCT ticker FROM ownership_staging.periods ORDER BY ticker",
                    (),
                )
            ]

        print(
            "CT holder slots: "
            + ", ".join(f"{slot}={periods[slot]}" for slot in ("mei", "jun"))
        )
        results = []
        for ticker in tickers:
            for slot in ("mei", "jun"):
                results.append(
                    _reconcile(
                        conn,
                        ticker=ticker,
                        slot=slot,
                        report_date=periods[slot],
                        alias_map=alias_map,
                    )
                )
    finally:
        conn.close()

    _print_summary(results, len(alias_map))
    _print_residuals(results, verbose=args.verbose)

    if args.json_out:
        path = Path(args.json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "ct_periods": {slot: periods[slot].isoformat() for slot in periods},
                    "alias_count": len(alias_map),
                    "results": results,
                },
                indent=2,
                default=str,
            )
        )
        print(f"\nJSON report: {path}")

    if args.strict and _has_strict_failure(results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
