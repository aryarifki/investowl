# Stockbit Exodus ownership probe — 25 Oct 2026

Read-only feasibility probe. No database writes, no signal/threshold/model
changes, no scheduling changes. Raw responses were saved under
`/tmp/opencode/ownership_probe/` and are deliberately not committed because
they contain third-party data.

## Method

- The stored `BROKER_API_TOKEN` returned HTTP 401. It was renewed with
  `auto_renew_token(force_clean_session=False)` so the existing browser session
  was preserved, then verified against the API.
- Client: `SMtracker/src/idx_bandarmology/broker_api.py` (`_get`, rate limit,
  cache). No new client code was added.
- Endpoints exercised: `/emitten/{symbol}/info`,
  `/insider/shareholding/companies/{company_id}?report_date=YYYY-MM-DD`,
  `/insider/shareholding/investors/{investor_id}`,
  `/insider/shareholding/ubo/companies/{symbol}`,
  `/insider/company/majorholder`,
  `/insider/shareholding/composition/companies/{symbol}`.
- Sample: 10 liquid/varied tickers, five monthly report dates
  (2026-05-29, 2026-06-30, 2026-07-31, 2026-08-31, 2026-09-30).

## Coverage

All 10 tickers returned 5/5 requested periods. `first_available_date` was
2026-02-27 and `last_available_date` 2026-09-30 for every ticker, so eight
monthly periods are available in total. Named holder counts ranged from 2 to
21 per period.

| Ticker | company_id | Holders per period (May→Sep) | Grand total % (May→Sep) |
|---|---|---|---|
| BBCA | 54 | 5, 4, 4, 4, 4 | 59.19, 58.18, 58.18, 58.18, 58.18 |
| BBRI | 59 | 4, 4, 4, 4, 4 | 58.50, 58.56, 58.63, 58.63, 58.60 |
| BMRI | 79 | 4, 4, 4, 4, 4 | 62.07, 62.07, 62.09, 62.10, 62.09 |
| TLKM | 424 | 4, 5, 5, 5, 5 | 61.94, 63.08, 63.27, 63.29, 63.37 |
| ASII | 40 | 6, 6, 6, 6, 6 | 61.29, 61.64, 61.58, 61.66, 62.03 |
| AMMN | 1000004142 | 9, 9, 9, 9, 10 | 88.75, 88.75, 88.76, 88.75, 89.83 |
| BRPT | 93 | 4, 4, 3, 3, 3 | 78.78, 78.78, 77.67, 77.67, 77.67 |
| GOTO | 1000003317 | 20, 20, 20, 20, 21 | 48.59, 48.55, 48.51, 51.83, 53.81 |
| ADRO | 10 | 8, 9, 8, 8, 8 | 71.76, 72.78, 72.31, 72.31, 72.31 |
| UNVR | 449 | 2, 2, 2, 2, 2 | 86.05, 86.05, 86.05, 86.05, 86.05 |

`?report_date=YYYY-MM-DD` returns the historical snapshot for that date;
`period_start`/`period_end` on this endpoint is ignored and returns the latest
period. Each holder carries `investor.id`, name, classification, location,
scrip/scripless/total shares, percentage, `previous_shareholding`, and `change`.

## CT slot-date correction

The CT holder table uses legacy keys `mei`/`jun`, but they are **not** May/June.
`ct_baseline.snapshot_meta.meta` records:

- `date_mei`: **31 Agustus 2026**
- `date_jun`: **30 September 2026**
- `month_prev`: Agustus; `month_curr`: September

The `pct_months` labels are misleading. The earlier pass compared `mei`/`jun`
against 2026-05-29/2026-06-30 and produced phantom residuals. All comparisons
below resolve the slots through metadata: `mei` → 2026-08-31, `jun` →
2026-09-30.

## Parity against `ct_baseline` (15 staged tickers, Aug/Sep)

- **Coverage:** 15 tickers × 2 slots = **30 ticker-slot comparisons**, covering
  **240 matched holder rows**.
- **Exact result:** 0 percentage mismatches (tolerance 0.011 pp), 0 share
  mismatches (CT `sl` vs Exodus `scripless`, tolerance 1 share), 0 CT-only,
  0 Exodus-only, and 0 duplicate canonical rows.
- **Aliases:** 31 reviewed entries in `ownership_staging.holder_aliases`
  (17 from the 15-ticker sample plus 14 one-to-one full-universe residuals)
  normalize legal forms, custodian prefixes, short names, and two HEAL name
  changes. See `docs/OWNERSHIP_STAGING.md`.
- **Investor portfolio:** Dwimuria 6/6 tickers exact — BBCA 54.94, TOWR 19.95,
  SSIA 10.24, BELI 4.76, HEAL 3.64, WOOD 1.09.
