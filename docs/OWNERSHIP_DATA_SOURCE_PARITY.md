# Ownership data-source parity and migration gates

This inventory separates **feature parity** from **data-source parity**. The
CT-backed pages remain available as a quarantined parity/reference surface.
Independent sources must not be used as if they were equivalent until the
coverage and semantics below are verified. Missing source values remain
unavailable; do not synthesize or silently substitute them.

## Source inventory

| Feature/data field | Current source in InvestOwl | Independent source found | Gap / migration gate |
|---|---|---|---|
| Latest close and price history | SMtracker `prices`; CT latest close fallback | IDX daily stock feed in `SMtracker/src/idx_bandarmology/idx_api.py` | Compare ticker/date coverage, adjustment policy, and close values. CT fallback remains only for missing SMtracker prices. |
| Listed/tradeable shares; current market cap | `company_shares` from IDX; CT `ticker_meta` fallback | IDX GetStockSummary, stored by `upsert_company_shares()` | Current snapshot exists; history is not represented by the current one-row-per-ticker table. Validate freshness/coverage before disabling CT fallback. |
| Major/substantial holders | `company_shareholders` from IDX company profile; CT holders used by parity UI | IDX `/ListedCompany/GetCompanyProfilesDetail` in `idx_api.py` | Semantics and coverage differ: company-profile holders are not monthly KSEI beneficial-owner holdings. No direct replacement for CT `mei`/`jun` lots and percentages. |
| Monthly holder lots, holder change/status, investor portfolio | `ct_baseline.holders` and `investor_holdings` | **Correction:** Stockbit Exodus `GET /insider/shareholding/companies/{company_id}?report_date=...` returns holder snapshots with `shares`/`percentage`/`previous_*`; `GET /insider/shareholding/composition/companies/{symbol}` returns a separate category/named composition series. `GET /insider/company/majorholder` returns dated holder movements. The authenticated client and token renewal already exist in `SMtracker/src/idx_bandarmology/broker_api.py`. | Implemented in isolated `ownership_staging` via `backend/scripts/backfill_ownership.py`; the 15-ticker Aug/Sep sample reconciles 30/30 exactly. The full-universe run is paused at 110/1005 and is resumable. Redistribution rights are still not established by the CT license. |
| Foreign/hidden/retail monthly composition history | `ct_baseline.pct_history`; `monthly_ownership_metrics` has partial aggregate metrics | Stockbit Exodus `GET /emitten-metadata/shareholders/{symbol}/chart` (special token) returns `legend[]` categories with dated `shares`/`value` plus `first_available_date`/`last_available_date`. | Local/Foreign chart is staged; `Foreign` matches CT `pct_asing` to four decimals on the Sep 2026 sample. No `<1%` or retail split is exposed, so those CT fields remain unavailable rather than inferred. |
| SID history | CT `sid_history`; partial `monthly_ownership_metrics.total_sid` | No per-period holder-count series found in the documented Exodus shareholder endpoints; chart `summary` carries shares/percentage, not investor count. `monthly_ownership_metrics` remains unverified. | Keep SID unavailable unless a source that actually reports investor counts is found. Do not derive SID from holder rows, because >1% holders are not the full investor population. |
| T5 transactions and per-investor aggregation | `ct_baseline.t5_transactions` | `GET /insider/company/majorholder` gives holder-level changes (name, date, previous/current shares, action) but has no broker code, intraday transaction grain, or investor T5 tape. | Staged as `majorholder_movements` but **not equivalent to T5**. A separate authorized T5 feed is still required; do not relabel major-holder movements as T5. |
| Conglomerate groups/membership | `ct_baseline.groups` and `group_members` | `GET /insider/shareholding/ubo/companies/{symbol}` exposes beneficial owners and subholdings; `GET /insider/shareholding/network` needs a valid `root_id`. | Staged as UBO snapshots/owners; partial relationship data, not a curated 29-group map with effective dates. Would require curation and validation, not a direct import. |
| Issuer and sector metadata | CT `ticker_meta`; SMtracker `tickers`/IDX company profile | IDX universe and company profile; Exodus `GET /emitten/{symbol}/info` | Exodus `company_meta` is staged for company-id mapping and issuer/sector cross-checks, but it is not a CT `ticker_meta` replacement. Keep unknown values unavailable. |

## Migration sequence and acceptance gates

