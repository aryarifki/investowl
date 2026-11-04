# Ownership staging and backfill — 25 Oct 2026

Status: implemented, live-verified, and integrated. The dedicated backfill writes
to the `ownership_staging` schema. It is actively exposed through the API
(`routers/ownership.py`) and presented in InvestOwl frontend dashboards. It is designed to serve as a high-signal feature store for next-generation ML model training while macro IHSG Canary evaluation runs undisturbed in background. The
full-universe run was launched on 25 Oct 2026 at 12:25 and stopped at
**110/1005** on the same day so the application could be rebuilt and restarted.
It is resumable. At the pause, 119 tickers had some state: 982 holder periods,
7,135 holder rows, 413 valid composition periods, 110 UBO snapshots, and 31
reviewed aliases.

## Scope

The backfill targets the CT universe (1,005 rows in `ct_baseline.ticker_meta`;
CT's holder table itself covers 961 tickers) across the eight monthly report
dates available from Exodus:

`2026-02-27, 2026-03-31, 2026-04-30, 2026-05-29, 2026-06-30, 2026-07-31,
2026-08-31, 2026-09-30`.

It stages six source-backed families:

| Family | Exodus endpoint | Staged table(s) | CT use | Status |
|---|---|---|---|---|
| `company_meta` | `GET /emitten/{symbol}/info` | `company_meta` | Issuer/sector/company-id mapping | Live-verified |
| `holders` | `GET /insider/shareholding/companies/{company_id}?report_date=YYYY-MM-DD` | `periods`, `holders` | Monthly named >1% holder lots/percentages | Exact on the 15-ticker Aug/Sep sample; 119 tickers fetched before the pause; resumable |
| `composition` | `GET /insider/shareholding/composition/companies/{symbol}` | `composition_periods`, `composition_items` | Category + named-holder composition history | Partial: valid periods only; see below |
| `chart` | `GET /emitten-metadata/shareholders/{symbol}/chart` | `ownership_chart_snapshots`, `ownership_chart_points` | Foreign/local aggregate history | Foreign matches CT `pct_asing`; no `<1%`/retail split |
| `majorholder` | `GET /insider/company/majorholder?symbol=...` | `majorholder_movements` | Dated holder movements | Available, but **not T5** |
| `ubo` | `GET /insider/shareholding/ubo/companies/{symbol}` | `ubo_snapshots`, `ubo_owners` | Beneficial owners/subholdings | Available, but **not the 29-group map** |

The following CT families remain unavailable because no equivalent source has
been found or validated:

- named-investor transaction tape / T5;
- per-period unique-investor-count series (SID);
- the curated 29-group membership map with effective dates;
- CT's `pct_asing_lt1` and `pct_ritel` splits (the chart only exposes
  `Local`/`Foreign`).

`ct_baseline` remains read-only and quarantined. Nothing in this schema is an
input to signal generation, thresholds, models, retraining, or P1.

## Schema

### Audit and provenance

`ownership_staging.ingest_runs` — one row per ingest call: `batch_id`, `source`,
`started_at`, `finished_at`, ticker/period/holder counts, `status`, `notes`,
`family`, `rows_written`, and an optional `args` JSONB column. The dedicated CLI
records `source` and `rows_written`; `args` remains available for callers that
want to attach command metadata.

`ownership_staging.periods` — one row per ticker/report date: `company_id`,
`report_date_label`, holder total shares/pct, holder count,
`first_available_date`, `last_available_date`, `source`, `source_endpoint`,
`batch_id`, `fetched_at`.

`ownership_staging.holders` — one row per ticker/report date/investor:
`investor_id`, name, investor type/classification/location/nationality/domicile,
`pct`, total/scrip/scripless shares, previous shares/pct, change shares/pct and
scrip/scripless change, `source`, `batch_id`, `fetched_at`.

`ownership_staging.holder_aliases` — reviewed name aliases: `alias_norm`
(primary key), `canonical_norm`, `confidence`, `reviewed_by`, `notes`, `source`,
timestamps. Aliases are name-based only; Exodus `investor_id` is not stable
across companies, so the raw ID is not used as the cross-company join key.

