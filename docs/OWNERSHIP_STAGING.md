# Ownership staging ingest — 25 Oct 2026

Status: implemented and verified. Writes only to the isolated
`ownership_staging` schema. Not exposed through the API, not imported by the
signal path, and not used by the scheduler.

## Scope

- 15 tickers × 8 monthly periods (2026-02-27 … 2026-09-30) = **120 period rows**
  and **955 holder rows**.
- Tickers: ADRO, AMMN, ASII, BBCA, BBRI, BELI, BMRI, BRPT, GOTO, HEAL, SSIA,
  TLKM, TOWR, UNVR, WOOD.
- The five extra tickers (BELI, HEAL, SSIA, TOWR, WOOD) were added so Dwimuria's
  full six-company portfolio can be checked from staging.
- Only the named >1% holder family is staged. Category composition history
  (`/insider/shareholding/composition/...`) is still probe-only.

## Schema

`ownership_staging.ingest_runs` — batch audit: `batch_id`, `source`,
`started_at`, `finished_at`, ticker/period/holder counts, `status`.

`ownership_staging.periods` — one row per ticker/report date: `company_id`,
`report_date_label`, `holder_total_shares`, `holder_total_pct`, `holder_count`,
`first_available_date`, `last_available_date`, `source`, `source_endpoint`,
`batch_id`, `fetched_at`.

`ownership_staging.holders` — one row per ticker/report date/investor:
`investor_id`, name, investor type/classification/location/nationality/domicile,
`pct`, total/scrip/scripless shares, previous shares/pct, change shares/pct and
scrip/scripless change, `source`, `batch_id`, `fetched_at`.

Primary keys: `(ticker, report_date)` for periods and
`(ticker, report_date, investor_id)` for holders. The holders table has a
composite foreign key to periods with `ON DELETE CASCADE`.

## Ingest

```bash
cd /root/investowl/backend

# Validate only
./venv/bin/python scripts/ingest_ownership_staging.py \
  --dir /tmp/opencode/ownership_probe/holders --dry-run

# Ingest everything in the directory
./venv/bin/python scripts/ingest_ownership_staging.py \
  --dir /tmp/opencode/ownership_probe/holders

# Ingest a subset
./venv/bin/python scripts/ingest_ownership_staging.py \
  --dir /tmp/opencode/ownership_probe/holders --tickers BBCA,BBRI
```

Payload files must be named `TICKER_YYYY-MM-DD.json`. The parser validates the
symbol, the report date label, the company id, the presence of holders, and the
uniqueness of `investor_id` within a period. A period with no holders is
rejected rather than silently stored.

The payload is treated as the authoritative full snapshot for its
ticker/period: the ingest deletes the existing holder rows for that key and
re-inserts them inside one transaction. Re-running is idempotent. The latest
full run used batch `939d8f34-20e3-4595-b42a-92554ff86415`; four runs are
recorded as `completed`.

## Verification

- 120 periods, 955 holders, 15 tickers, 8 dates.
- `holder_count` mismatches: **0**.
- Max difference between `holder_total_pct` and the sum of holder percentages:
  **0.000000**.
- Max difference between `holder_total_shares` and the sum of holder shares:
  **0**.
- Null provenance (`source`, `batch_id`, `fetched_at`): **0**.
- Null `pct` or `total_shares`: **0**.
- Re-running the full ingest leaves the row counts unchanged and produces a
  single batch id across all holder rows.
- BBCA 2026-06-30: the four staged holders match CT's four holders on name and
  percentage; scrip/scripless also match the source payload.
- Dwimuria 2026-09-30: **6/6** staged tickers match CT percentages exactly —
  BBCA 54.94, BELI 4.76, HEAL 3.64, SSIA 10.24, TOWR 19.95, WOOD 1.09.
- `ct_baseline.holders` remains at 7,421 rows; no production or reference table
  was written.

Tests: `tests/test_ownership_staging.py` covers parsing, duplicate ids, symbol
and date mismatches, missing ids, empty holder lists, and numeric/label
helpers. The ownership test set is 35 passed.

## Caveats

- The sample is 15 tickers, not the full universe. Coverage and identity gates
  for a full backfill remain open.
- Alias reconciliation is not implemented as a table yet. The probe found 33 CT
  rows unmatched in May/June, mostly naming variants.
- CT's `sl_mei`/`sl_jun` are scripless holdings, not total shares; percentage
  plus Exodus' own share breakdown is the parity surface.
- T5, SID history, and the curated 29-group map are not staged.
- Redistribution rights for the Stockbit feed are still unconfirmed.

## Next

1. Full backfill: 961 CT tickers × 8 periods, with `/emitten/{symbol}/info` for
   `company_id` mapping (about 2.4 hours at 60 requests/minute, resumable).
2. Add a reviewed `holder_aliases` table and run the May/June identity and
   percentage gates against `ct_baseline`.
3. Ingest category composition history for the foreign/hidden/retail family.
4. Expose a read-only API behind a flag with `source`/`as_of`/`fetched_at`
   provenance. No signal, threshold, model, retraining, or scheduler change.
5. Resolve the documented residuals (GOTO/Morgan Stanley, ASII/Astra, ADRO
   denominator, BRPT/Prajogo, BBCA/Government of Norway) before claiming 100%.
6. Confirm redistribution rights before the data is served to users.