1. Measure independent source row coverage by ticker and date, plus null and
   freshness rates, without changing API behavior.
2. Record field definitions, units, date semantics, source endpoint, retrieval
   time, and correction/revision behavior. Confirm permitted use and retention.
3. Add independent-source integration tests and parity comparisons on overlapping
   data. Compare exact rows/values only where definitions and periods match.
4. Switch one field family at a time, preserving explicit `source`, `as_of`,
   and data-quality metadata. Keep CT fallback for parity only until its
   replacement passes the coverage gate; never route CT data into signals.
5. Remove a CT fallback only after a documented approval based on independent
   coverage and regression evidence. Do not change signal thresholds, models,
   retraining, or pipeline scheduling as part of ownership migration.

## Current conclusion

The SMtracker codebase provides useful independent IDX sources for daily prices,
current shares, company-profile shareholders, board, and fundamentals. A
separate independent path now stages six Stockbit Exodus ownership families in
`ownership_staging`: company metadata, named monthly holders, category/named
composition, Local/Foreign chart history, dated major-holder movements, and UBO.
The monthly holder family is exact on the 15-ticker Aug/Sep sample, and the chart
`Foreign` series matches CT `pct_asing` to four decimals on the five-ticker Sep
sample. The full-universe run is paused at 110/1005 and is resumable.

**100% independent-data parity is still not established.** T5 investor
transactions, broad monthly SID history, and the curated 29-group map have no
equivalent source; composition is source-corrupt for some periods; and the
Stockbit feed's redistribution rights are unconfirmed. Preserve the CT-backed
feature surface and mark individual fields unavailable if/when the reference is
removed before a validated replacement exists. Do not route any staged family
into signals, thresholds, models, retraining, or P1.

## Database coverage observed (25 Oct 2026)

Read-only counts from the connected InvestOwl PostgreSQL database:

| Table/source | Observed coverage | Interpretation |
|---|---:|---|
| `prices` | 946,905 rows; 982 tickers; latest date 23 Oct 2026 | Strong independent daily-price coverage. |
| `company_shares` | 963 tickers; latest `as_of` 23 Oct 2026 | Good current shares snapshot; does not itself preserve per-ticker share history. |
| `company_shareholders` | 8,844 rows; 962 tickers | Independent IDX company-profile snapshot. Not periodized, so not interchangeable with monthly KSEI holder lots. |
| `monthly_ownership_metrics` | 25 rows; 15 tickers; periods 31 Aug 2024–30 Sep 2026 | Sparse; each ticker has only one or two rows. It cannot support market-wide monthly SID/composition parity. |
| `broker_activity` | 1,987,985 rows; 882 tickers; latest date 23 Oct 2026 | Broker-level activity; not a named investor transaction tape. |
| `ct_baseline.sid_history` | 4,788 rows; 959 tickers; May–Sep 2026 | Five-month parity history is currently from the isolated reference snapshot, not the independent feed. |
| `ct_baseline.t5_transactions` | 2,025 rows; 195 tickers; 252 investor names; months 9–10 | CT baseline coverage only. The rows have no full transaction date column, and remain isolated reference data. |
| `ct_baseline.groups` / members | 29 groups / 168 memberships | CT mapping only; no independent mapping table found. |

The SMtracker storage schema defines `company_shareholders` and
`company_shares`, and `idx_api.py` populates them from IDX. The checked-in
SMtracker storage code does **not** define `monthly_ownership_metrics` or
`stock_volume_price_nodes`; those tables exist in the connected database and
are written/read by InvestOwl-side services. Treat their upstream provenance
as unverified until a documented source/job and reproducible build are
identified. In particular, never infer that a table is independently
acquired merely because it is in the shared database.

## Feasibility decision

Yes, a staged move is feasible for data that SMtracker/IDX already acquires:
current prices, shares, issuer profile holders, board, and fundamentals can be
validated and served from the independent tables. Some fields can also be
calculated from those inputs (for example, market cap = current close × current
listed shares), with freshness and null handling.

No, the full CT Explorer data surface cannot currently be rebuilt from the
observed SMtracker feeds alone. T5 investor transactions, broad monthly SID
history, and a validated conglomerate map still lack an equivalent source.
Monthly beneficial-owner rows are the exception: a documented authenticated
endpoint exists and is now ingested into isolated staging (see the correction
below), but full-universe coverage, identity reconciliation, measured parity,
and permitted use still gate any production exposure. Without those gates, the
fields remain unavailable or reference-only.