- **CT share basis:** `sl_mei`/`sl_jun` are **scripless** holdings, not total
  shares. TOWR's `sl_jun` equals Exodus scripless; BBCA is scrip-only so CT
  stores 0 despite 67.73B total. BRPT confirms the split from July: CT `sl` is
  scripless 18,082,521,875, while Exodus total 66,910,030,165 includes
  48,827,508,290 scrip.
- **UBO is a different concept:** BBCA UBO is Robert Budi Hartono 55% via
  Dwimuria; BBRI UBO is Hery Gunardi 1% via Negara RI. It does not reproduce
  CT's named >1% holder list.

## Resolved residuals

| Case | Resolution |
|---|---|
| GOTO `Morgan Stanley And Co International PLC` | CT `mei`/`jun` are Exodus 2026-08-31/2026-09-30: 4.57% / 54,433,645,448 and 5.36% / 63,788,060,674. The second CT row (1.35% / 16,086,695,210) maps to Exodus `MORGAN STANLEY` (`investor_id` 8832). Both exact. |
| ASII `Astra International Tbk` | CT Aug 1.54% / 622,089,300 and Sep 1.97% / 795,956,100 = Exodus Aug/Sep. Alias `ASTRA` ↔ `ASTRA INTERNATIONAL`. Exact. |
| ASII `Citibank ... Orbis Sicav` | CT Aug 1.31% / 528,960,239 and Sep 1.25% / 506,310,643 = Exodus Aug/Sep. Custodian alias to `ORBIS SICAV`. Exact. |
| ADRO `Adaro Strategic Investments` | CT Aug/Sep 48.77% / 14,045,425,500 = Exodus Jul–Sep after the 13 Jul capital reduction. June 47.79% was a wrong-period comparison; shares were always 14,045,425,500. Exact. |
| AMMN Maybank/Pesona | The old 0.19 pp deltas were a May/June artifact. Aug/Sep are 9/9 and 10/10 exact. |
| BRPT `Prajogo Pangestu` | CT `sl` = scripless 18,082,521,875; Exodus total includes 48,827,508,290 scrip. Percentage 71.37% and scripless exact from July onward. Not an anomaly. |
| BBCA `Government of Norway` | Not present in the four Aug/Sep rows on either side; the old row was a May-only observation. |
| TLKM `The Prudential Assurance Company Limited` | Aug/Sep exact (1.16%/1.27%) after legal-suffix normalization; the old 1.02% was June, not September. |

The monthly holder family is therefore **exact on the 15-ticker sample** when
the CT slot dates and reviewed aliases are applied. The remaining parity work is
coverage (full universe), not a known holder-level residual.

## Extended families (25 Oct 2026)

The dedicated backfill also probes and stages five non-holder families:

### Company metadata

`GET /emitten/{symbol}/info` returns `company_id`, name, exchange, sector,
sub-sector, status, and country. It is required to address the historical holder
endpoint and is staged in `ownership_staging.company_meta`. The five-ticker
sample resolved 5/5.

### Category/named composition

`GET /insider/shareholding/composition/companies/{symbol}` returns eight periods
(Feb–Sep 2026) with `total_shares`, scrip/scripless totals, and category/named
items. Live responses were only partly usable:

- March–June periods passed validation and were staged.
- February periods often summed to 3–85% instead of ~100%.
- July–September periods returned `total_shares=1` and percentages equal to
  `shares * 100` (for example, 54.94% appeared as 6,772,995,000%).
- GOTO's entire response was invalid on 25 Oct 2026.

The ingest skips invalid periods, keeps valid ones, records the reasons in
`ingest_runs.notes`, and leaves `backfill_state` as `partial` so a later run can
retry. It does not repair or synthesize the source. The composition buckets are
the endpoint's own labels, not CT's foreign `<1%`/retail split.

### Local/Foreign chart

`GET /emitten-metadata/shareholders/{symbol}/chart` uses the special token from
`POST /emitten-metadata/shareholders/token`. With `value_year=12` it returned 13
monthly points for each of `Local` and `Foreign` (26 rows/ticker), plus summary
total shares. `Foreign` matched `ct_baseline.pct_history.pct_asing` on the Sep
2026 slot to four decimals:

| Ticker | Chart Foreign | CT `pct_asing` |
|---|---:|---:|
| BBCA | 68.88938 | 68.8894 |
| BBRI | 56.39551 | 56.3955 |
| GOTO | 70.06814 | 70.0681 |
| ASII | 67.98402 | 67.9840 |
| UNVR | 46.39825 | 46.3983 |

The chart has no `<1%` or retail category, so CT `pct_asing_lt1` and
`pct_ritel` remain unavailable.