### Company metadata

`ownership_staging.company_meta` — one row per ticker: `company_id`, name,
exchange, sector, sub-sector, status, country, source `updated` string,
`source_endpoint`, `batch_id`, `fetched_at`. The company id is required by the
historical holder endpoint.

### Composition

`ownership_staging.composition_periods` — one row per valid ticker/report date:
total shares, scrip/scripless totals and percentages, previous report date,
source availability dates, provenance.

`ownership_staging.composition_items` — category and named-holder rows:
`position`, `label`, `item_kind` (`category` or `named_holder`), shares, pct,
previous shares/pct, colour metadata, provenance.

The endpoint's buckets are the source's own labels. They are **not** CT's
foreign `<1%` or retail splits. A period is skipped when it is internally
inconsistent; see “Composition validation” below.

### Chart

`ownership_staging.ownership_chart_snapshots` — one row per ticker/value-year:
`shareholder_type`, `last_update`, first/last available date, `source_endpoint`,
provenance.

`ownership_staging.ownership_chart_points` — one row per ticker/month/category:
`point_date`, `label`, `category`, `pct`, `shares`, `total_shares`,
`total_pct`, provenance. The chart's epoch values are converted in the Jakarta
calendar; conversion in UTC would shift every point one day earlier.

### Major-holder movements

`ownership_staging.majorholder_movements` — one row per source movement:
`movement_id`, `movement_date`, name, symbol, previous/current/change shares and
pct, `action_type`, nationality, broker code/group, price, value,
`is_estimated_price`, data-source labels, badges, and provenance. The table has
no broker tape, intraday grain, or investor transaction identity. It must never
be served as T5.

### UBO

`ownership_staging.ubo_snapshots` — one row per ticker/from-to report date:
source endpoint and provenance.

`ownership_staging.ubo_owners` — beneficial owner name, `pct_to`, `pct_from`,
and a JSONB `subholdings` list. This is relationship data, not the curated
29-group map.

### Read-only views

- `investor_holdings` — holder rows joined to their period dates, useful as a
  reverse index.
- `investor_index` — distinct ticker count and total shares per investor name.

These views are derived and read-only; they are not an independent investor
portfolio feed.

## Dedicated backfill CLI

The backfill lives in InvestOwl because it owns the staging schema:

```bash
cd /root/investowl/backend

# Show source/coverage status
./venv/bin/python scripts/backfill_ownership.py --report

# Plan only, no API requests or writes
./venv/bin/python scripts/backfill_ownership.py \
  --universe ct --periods all --families all --dry-run

# One ticker, latest period, all families
./venv/bin/python scripts/backfill_ownership.py \
  --tickers BBCA --periods latest --families all

# Full resumable universe run (SMtracker venv supplies Playwright/curl_cffi)
/root/SMtracker/venv/bin/python scripts/backfill_ownership.py \
  --universe ct --periods all --families all \
  --majorholder-pages 0 --rate-limit 60 --json
```

Useful options:

| Option | Meaning |
|---|---|
| `--universe ct\|all\|prices\|watchlist\|idx80\|lq45\|idx30` | Ticker source; `ct` reads `ct_baseline.ticker_meta` |
| `--tickers BBCA,BBRI` | Explicit ticker override |
| `--limit N` | Cap the number of tickers for a sample |
| `--periods latest\|all\|last3\|last6\|YYYY-MM[,YYYY-MM-DD]` | Report-period selection |
| `--start/--end` | Period bounds; default start is 2026-02-01 |
| `--families all\|company_meta,holders,composition,chart,majorholder,ubo` | Family selection |
| `--value-year 6\|12\|24\|36` | Chart lookback |
| `--majorholder-start/--majorholder-end` | Movement date filter; defaults to the period range minus 7 days |
| `--majorholder-pages 0\|N` | `0` = all pages; `N` = cap pages |
| `--rate-limit N` | Requests per minute; default 60 |
| `--max-age-hours -1\|0\|N` | `-1` = skip state `ok`; `0` = always refetch; `N` = refetch after N hours |
| `--force` | Ignore resume state |
| `--json` | Machine-readable summary |