## Clarification from `SMtracker/next-build` review (25 Oct 2026)

The `next-build` folder documents the legacy product's dataset, its behavior,
and a **proposed target architecture**. It does not document source KSEI/IDX
endpoints that return monthly holder, investor T5, SID, or conglomerate data:

- `next-build/08-api-reference.md` explicitly says its six documented
  endpoints are legacy auth/quota endpoints and that the legacy product has no
  data API; `next-build/api/openapi.yaml` says the same.
- `next-build/06-model-data.md`, `data/schema.json`, and `data/samples/` describe
  the legacy `db.json`/`aux.json` dataset shape and snapshot, not a source API
  or a reproducible SMtracker ingestion contract.
- `next-build/00-konteks-ekosistem.md` labels `/api/bandar/shareholders/...`
  as existing **InvestOwl read endpoints** that can be reused. These serve
  already stored data; they are not KSEI/IDX acquisition endpoints. Its
  `/api/ownership/...` paths are explicitly proposed contracts.
- The same context document says KSEI/IDX/disclosure and licensed sources are
  intended inputs to SMtracker, and marks periodized ownership, investor
  identity, T5 and related schemas as work to add/backfill in a future phase.
- `next-build/12-bukti-dan-metode.md` states that the snapshot figures have not
  been audited against primary KSEI/IDX sources.

Thus the folder is valuable and detailed for **what to calculate, display, and
validate against**. It is not evidence that the source endpoints exist or that
the data acquisition has already been implemented in SMtracker. My earlier
coverage conclusions are about the checked-in SMtracker ingestion code and
connected database; the target architecture in `next-build` points to the
intended future path, not current source availability.

## SMtracker acquisition-code audit (25 Oct 2026)

> Historical note: this section records the pre-implementation audit. The
> Exodus ingestion and staging described below were implemented later on the
> same day; consult “Implemented staging and dedicated backfill” for the current
> state.

I also traced the actual acquisition functions and table writes in the
SMtracker repository (read-only; no ingestion job was run):

| Feature/data | Implemented source path | What it actually provides | Parity result |
|---|---|---|---|
| Daily prices / IDX trading summary | `src/idx_bandarmology/idx_api.py`: `GetStockSummary`; `backfill_daily.py` and `backfill_monthly.py` call the IDX daily pipeline | Daily trading rows and a current listed/tradeable-shares snapshot written by `storage.py` | Suitable for prices/current shares and market-cap calculations, subject to coverage/freshness. Not historical monthly holder counts. |
| Issuer shareholders and board | `GetCompanyProfilesDetail` via `ingest_company_details()` / `ingest_all_company_details()`; writes `company_shareholders` and `company_board` | IDX company-profile fields (`Nama`, `Persentase`, `Pengendali`) and board names | Real independent issuer-profile input, but no period key or holder share count. It cannot produce a two-month KSEI holder delta by itself. |
| Financial statements/ratios and corporate actions | `GetApiDataPaginated` in `ingest_financial_ratios()`; `GetIssuedHistory` in `ingest_corporate_actions()` | Quarterly ratios and corporate-action/listing history | Useful supporting context/adjustments; neither returns named ownership positions. |
| Broker flow/activity | `broker_api.py` plus daily/monthly backfill; authenticated broker-level data | Broker code/type flow and aggregates | Not an investor identity or investor-level T5 feed. The monthly backfill description confirms its two stages are IDX daily aggregates and Stockbit detail, not named beneficial-owner transactions. |
| Monthly beneficial-owner holdings / investor portfolio | No matching acquisition function, source endpoint, or SMtracker storage table found in the checked-in pipeline | The snapshot shape is documented in `next-build`, but no reproducible source-ingest path found | Not implemented/validated in SMtracker as inspected. |
| Monthly SID history | `monthly_ownership_metrics` is referenced in InvestOwl models/services, but is absent from SMtracker `storage.py` DDL and no SMtracker writer was found | Database has only 25 rows for 15 tickers; provenance/job is not established | A target schema/idea exists, but broad independently sourced history is not demonstrated. |
| T5 investor transactions | No named-investor transaction endpoint/writer found. The legacy `T5_DATA` is a dataset artifact; broker data is a different grain | CT snapshot contains 2,025 rows for 195 tickers, but these are quarantined baseline rows, not proof of independent acquisition | Not implemented/validated by the inspected SMtracker ingestion. |
| Conglomerate/group map | No group-membership ingestion found. `master_emiten.conglomerate_group` exists in the storage code, but the connected table has only 5 rows; baseline has 29 groups/168 members | A partial schema/metadata field is not a sourced and audited map | Cannot claim 29-group validated coverage from current evidence. |