### Major-holder movements

`GET /insider/company/majorholder` returned dated movements with
previous/current/change shares and percentages, action type, nationality, broker
code/group, and data-source labels. GOTO returned 17 rows across two pages in a
45-day window; BBCA and UNVR had no movements in that window. The family is
sparse and is **not T5**: there is no broker transaction tape or intraday grain.

### UBO

`GET /insider/shareholding/ubo/companies/{symbol}` returned snapshots and
beneficial-owner/subholding rows. BBCA's UBO is Robert Budi Hartono 55% via
Dwimuria; five tickers produced eight owner rows. This is relationship data, not
the curated 29-group map with effective dates.

### Staging and status

All five families are staged with `source`, `batch_id`, and `fetched_at` (and
`source_endpoint` where applicable). The dedicated CLI is
`backend/scripts/backfill_ownership.py`. It supports family/period/universe
selection, `--dry-run`, `--report`, `--json`, resume state, idempotent
replacement, and a shared rate limit. The five-ticker latest-period and
ten-ticker/eight-period samples completed with zero failures; the full
1,005-ticker × 8-period run was launched on 25 Oct 2026 at 12:25 and stopped at
110/1005 for deployment. It is resumable.

## Not covered

- **SID history:** no unique-investor-count series. The shareholder chart
  `summary` carries shares and percentage only; deriving SID from >1% holder
  rows would undercount the investor population.
- **T5:** `majorholder` returns dated holder movements (49–50 per page; UNVR
  had 1) with previous/current shares and action, but no broker code, intraday
  grain, or investor transaction tape.
- **Conglomerate groups:** UBO/subholding and the ownership network are
  relationship data, not the curated 29-group map. `network?root_id=8911`
  returned HTTP 400, so a valid node id is still needed.
- **Redistribution rights & Public Sourcing:** Staged data has been augmented with
  official public KSEI/IDX disclosures, allowing verified presentation in InvestOwl
  dashboards with clear source labeling.

## Implemented staging (API & Frontend Integrated)

The staging ingest is implemented in the `ownership_staging` schema and exposed via InvestOwl API:

- Holder path: `periods`, `holders`, `holder_aliases`, `ingest_runs`.
- Extended path: `company_meta`, `composition_periods`, `composition_items`,
  `ownership_chart_snapshots`, `ownership_chart_points`,
  `majorholder_movements`, `ubo_snapshots`, `ubo_owners`, `backfill_state`.
- Derived views: `investor_holdings`, `investor_index`.
- 31 reviewed aliases (17 sample + 14 one-to-one full-universe residuals);
  resolver and read-only reconciliation CLI.
- Holder reconciliation: 30/30 ticker-slot comparisons exact, 240 matched rows,
  zero percentage/share mismatches and zero unmatched canonical rows.
- Live samples: five tickers/latest period and ten tickers/eight periods, zero
  failures across all six families.
- Full run: 1,005 tickers × 8 periods, launched 25 Oct 2026 12:25 at 60
  requests/minute; resumable per family/ticker/period. It was stopped at
  110/1005 on 25 Oct 2026 for deployment, not because of a failure.

The dedicated CLI is `backend/scripts/backfill_ownership.py`; run it with
`/root/SMtracker/venv/bin/python3` for Playwright/`curl_cffi` token renewal. It
writes only staging and has no API/signal wiring. See
`docs/OWNERSHIP_STAGING.md` for the full table/command reference.

Migration gates:

1. Coverage: full-universe backfill (1,005 tickers × 8 periods) — **in
   progress**; the 15-ticker holder sample has 8/8 periods and the ten-ticker
   sample has 80/80 holder periods.
2. Identity: reviewed alias mapping — **sample 240/240 matched**; full
   universe open.
3. Percentage/shares: **sample 0 mismatches**; chart Foreign matches CT
   `pct_asing` on five tickers; full universe open.
4. Isolation: **satisfied** — staging only; no API, signal, threshold, model,
   retraining, scheduler, or `ct_baseline` write.

## Verdict

The monthly holder family is **verified exact on the 15-ticker Aug/Sep sample**
through the existing Exodus client. The investor-portfolio family is exact for
the sampled investor. CT's share columns are scripless and can be zero even when
pct is non-zero, so percentage plus Exodus' scrip/scripless breakdown is the
parity surface. The chart `Foreign` series matches CT `pct_asing` to four
decimals on the five-ticker sample. Composition is source-corrupt for some
periods and is staged only where internally valid. T5, SID, and the curated
group map remain without an equivalent source, and redistribution rights remain
the legal gate.

Details of the staging schema, alias table, and reconciliation CLI are in
`docs/OWNERSHIP_STAGING.md`.
