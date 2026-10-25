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

`ownership_staging.holder_aliases` — reviewed name aliases: `alias_norm`
(primary key), `canonical_norm`, `confidence`, `reviewed_by`, `notes`, `source`,
`created_at`, `updated_at`. Aliases are name-based only. Exodus `investor_id` is
not stable across companies (Danantara is `1000000286` in BMRI/TLKM but
`1000004007` in BBRI; Permadi is `11393`/`10355`), so the ID is not used as the
join key.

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

## Alias and CT reconciliation

CT's holder table uses legacy slot keys `mei`/`jun`, but
`ct_baseline.snapshot_meta.meta` records **31 Agustus 2026** and **30 September
2026**; `month_prev`/`month_curr` are Agustus/September. The keys are slot names,
not calendar months. `services/ownership_parity.py` reads the dates from
metadata so no comparison hardcodes May/June.

Seed and reconcile:

```bash
cd /root/investowl/backend

./venv/bin/python scripts/seed_holder_aliases.py \
  --reviewed-by "orchestrator-2026-10-25"

./venv/bin/python scripts/reconcile_ct_holders.py
./venv/bin/python scripts/reconcile_ct_holders.py --tickers GOTO,ASII,ADRO
```

`services/ownership_staging.py` normalizes legal forms and titles (`PT`, `TBK`,
`PERSERO`, `LTD`, `PTE`, `LLC`, `COMPANY`, `B V`, `S A`, `IR`, `DR`, …), then
applies 17 reviewed aliases from `ALIAS_SEEDS`. The alias table covers:

- custodian/fund strings: `CITIBANK NEW YORK ... ORBIS SICAV` → `ORBIS SICAV`,
  `CITIBANK HONG KONG ... BHINNEKA HOLDINGS 22` → `BHINNEKA HOLDINGS`,
  `BOS LTD ... ANBO HOLDINGS` → `ANBO HOLDINGS`;
- short/legal names: `ASTRA` → `ASTRA INTERNATIONAL`, `MEDCO ENERGI` →
  `MEDCO ENERGI INTERNASIONAL`, `SAJIR` → `SAJIR 9`,
  `UNILEVER INDONESIA` → `UNILEVER INDONESIA HOLDING`;
- Exodus legal names: `PERUSAHAAN PERSEROAN (PERSERO) PT DANANTARA ASSET
  MANAGEMENT` → `DANANTARA ASSET MANAGEMENT`;
- two HEAL name changes: `YULISAR K` → `YULISAR KHIAT`, and
  `B P SIMORANGKIR SPOG` / `CS SG TRUST ACC CLIENT BINSAR PARASIAN
  SIMORANGKIR` → `BINSAR PARASIAN SIMORANGKIR`.

Reconciliation result (15 tickers, `mei`→2026-08-31, `jun`→2026-09-30):

- **30/30 ticker-slot comparisons exact**; **240 matched holder rows**.
- 0 percentage mismatches (tolerance 0.011 pp).
- 0 share mismatches (CT `sl` vs Exodus `scripless`, tolerance 1 share).
- 0 CT-only, 0 Exodus-only, 0 duplicate canonical rows.
- Alias resolver is exercised on AMMN, ASII, BBRI, BMRI, BRPT, GOTO, HEAL,
  SSIA, TLKM, and UNVR.
- GOTO has two Morgan Stanley entities: the PLC row matches CT 5.36% /
  63,788,060,674; the `MORGAN STANLEY` (`investor_id` 8832) row matches CT
  1.35% / 16,086,695,210.
- ASII Astra/Orbis and ADRO Adaro match exactly at Aug/Sep.
- BRPT confirms CT `sl` is scripless: 18,082,521,875 vs Exodus total
  66,910,030,165 (48,827,508,290 scrip) from July onward.

`ownership_staging.holder_aliases` contains 17 rows; the reconciliation JSON is
written to `/tmp/opencode/ownership_parity_report.json` and is not committed.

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
- `holder_aliases`: **17** reviewed rows; `reviewed_by` and `notes` populated.
- CT slot metadata: `mei`=2026-08-31, `jun`=2026-09-30 (from
  `snapshot_meta.meta`, not the key names).
- CT reconciliation: **30/30** ticker-slot comparisons exact, **240** matched
  rows, 0 percentage/share mismatches, 0 unmatched canonical rows.
- `ct_baseline.holders` remains at 7,421 rows; no production or reference table
  was written.

Tests: `tests/test_ownership_staging.py` covers parsing, duplicate ids, symbol
and date mismatches, missing ids, empty holder lists, and numeric/label
helpers. `tests/test_ownership_parity.py` covers legal-form/title normalization,
alias seed uniqueness/chain checks, alias resolution, and Indonesian CT slot
dates. The two ownership test modules: **13 passed**; the full backend suite in
the current workspace: **132 passed**.

## Caveats

- The sample is 15 tickers, not the full universe. Coverage and identity gates
  for a full backfill remain open.
- Alias coverage is validated only for the sample. New tickers will expose new
  name variants; the reconciliation CLI reports them as `CT_ONLY`/`EXO_ONLY`.
- CT slot keys `mei`/`jun` are **Aug/Sep**, not May/June. Do not compare them to
  2026-05-29/2026-06-30.
- CT's `sl_mei`/`sl_jun` are scripless holdings, not total shares. They can be
  0 even when `pct` > 0 (e.g. GOTO `Saham Anak Bangsa`), so share parity is
  skipped when CT `sl` is 0; percentage remains the primary gate.
- T5, SID history, and the curated 29-group map are not staged.
- Redistribution rights for the Stockbit feed are still unconfirmed.

## Next

1. Full backfill: 961 CT tickers × 8 periods, with `/emitten/{symbol}/info` for
   `company_id` mapping (about 2.4 hours at 60 requests/minute, resumable).
2. Run `scripts/reconcile_ct_holders.py` on the full staging set; review
   `CT_ONLY`/`EXO_ONLY` residuals and add only evidence-backed aliases.
3. Ingest category composition history for the foreign/hidden/retail family.
4. Expose a read-only API behind a flag with `source`/`as_of`/`fetched_at`
   provenance. No signal, threshold, model, retraining, or scheduler change.
5. Confirm redistribution rights before the data is served to users.