### Audit limits and interpretation

This is a repository/database audit, not a claim that no third-party or
separately deployed feed exists. In particular, the docs contain a legacy
snapshot and an intended target architecture; neither proves that those data
are currently ingested independently. For each alleged additional source,
verification needs a concrete source URL/API or licensed file, the SMtracker
fetch/parse/write function, table lineage (`source`, period/as-of, ingest run),
and a repeatable coverage/quality check. Without those, classify it as
**documented target or unverified dataset**, not validated production source.

The acquisition verdict therefore remains: SMtracker already has actionable
independent inputs for price, shares, issuer-profile holders, board,
fundamentals, and corporate actions. The specific feeds needed for monthly
beneficial ownership, named investor portfolios/T5, broad monthly SID history,
and validated 29-group mapping were not found in the inspected checked-in
code or proven by the connected database. No signal pipeline or product data
path was changed during this audit.

---

## Executed next steps (25 Oct 2026)

### 1. Repeatable coverage measurement

`backend/scripts/ownership_source_audit.py` performs a SELECT-only audit and
`backend/services/ownership_sources.py` holds the field-family registry. Run:

```bash
cd /root/investowl/backend
./venv/bin/python scripts/ownership_source_audit.py
./venv/bin/python scripts/ownership_source_audit.py --json --no-reference
```

Observed on 25 Oct 2026 (reference date 2026-10-25):

| Family | Source | Rows | Tickers | Max as-of | Age (days) | Reference snapshot |
|---|---|---:|---:|---|---:|---|
| prices | idx_daily | 946,905 | 982 | 2026-10-23 | 2 | no |
| shares | idx_stock_summary | 963 | 963 | 2026-10-23 | 2 | no |
| issuer_shareholders | idx_company_profile | 8,844 | 962 | — (no period) | — | no |
| monthly_metrics | unverified | 25 | 15 | 2026-09-30 | 25 | no |
| broker_activity | broker_feed | 1,987,985 | 882 | 2026-10-23 | 2 | no |
| ct_holders | ct_reference_snapshot | 7,421 | 961 | — (no period) | — | **yes** |
| ct_sid | ct_reference_snapshot | 4,788 | 959 | 2026-09 | 25 | **yes** |
| ct_t5 | ct_reference_snapshot | 2,025 | 195 | — (no period) | — | **yes** |
| ct_groups | ct_reference_snapshot | 168 | 168 | — (no period) | — | **yes** |

The tool reports per-column non-null rates and marks unverified or quarantined
families in its notes. It is measurement only: no writes, no ingestion, no
signal-path access.

### 2–3. Field-level provenance and explicit labeling

The stock ownership response now separates provenance per field instead of one
blanket label:

- `profile.sources` = `{profile, price, shares, market_cap}`.
- `profile.market_cap_basis` = `computed` (price × independent shares),
  `reported` (reference snapshot), or `unavailable`.
- `profile.market_cap_independent` is true only when both inputs are
  non-reference tables.
- `as_of` now also carries `shares` and `market_cap`.
- `data_quality.reference_snapshot` and `data_quality.reference_as_of` mark the
  quarantined baseline explicitly; UI labels read “Baseline CT (statis)” and
  “bukan data live”.

Numbers are unchanged: the same price × listed-shares rule is used, CT is still
the fallback, and the response keys that existed before are preserved. The
stock cache prefix was bumped to `ownership_stock_v5` so stale payloads without
provenance are not served.

### 4. Decision memo for the four blocked families

The remaining families cannot be migrated without a source decision. No
implementation should start until one option is chosen and documented.

