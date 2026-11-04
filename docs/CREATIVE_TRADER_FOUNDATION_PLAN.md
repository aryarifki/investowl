# Creative Trader parity foundation

Status: CT ownership and Explorer parity implemented; independent ownership
staging and a dedicated backfill are implemented — the 15-ticker holder sample
reconciles 30/30 exact, the five-ticker chart `Foreign` series matches CT
`pct_asing`, and the full-universe run is paused at 110/1005 (resumable,
2026-10-25).

## Goal

Bring InvestOwl to feature and behaviour parity with Creative Trader for the
ownership research experience, then replace Creative Trader's data supply with
independent SMtracker/IDX ingestion where possible.

The user supplied a license for Creative Trader on 2026-10-24. The archived copy
and its provenance caveat are in [`licenses/`](./licenses/README.md).

## Operational boundaries (Updated 2026-11-05)

- Macro IHSG Canary evaluation continues undisturbed in background; signal engineering and P1 backlog are decoupled and unfrozen per project owner mandate.
- Do not use Redis `FLUSHDB` or `FLUSHALL`; use safe scanning/purging.
- Do not route `ct_baseline` unverified data into live signal tables (use verified `ownership_staging` data for feature extraction).
- Keep the existing InvestOwl auth gate; no Basic/Premium or billing changes.
- Keep `run_daily.sh` out of cron; the pipeline runs manually after market close.
- Missing data stays missing. No synthetic fallback values.
- Ownership APIs stay read-only.

## Data layout

The importer `backend/scripts/import_ct_baseline.py` recreates the isolated
schema `ct_baseline` from:

- `/root/ct-recon/data/db.json`
- `/root/ct-recon/data/aux.json`

Imported tables:

| Table | Purpose |
|---|---|
| `snapshot_meta` | CT metadata, month keys, import provenance |
| `ticker_meta` | issuer, conglomerate, market cap, shares, price, free float |
| `holders` | monthly holder rows with `mei`/`jun` lots and percentages |
| `pct_history` | monthly foreign, foreign-hidden, and retail percentages |
| `investor_holdings` | reverse index of holders by investor |
| `investor_index` | CT autocomplete totals |
| `t5_transactions` | T5 broker/investor transactions |
| `sid_history` | monthly SID history |
| `ohlc_latest` | latest close per ticker |
| `groups`, `group_members` | 29 CT conglomerate groups |

Re-import command:

```bash
cd /root/investowl/backend
./venv/bin/python scripts/import_ct_baseline.py --source /root/ct-recon
```

## What is already implemented

- `ct_baseline` importer and read-only helper layer.
- Isolated `ownership_staging` schema for six source-backed Exodus families:
  `company_meta`, `holders`/`periods`, `composition_periods`/`items`,
  `ownership_chart_snapshots`/`points`, `majorholder_movements`, and
  `ubo_snapshots`/`owners`, plus `backfill_state`, `holder_aliases`, and
  read-only `investor_holdings`/`investor_index` views. Every family carries
  `source`/`batch_id`/`fetched_at` provenance.
- Dedicated resumable backfill CLI
  `backend/scripts/backfill_ownership.py` with universe/period/family selection,
  `--dry-run`, `--report`, `--json`, idempotent replacement, and a shared rate
  limit.
- Non-fatal `ownership_hook.py` integration in `backfill_daily.py`,
  `backfill_monthly.py`, `backfill_fundamentals.py`, `backfill_foreign_flow.py`,
  and `backfill_index_summary.py`. Ownership failure never aborts the broker or
  signal pipeline; `OWNERSHIP_BACKFILL_ENABLED=0` disables it and each caller has
  `--skip-ownership`.
- Live verification: 30/30 holder ticker-slot comparisons exact on the
  15-ticker Aug/Sep sample; chart `Foreign` matches CT `pct_asing` to four
  decimals on BBCA/BBRI/GOTO/ASII/UNVR; composition valid periods only (source
  corruption is skipped, not repaired); majorholder and UBO staged but not
  relabeled as T5 or the 29-group map.
