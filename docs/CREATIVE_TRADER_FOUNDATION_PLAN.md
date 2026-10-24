# Creative Trader parity foundation

Status: in progress, 2026-10-24.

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
- Explorer can deep-link to a ticker or investor.

## Remaining parity work

1. **By Investor**
   - CT holdings table using `sl_mei`/`sl_jun`, status `new`/`out`, value, change.
   - Portfolio total value using `sl_jun × meta.price`.
   - Buy/Sell/Net value and counts from `sl_jun − sl_mei`.
   - Peak-capital G/L for the current T5 month.
   - Cross-stock T5 table sorted by date descending, then ticker.
   - Autocomplete from CT investor index including the names missing from it.
2. **Explorer**
   - Categories: Kepemilikan, Transaksi, Advanced.
   - Modes: By Stocks, By Investors.
   - Ownership delta aggregation and SID conditions.
   - Transaction aggregation over all T5 rows.
   - 18 advanced conditions (14 stock, 4 investor), including market-cap,
     retail, portfolio, and 3-month trend buckets.
   - Server-side sort, pagination, CSV, and active-filter chips.
3. **UI parity**
   - Match CT tab naming, column order, labels, badges, and period labels.
   - Keep InvestOwl design-system components rather than copying static HTML.
4. **Independent data path**
   - Replace CT-only inputs with SMtracker/IDX ingestion as equivalent data
     becomes available.
   - Keep CT baseline as a quarantined parity reference until then.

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
