# Creative Trader parity foundation

Status: CT ownership and Explorer parity implemented; independent data-path migration remains in progress — 15-ticker Exodus staging reconciles 30/30 exact, full backfill pending (2026-10-25).

## Goal

Bring InvestOwl to feature and behaviour parity with Creative Trader for the
ownership research experience, then replace Creative Trader's data supply with
independent SMtracker/IDX ingestion where possible.

The user supplied a license for Creative Trader on 2026-10-24. The archived copy
and its provenance caveat are in [`licenses/`](./licenses/README.md).

## Hard boundaries

- Do not change signal thresholds, model outputs, retraining, or P1 work.
- Do not use Redis `FLUSHDB`.
- Do not route `ct_baseline` data into signal tables.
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
     paths; equivalent monthly beneficial-owner lots, investor-level T5, full
     SID/composition history, and conglomerate memberships remain gaps.
   - Implement replacements incrementally only when the independent source is
     available and rights permit its use; keep unavailable fields explicitly
     unavailable rather than fabricating values.
   - Keep `ct_baseline` read-only and quarantined as a parity reference. It is
     not an input to signal generation.
2. **Coverage gaps and operationalization**
   - Expand T5 and monthly ownership coverage where lawful independent feeds
     exist; retain explicit data-quality flags for gaps.
   - Add focused regression tests for CT sort keys and continue periodic
     browser/API parity checks when the baseline or UI changes.
   - Document manual post-market-close ingestion and validation steps; do not
     schedule `run_daily.sh` in cron.

The feature/code/UI parity scope above is considered implemented, subject to
ongoing regression verification. Exact parity is bounded by the imported
baseline's coverage and the behavior of the current CT reference snapshot.

## Verification

```bash
cd /root/investowl/backend
./venv/bin/python -m pytest tests/test_ownership_pages.py -q

cd /root/investowl/frontend
npm run build
```

Backend smoke checks:

- `/api/v1/ownership/stock/ABDA`
- `/api/v1/ownership/groups`
- `/api/v1/ownership/groups/astra-group`
- `/api/v1/ownership/explorer`