- Stock ownership response enriched with CT holders, composition history, SID,
  T5 transactions/summary, market cap, and data-quality flags.
- 29-group dashboard with CT constituents, market cap, SID, T5, and group
  network resolution.
- Stock UI for CT holders, T5, SID trend, composition, and quality flags.
- Group UI for 29 groups, market-cap columns, CT ownership columns, and T5.
- `company_shares` reference table and IDX shares backfill; used only for market
  cap, never for signals.
- CT investor search/detail, portfolio valuation, peak-capital G/L, and
  cross-stock T5 transactions.
- CT Explorer is the default at `/explorer`; the legacy snapshot screener is
  preserved at `/explorer?source=snapshot`.
- Explorer supports Kepemilikan, Transaksi, and Advanced categories in
  By Stocks and By Investors modes, with CT conditions, filters, sort,
  pagination, CSV, active filter pills, and ticker/investor deep links.
- CT Explorer labels, table columns/order, chips, period labels, default
  ordering, and current baseline counts have been checked against the running
  Creative Trader behavior.
- Ownership tabs and selected-investor state are URL-driven for reliable deep
  links.

## Remaining work

1. **Independent data path**
   - The field-by-field source inventory and migration gates are documented in
     [`OWNERSHIP_DATA_SOURCE_PARITY.md`](./OWNERSHIP_DATA_SOURCE_PARITY.md).
   - Coverage is measured with `backend/scripts/ownership_source_audit.py`;
     stock responses expose per-field provenance (`profile.sources`,
     `profile.market_cap_basis`) and label the quarantined baseline as static
     reference data.
   - Current price, shares, and issuer-profile fields have IDX acquisition
     paths. Monthly beneficial-owner lots, composition, Local/Foreign chart,
     majorholder movements, and UBO are now staged from Exodus in
     `ownership_staging`; the full-universe run is paused at 110/1005 and is
     resumable.
   - Investor-level T5, broad SID history, and the validated 29-group map remain
     gaps. Composition is source-corrupt for some periods and is staged only
     where internally valid. Chart has no foreign `<1%` or retail split.
   - Implement replacements incrementally only when the independent source is
     available and rights permit its use; keep unavailable fields explicitly
     unavailable rather than fabricating values.
   - Keep `ct_baseline` read-only and quarantined as a parity reference. It is
     not an input to signal generation.
2. **Coverage gaps and operationalization**
   - Finish the full 1,005-ticker × 8-period run, then measure per-family
     coverage/freshness from `backfill_state` and `ingest_runs`. Reconcile
     full-universe holder aliases and review `CT_ONLY`/`EXO_ONLY` residuals.
   - Expand T5 and SID only where lawful independent feeds exist; retain
     explicit data-quality flags for gaps. Do not relabel majorholder as T5 or
     UBO as the 29-group map.
   - Add focused regression tests for CT sort keys and continue periodic
     browser/API parity checks when the baseline or UI changes.
   - Document manual post-market-close ingestion and validation steps; do not
     schedule `run_daily.sh` in cron. Ownership runs inside the existing
     backfill scripts and is non-fatal.

The feature/code/UI parity scope above is considered implemented, subject to
ongoing regression verification. Exact parity is bounded by the imported
baseline's coverage and the behavior of the current CT reference snapshot.

## Verification

```bash
cd /root/investowl/backend
./venv/bin/python -m pytest tests/test_ownership_pages.py -q
./venv/bin/python -m pytest \
  tests/test_ownership_backfill.py tests/test_ownership_staging.py \
  tests/test_ownership_parity.py tests/test_ownership_sources.py -q
./venv/bin/python scripts/backfill_ownership.py --report

cd /root/SMtracker
./venv/bin/python -m unittest tests.test_ownership_hook -v

cd /root/investowl/frontend
npm run build
```

Backend smoke checks:

- `/api/v1/ownership/stock/ABDA`
- `/api/v1/ownership/groups`
- `/api/v1/ownership/groups/astra-group`
- `/api/v1/ownership/explorer`
