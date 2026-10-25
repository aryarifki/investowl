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

## Parity against `ct_baseline`

CT baseline contains 7,421 holder rows across 961 tickers, but only May and June
snapshots (`pct_mei`, `pct_jun`). The probe can therefore be compared directly
on those two months only.

- **Exact holder set:** BBCA matches 4/4 in both May and June, including names,
  percentages, scrip/scripless, and `investor.id`.
- **Fuzzy name matching** (normalized names, threshold 0.82): 101 of 134 CT rows
  matched. 33 CT rows and 32 Exodus rows remained unmatched, mostly aliases
  such as `Astra International Tbk` ↔ `ASTRA`,
  `Citibank New York S A Orbis Sicav` ↔ `ORBIS SICAV`, and
  `PERUSAHAAN PERSEROAN (PERSERO) PT DANANTARA ASSET MANAGEMENT` ↔
  `Danantara Asset Management`.
- **Percentage delta** on matched rows: median 0.0000, 63/101 within 0.01,
  95th percentile 0.19, maximum 4.10 (GOTO, see residual list).
- **CT share basis:** `sl_mei`/`sl_jun` are **scripless** holdings, not total
  shares. Dwimuria's portfolio proves it: TOWR `sl_jun` 4,401,224,985 equals
  Exodus scripless; BBCA is scrip-only so CT stores 0 despite 67.73B total.
- **Investor portfolio:** Dwimuria 6/6 tickers exact — BBCA 54.94, TOWR 19.95,
  SSIA 10.24, BELI 4.76, HEAL 3.64, WOOD 1.09.
- **UBO is a different concept:** BBCA UBO is Robert Budi Hartono 55% via
  Dwimuria; BBRI UBO is Hery Gunardi 1% via Negara RI. It does not reproduce
  CT's named >1% holder list.

## Residual discrepancies

| Case | CT | Exodus | Assessment |
|---|---|---|---|
| GOTO `Morgan Stanley And Co International PLC` | 5.36% / 63.79B | 1.26% / 15.01B | CT also has a second Morgan Stanley row (1.35% / 16.09B). Not reconciled; likely entity split, nominee aggregation, or stale CT. |
| ASII `Astra International Tbk` | 1.97% / 795.96M | `ASTRA` 1.39% / 563.49M | Same name family, different shares. Not a naming issue. |
| ASII `Citibank ... Orbis Sicav` | 1.25% / 506.31M | `ORBIS SICAV` 1.44% / 581.08M | Alias is clear; shares still differ. |
| ADRO `Adaro Strategic Investments` | 48.77% | 47.79% | Shares identical (14,045,425,500); denominator/total-share basis differs. |
| AMMN `Maybank Sekuritas ... Registrar`, `Pesona Sukses Cemerlang` | 1.16 / 4.89 | 1.35 / 4.70 | 0.19 pp deltas; shares differ. |
| BRPT `Prajogo Pangestu` | 18.08B | 66.91B (scripless) | Unexplained; CT value is stable across May/June. |
| BBCA `Government of Norway` | absent | 1.01% (1.242B scripless) in May | CT threshold/rounding or filter excluded it; not a source gap. |
| TLKM `The Prudential Assurance Company Limited` | 1.27% | `THE PRUDENTIAL ASSURANCE COMPANY` 1.02% | Alias plus share difference. |

These are reconciliation items, not blockers: the holder identity, period, and
percentage families are present. Percentage comparisons should use a single
agreed denominator, because ADRO shows that the same share count can produce a
different percentage when total shares differ.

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

## Proposed ingestion (not implemented)

Minimal schema, keyed by source identity:

- `ownership_periods(ticker, report_date, total_shares, source, as_of, fetched_at)`
- `ownership_holders(ticker, report_date, investor_id, name, pct, shares, scrip, scripless, classification, location, previous_shares, change, source, fetched_at)`
- `holder_aliases(alias_norm, canonical_norm, confidence, reviewed_by)`
- `holder_movements(ticker, investor_id, movement_date, action, previous_shares, current_shares, source, fetched_at)`

Backfill: Feb–Sep 2026 (8 periods) × 961 tickers, with `/emitten/{symbol}/info`
for `company_id` mapping. At 60 requests/minute this is roughly 2.4 hours and is
resumable per ticker/period.

Migration gates:

1. Coverage: at least 95% of target tickers have all 8 periods.
2. Identity: at least 95% of CT holder rows match after reviewed alias mapping.
3. Percentage: at least 95% within 0.01 using a single denominator, excluding
   the documented residuals above.
4. Isolation: read-only API first; no signal, threshold, model, retraining, or
   scheduler change.

## Verdict

The monthly holder family is **technically replaceable** through the existing
Exodus client. The investor-portfolio family is already exact for the sampled
investor. CT's share columns are scripless and partly stale, so percentage plus
Exodus' own share breakdown should be the parity surface. T5, SID, and the
curated group map remain without an equivalent source, and redistribution
rights remain the legal gate.

## Staging ingest

The staging ingest is now implemented in the isolated `ownership_staging`
schema: 15 tickers × 8 periods, 120 period rows and 955 holder rows, including
Dwimuria's six-company portfolio. See `docs/OWNERSHIP_STAGING.md`. It remains
staging-only; no API, signal, threshold, model, or scheduler wiring.