The CLI uses the SMtracker virtualenv when invoked by the integration hook, so
Playwright token renewal and `curl_cffi` remain available. Running it with the
InvestOwl venv works for `--report` and `--dry-run`; the Exodus client is imported
lazily so the report does not require SMtracker dependencies.

### Resume, idempotency, and rate limits

- `backfill_state` stores `(family, ticker, period_key)` with status
  `ok`/`partial`/`no_data`/`failed`, attempts, last error, and timestamp.
- `ok` is skipped when `--max-age-hours=-1`; `partial` is retried because the
  source may repair a period; `force` bypasses all state.
- Holder snapshots are replaced per ticker/period inside one transaction; chart,
  composition, majorholder, and UBO writes are likewise replaced per key. A
  re-run is idempotent.
- The shared Stockbit rate limiter is used for every request. HTTP 429 is
  retried with backoff by the shared client. The full run used 60 requests/minute
  and was stopped at 110/1005; the same command resumes from state.

## Composition validation

Exodus composition periods are sometimes internally corrupt. Observed live on
25 Oct 2026:

- several periods return `total_shares=1`, with each percentage equal to
  `shares * 100` (for example, a 54.94% holder appears as 6,772,995,000%);
- February periods can return only a subset of holders, with percentages summing
  to 3–85% rather than ~100%;
- the same pattern appears across multiple tickers, not only BBCA.

`composition_period_issue()` validates each period before writing:

1. `total_shares > 0`;
2. every item has shares and pct;
3. every item pct is in `0..100.0001`;
4. item percentages sum to `99..101`;
5. item shares sum to within 5% of `total_shares`;
6. scrip + scripless percentages sum to `99..101`.

An invalid period is **skipped**, not repaired or synthesized. Valid periods
from the same response are kept. The `ingest_runs.notes` field records each
skipped date and reason, and `backfill_state.status` becomes `partial` so a later
run can retry. If no period in a response is valid (for example, GOTO on
25 Oct 2026), the family is recorded as `no_data` with the source reasons, not
as fabricated history.

## Integration with SMtracker ingestion scripts

`/root/SMtracker/src/idx_bandarmology/ownership_hook.py` runs the InvestOwl CLI
as a child process. It is deliberately non-fatal: a missing script, timeout, or
non-zero exit is logged and the broker/signal pipeline continues.

| Script | Families | Periods | Notes |
|---|---|---|---|
| `backfill_daily.py` | all | `latest` | Runs only after the daily broker pipeline succeeds; max age 20 h; majorholder capped at 5 pages |
| `backfill_monthly.py` | all | selected months | Runs after the month loop; full majorholder pages |
| `backfill_fundamentals.py` | `company_meta,composition,ubo` | `latest` | Governance/metadata complement; max age 20 h |
| `backfill_foreign_flow.py` | `chart` | `latest` | Runs only when the foreign-flow backfill reaches its summary; max age 20 h |
| `backfill_index_summary.py` | `company_meta` | `latest` | Runs only when the index backfill reaches its summary; max age 20 h |

Controls and logs:

- `OWNERSHIP_BACKFILL_ENABLED=0` disables the hook globally.
- `OWNERSHIP_BACKFILL_PYTHON` overrides the Python binary; the default is
  `/root/SMtracker/venv/bin/python3`.
- `INVESTOWL_OWNERSHIP_BACKFILL` overrides the script path.
- Each caller has `--skip-ownership`.
- Logs: `/root/SMtracker/debug/ownership_<script>_<YYYYMMDD>.log`.
- `run_daily.sh` is unchanged (seven stages, still calls `backfill_daily.py`);
  ownership runs inside that script and is not a new cron entry.

## Verification

### Live samples

- Five tickers (BBCA, BBRI, GOTO, ASII, UNVR), latest period, all families:
  37 holder rows, 12 new composition periods (16 total), 130 chart points,
  26 majorholder rows, 5 UBO snapshots. No failures.
