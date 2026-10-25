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
- **Aliases:** 17 reviewed entries in `ownership_staging.holder_aliases`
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
- **Redistribution rights:** the CT license does not cover this third-party
  feed. Permission must be confirmed before storing beyond local analysis or
  exposing it through InvestOwl.

## Implemented staging (not yet exposed)

The staging ingest is implemented in the isolated `ownership_staging` schema:

- `periods`, `holders`, `ingest_runs`, and `holder_aliases`.
- 15 tickers × 8 periods = 120 period rows and 955 holder rows.
- 17 reviewed aliases; resolver and read-only reconciliation CLI.
- Reconciliation: 30/30 ticker-slot comparisons exact, 240 matched rows, zero
  percentage/share mismatches and zero unmatched canonical rows.

Backfill target: Feb–Sep 2026 (8 periods) × 961 CT tickers, with
`/emitten/{symbol}/info` for `company_id` mapping. At 60 requests/minute this is
roughly 2.4 hours and is resumable per ticker/period. It has **not** been run for
the full universe.

Migration gates:

1. Coverage: full-universe backfill (961 tickers × 8 periods) — **open**;
   sample 15/15 tickers have 8/8 periods.
2. Identity: reviewed alias mapping — **sample 240/240 matched**; full
   universe open.
3. Percentage/shares: — **sample 0 mismatches**; full universe open.
4. Isolation: **satisfied** — staging only; no API, signal, threshold, model,
   retraining, or scheduler change.

## Verdict

The monthly holder family is **verified exact on the 15-ticker Aug/Sep sample**
through the existing Exodus client. The investor-portfolio family is exact for
the sampled investor. CT's share columns are scripless and can be zero even when
pct is non-zero, so percentage plus Exodus' scrip/scripless breakdown is the
parity surface. T5, SID, and the curated group map remain without an equivalent
source, and redistribution rights remain the legal gate.

Details of the staging schema, alias table, and reconciliation CLI are in
`docs/OWNERSHIP_STAGING.md`.