| Family | Option A: licensed feed | Option B: official disclosure route | Option C: reference-only |
|---|---|---|---|
| Monthly beneficial-owner holdings | Contract a data vendor that supplies holder rows with period, share counts, and identity keys | Use an official KSEI/IDX disclosure product if its terms permit redistribution inside InvestOwl | Keep the quarantined snapshot, label it static, never claim freshness |
| Named investor portfolio / T5 | Vendor tape with stable investor identity and transaction dates | Any official transaction disclosure with the same grain | Keep parity tables static; do not substitute broker flow |
| Broad monthly SID history | Vendor monthly SID series per ticker | Official monthly statistics with a reproducible publication date | Keep the partial `monthly_ownership_metrics` marked unverified |
| Conglomerate membership | Licensed mapping with effective dates | Published group/affiliation filings, curated with citations | Keep the 29-group snapshot static; keep `master_emiten` partial map unused for parity |

Evidence required before any option is accepted: source/contract identity,
permitted use and retention, refresh cadence, revision policy, grain (period,
share vs lot, named vs aggregate), coverage measurement from the script above,
and a repeatable ingestion function with `source`/`as_of`/run lineage. Without
all of these, the family stays unavailable or reference-only.

### Acceptance gates before switching a family

1. Coverage and freshness measured, not assumed, with the audit script.
2. Field definitions, units, and period semantics documented and matched to the
   parity field.
3. Overlap comparison passes on rows/values where definitions match.
4. Switch with explicit `source`/`as_of`/quality flags; CT fallback stays for
   parity comparison only.
5. Removal of a fallback requires a written approval referencing the measured
   evidence. No change to signals, thresholds, models, retraining, or scheduling.

---

## Correction (25 Oct 2026): Stockbit Exodus shareholder endpoints

An earlier conclusion in this document said no corresponding source existed for
monthly holder data. That was too strong. The source is documented, the client
already exists, and the ingestion job is now implemented in the isolated
`ownership_staging` schema.

Verified pieces in `/root/SMtracker`:

| Piece | Location / evidence |
|---|---|
| Authenticated client, rate limit, cache | `src/idx_bandarmology/broker_api.py`: `_get()`, `_cached()`, `_acquire_token()` |
| Token storage and renewal | `.env` contains `BROKER_API_TOKEN` (present, 832 chars); `verify_token_with_api()`, `_is_valid_jwt()`, `auto_renew_token()`, `ensure_token_valid()` |
| Periodized holder composition | `docs/stockbit-exodus/README.md` §5.8.2: `GET /insider/shareholding/composition/companies/{symbol}` → `periods[]`, each with `report_date`, `total_shares`, `compositions[]` (`label`, `shares`, `percentage`, `previous_shares`, `previous_percentage`), plus `first_available_date`/`last_available_date` |
| Dated holder movements | §5.8.1: `GET /insider/company/majorholder` → `movement[]` with `name`, `date`, `previous`/`current`, `action_type`, `data_source` |
| Category composition history | §5.3.3: `GET /emitten-metadata/shareholders/{symbol}/chart` → `legend[]` dated categories and `summary`, with a special token from `POST /emitten-metadata/shareholders/token` |
| Ownership network / UBO | §5.8.3–5.8.6: `/insider/shareholding/ubo/...`, `/insider/shareholding/companies/{id}`, `/investors/{id}`, `/network?root_id=...` |

An initial live read-only probe on 25 Oct 2026 returned **HTTP 401** for both
`composition` and `majorholder`; the stored token was expired. It was renewed
with `force_clean_session=False` and the staging ingest followed (see below).
No production table was written.

What this changes:

- **Monthly holder lots and holder movements are technically feasible** through
  the existing Exodus client, subject to token renewal, grain checks, and
  permitted use. They are no longer "no source found".
- **T5 is still not covered.** Major-holder movements lack broker code,
  intraday grain, and the investor transaction tape that defines T5. Do not
  relabel them.
- **SID is still not covered.** The shareholder chart reports shares and
  percentages per category, not the number of unique investors. Do not derive
  investor counts from >1% holder rows.
- **Groups are still curation work.** UBO/subholding and the ownership network
  can inform a map, but they are not the 29-group dataset with effective dates.

Rights remain the gating item: the CT license covers CT material, not a
third-party Stockbit feed. Redistribution to InvestOwl users must be confirmed
before this data is stored beyond local analysis or exposed through the API.

If implementation is approved, the minimal sequence is: renew token → probe
coverage for a sample of tickers and periods → add `ownership_periods` and
`ownership_holders` with `source`/`as_of`/`fetched_at` → backfill → compare
against `ct_baseline` on overlapping months → expose read-only with explicit
provenance. No signal, threshold, model, or scheduling change.