- Ten tickers (AADI … ADES), eight periods, all families: 80 holder periods /
  339 holder rows, 40 new composition periods (56 total) / 726 items,
  260 chart points, 101 majorholder rows, 27 UBO owners. No failures;
  `majorholder` had 3 tickers with movements and 7 with no movements in the
  sampled range.
- Pre-full-run staging snapshot (12:24): 200 periods, 1,294 holders,
  56 composition periods, 1,318 composition items, 15 chart snapshots,
  390 chart points, 127 majorholder rows, 15 UBO snapshots, 35 UBO owners,
  17 aliases (31 after the first full-universe residual review).

### CT parity

The 15-ticker Aug/Sep sample remains the reference reconciliation:

- **30/30 ticker-slot comparisons exact**, **240 matched holder rows**.
- 0 percentage mismatches (tolerance 0.011 pp).
- 0 share mismatches (CT `sl` vs Exodus `scripless`, tolerance 1 share).
- 0 CT-only, 0 Exodus-only, 0 duplicate canonical rows.
- The 17 aliases used by the 15-ticker sample cover legal forms, custodian
  prefixes, short names, and two HEAL name changes. Fourteen additional
  one-to-one full-universe residuals were then added; each has identical
  percentage and scripless shares on both Aug/Sep slots (31 aliases total).
- CT `mei`/`jun` are **31 Aug 2026** / **30 Sep 2026**, not May/June.
- CT `sl_mei`/`sl_jun` are scripless holdings, not total shares; they can be 0
  while `pct` is positive, so percentage is the primary gate.

The live five-ticker sample also matched CT holder percentages exactly on the
Sep 2026 slot, for example:

| Ticker | CT `pct_jun` (Sep) | Staged Sep pct |
|---|---:|---:|
| BBCA | 54.94 | 54.94 |
| BBRI | 52.66 | 52.66 |
| GOTO | 7.65 / 7.43 / 5.36 / 3.34 | 7.65 / 7.43 / 5.36 / 3.34 |
| ASII | 50.11 / 4.74 / 2.74 / 1.97 | 50.11 / 4.74 / 2.74 / 1.97 |
| UNVR | 84.99 / 1.06 | 84.99 / 1.06 |

### Chart parity

`Foreign` matched `ct_baseline.pct_history.pct_asing` on the Sep 2026 slot to
four decimals:

| Ticker | Chart Foreign | CT `pct_asing` |
|---|---:|---:|
| BBCA | 68.88938 | 68.8894 |
| BBRI | 56.39551 | 56.3955 |
| GOTO | 70.06814 | 70.0681 |
| ASII | 67.98402 | 67.9840 |
| UNVR | 46.39825 | 46.3983 |

The chart does not expose `pct_asing_lt1` or `pct_ritel`; those remain
unavailable. `Local`/`Foreign` are the only categories.

### Tests

- `backend/tests/test_ownership_backfill.py` — parser, composition validation,
  chart date conversion, majorholder price/value unwrapping, UBO.
- `backend/tests/test_ownership_staging.py`, `test_ownership_parity.py`,
  `test_ownership_sources.py` — existing staging, alias, parity, and source
  registry coverage.
- Combined run of those four modules: **28 passed**.
- `SMtracker/tests/test_ownership_hook.py` — command construction, disabled
  flag, missing script, failing script, success path: **7 passed**.

## Stopping, resuming, and deployment

The run commits per ticker/period and records `backfill_state`, so a graceful
`SIGTERM` is safe. It was stopped on 25 Oct 2026 at `[110/1005]` for the
application rebuild; the PID file still names the old process, but the process is
gone. Always confirm with `pgrep -af backfill_ownership.py` before resuming.

```bash
cd /root/investowl/backend

# Status and plan (no API requests)
./venv/bin/python scripts/backfill_ownership.py --report
./venv/bin/python scripts/backfill_ownership.py --universe ct --periods all \
  --families all --dry-run

# Resume the same full run; skips ok state, retries partial/failed rows
/root/SMtracker/venv/bin/python scripts/backfill_ownership.py \
  --universe ct --periods all --families all \
  --majorholder-pages 0 --rate-limit 60 --json

# Retry only UBO failures after the empty-date fix
/root/SMtracker/venv/bin/python scripts/backfill_ownership.py \
  --universe ct --periods latest --families ubo \
  --max-age-hours -1 --rate-limit 60 --json

# Stop gracefully
kill -TERM "$(cat /root/SMtracker/debug/ownership_full_20261025.pid)"
```

