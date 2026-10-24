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
| Monthly holder lots, holder change/status, investor portfolio | `ct_baseline.holders` and `investor_holdings` | No corresponding SMtracker ingestion/table found | Blocked pending lawful independent monthly beneficial-owner/investor data with equivalent identity, dates, lot basis, and coverage. |
| Foreign/hidden/retail monthly composition history | `ct_baseline.pct_history`; `monthly_ownership_metrics` has partial aggregate metrics | SMtracker monthly metrics exist, but current coverage is sparse and field semantics are not proven equivalent | Audit per-field coverage and formulas first. Do not substitute current aggregate nyangkut metrics for CT monthly composition. |
| SID history | CT `sid_history`; partial `monthly_ownership_metrics.total_sid` | KSEI/IDX monthly metrics are represented in SMtracker schema | Current populated coverage is documented as sparse. Validate period alignment, calculation, and tickers before using as parity source. |
| T5 transactions and per-investor aggregation | `ct_baseline.t5_transactions` | No matching SMtracker T5 investor-level feed/table found | Blocked pending an authorized independent source. Broker flow/activity is not semantically equivalent to investor T5 and must not be substituted. |
| Conglomerate groups/membership | `ct_baseline.groups` and `group_members` | No equivalent group-membership source found; `analytics_foreign_flow.group_name` is sector data | Blocked pending validated ownership/group mapping. Never interpret sector labels as conglomerates. |
| Issuer and sector metadata | CT `ticker_meta`; SMtracker `tickers`/IDX company profile | IDX universe and company profile | Compare code/name/sector mappings and refresh cadence; keep unknown values unavailable. |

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
current shares, company-profile shareholders, board, and fundamentals. It does
not currently provide equivalent monthly investor holdings, CT-style T5,
historical SID/composition coverage, or conglomerate membership. Therefore the
UI and behavior can be parity-tested, but **100% independent-data parity is not
currently established**. Preserve the CT-backed feature surface and mark
individual fields unavailable if/when the reference is removed before a
validated replacement exists.