### Implemented staging and dedicated backfill (25 Oct 2026)

The minimal sequence above has been executed for the source-backed families,
without API exposure or signal-path changes:

- **Schema:** `ownership_staging.ingest_runs`, `periods`, `holders`,
  `company_meta`, `composition_periods`, `composition_items`,
  `ownership_chart_snapshots`, `ownership_chart_points`,
  `majorholder_movements`, `ubo_snapshots`, `ubo_owners`, `backfill_state`,
  `holder_aliases`, plus read-only `investor_holdings` and `investor_index`
  views. Every family carries `source`, `batch_id`, and `fetched_at`; most also
  carry `source_endpoint`.
- **Backfill CLI:** `backend/scripts/backfill_ownership.py` supports universe,
  period, and family selection; `--dry-run`, `--report`, `--json`; resumable
  `backfill_state`; idempotent replacement; and a shared 60 req/min default.
  Run it with `/root/SMtracker/venv/bin/python3` so token renewal has Playwright
  and `curl_cffi`.
- **Integration:** `SMtracker/src/idx_bandarmology/ownership_hook.py` invokes the
  CLI from `backfill_daily.py`, `backfill_monthly.py`,
  `backfill_fundamentals.py`, `backfill_foreign_flow.py`, and
  `backfill_index_summary.py`. The hook is non-fatal, logs to
  `/root/SMtracker/debug/ownership_<script>_<YYYYMMDD>.log`, and is disabled by
  `OWNERSHIP_BACKFILL_ENABLED=0`. Each caller has `--skip-ownership`.
- **Samples:** the five-ticker latest-period run and the ten-ticker/eight-period
  run completed with zero failures. `holders` matched CT exactly on the
  Aug/Sep slot; chart `Foreign` matched CT `pct_asing` to four decimals.
- **Full run:** the 1,005-ticker × 8-period run was launched on 25 Oct 2026 at
  12:25 (60 req/min, roughly 15,076 requests) and stopped at 110/1005 for
  deployment. It is resumable; completion and full-universe alias
  reconciliation remain open.

Composition is the one source family that is only partially usable: live
responses contained periods with `total_shares=1` and percentages equal to
`shares * 100`, plus February periods whose percentages summed to 3–85%. The
ingest skips invalid periods, keeps valid ones, records reasons in
`ingest_runs.notes`, and leaves `backfill_state` as `partial` for retry. It does
not repair or synthesize a period.

### Probe result and staging reconciliation (25 Oct 2026)

The sample probe is documented in `docs/OWNERSHIP_EXODUS_PROBE.md`. The token
was renewed without clearing the browser session; all 10 tickers returned 5/5
periods (Feb–Sep 2026 available); Dwimuria's portfolio matched 6/6 exactly
(BBCA, TOWR, SSIA, BELI, HEAL, WOOD).

**Date correction:** CT's holder slots `mei`/`jun` are not May/June.
`ct_baseline.snapshot_meta.meta` records `date_mei = 31 Agustus 2026` and
`date_jun = 30 September 2026` (`month_prev=Agustus`, `month_curr=September`).
The earlier "63 of 101 within 0.01" result compared the wrong periods and is
superseded.

After staging 15 tickers × 8 periods and applying the 17 reviewed aliases used
by that sample (the table now has 31 after 14 full-universe residuals):

- **30/30 ticker-slot comparisons exact**, **240 matched holder rows**.
- 0 percentage mismatches, 0 share mismatches, 0 CT-only, 0 Exodus-only.
- GOTO/Morgan Stanley, ASII/Astra, ASII/Orbis, ADRO, and BRPT are resolved by
  the date mapping; they are not data residuals.
- CT's `sl` is scripless (BRPT confirms 18,082,521,875 scripless + 48,827,508,290
  scrip = 66,910,030,165), but it can be 0 when `pct` > 0, so percentage remains
  the primary gate.

T5, SID, and the curated group map remain uncovered, and redistribution rights
remain the legal gate.

The isolated `ownership_staging` schema now contains the original 15-ticker
holder sample plus live samples of all six families, a reviewed
`holder_aliases` table, read-only reconciliation tooling, and resumable
`backfill_state`. The full-universe run is paused at 110/1005 and is resumable.
It is not exposed through the API and does not touch the signal path. Details and the full-backfill gates
are in `docs/OWNERSHIP_STAGING.md`.