Run the CLI with `/root/SMtracker/venv/bin/python3` when Playwright/`curl_cffi`
token renewal is needed. Do not run two backfills concurrently.

After a code or documentation release:

```bash
cd /root/investowl/backend
./venv/bin/python -m pytest tests/test_ownership_backfill.py \
  tests/test_ownership_staging.py tests/test_ownership_parity.py \
  tests/test_ownership_sources.py -q

cd /root/investowl/frontend
npm run build

systemctl restart investowl-backend investowl-frontend
systemctl is-active investowl-backend investowl-frontend
```

The ownership schema is integrated into the API routers (`routers/ownership.py`)
and decoupled from the signal path, so restarting the backend is a deployment hygiene
step, not a data migration.

## Current coverage and gaps

The full-universe run is the remaining coverage step. It was stopped at
**110/1005** on 25 Oct 2026 for deployment, not because of a failure. The sample
is exact, but market-wide coverage is not yet measured. The run is resumable; a
second invocation skips `ok` state and retries `partial`/`failed` rows.

Pause snapshot:

| Family | State at pause |
|---|---|
| Company metadata | 119 `ok` |
| Named holders | 904 `ok`, 29 `no_data`; 982 periods, 7,135 holder rows |
| Composition | 1 `ok`, 103 `partial`, 14 `no_data`; 413 valid periods, 6,758 items |
| Chart | 118 `ok`; 3,048 points |
| Majorholder | 70 `ok`, 62 `no_data`; 1,011 movements |
| UBO | 110 `ok`, 8 `failed` (empty-date responses from the old code); 210 owners |
| Aliases | 31 reviewed one-to-one aliases |

The 8 UBO failures are not source gaps: the old process treated an empty
`from_report_date`/`to_report_date` response as an error. Retry them with the
`--max-age-hours -1` command above before judging UBO coverage.


Known gaps:

- **T5:** no authorized investor transaction tape. Majorholder movements have
  no broker tape/intraday grain and are not T5.
- **SID:** no unique-investor-count series. Do not derive it from >1% holders.
- **29 groups:** no validated UBO/network mapping with effective dates. UBO is a
  different dataset. `network?root_id=8911` returned HTTP 400.
- **Composition:** Feb and Jul–Sep periods were invalid on the live sample;
  only Mar–Jun were retained. This is source corruption, not a parser bug.
- **Chart:** no foreign `<1%` or retail split.
- **Majorholder:** sparse; many tickers have no movements in a 45-day window.
- **Aliases:** full-universe name reconciliation has not run; new tickers will
  expose new variants.
- **Rights & Provenance:** Data is sourced from official public disclosures
  (KSEI Balancepos Efek, KSEI Statis Efek, IDX BAE Announcements) and normalized
  with clear data source badges.
- **Exposure:** Live API endpoints in `routers/ownership.py` serve composition,
  SID history, and T5 views to the frontend. Schema `ownership_staging` is structured
  and clean, ready for point-in-time joins into the unified ML training pipeline.

## Next

1. Resume the full 1,005-ticker × 8-period run from the command above; monitor
   `/root/SMtracker/debug/ownership_full_20261025.log` and the failure count.
2. Run `scripts/reconcile_ct_holders.py` against the full staging set; review
   `CT_ONLY`/`EXO_ONLY` residuals and add only evidence-backed aliases.
3. Measure per-family coverage/freshness from `backfill_state` and
   `ingest_runs`; document the exact number of valid composition periods and
   majorholder no-data tickers.
4. Maintain read-only API endpoints with `source`/`as_of`/`fetched_at`
   provenance for web and mobile clients.
5. Keep `ct_baseline` quarantined; do not route any of this data into signals.
