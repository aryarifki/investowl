"""Staging ingest for Stockbit Exodus and KSEI/IDX shareholding payloads.

This module writes to the ``ownership_staging`` schema, providing normalized data
for ``routers.ownership`` and frontend dashboards. Raw responses stay outside the
repository; only normalized fields needed for parity checks and presentation are
stored.

The schema is intentionally separate from ``ct_baseline`` (read-only reference)
and is decoupled from the signal path and the ML model scheduler during the
Canary Exodus evaluation.
"""
from __future__ import annotations

import calendar
import io
import json
import re
import subprocess
import unicodedata
import urllib.request
import zipfile
import zlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from psycopg2.extras import Json, execute_values, register_uuid

SCHEMA = "ownership_staging"
SOURCE = "stockbit_exodus"
ENDPOINT = "/insider/shareholding/companies/{company_id}?report_date={report_date}"
JAKARTA = ZoneInfo("Asia/Jakarta")

# Allow Python UUID objects to be used as bind parameters.
register_uuid()

_FILE_RE = re.compile(r"^(?P<ticker>[A-Z0-9]+)_(?P<date>\d{4}-\d{2}-\d{2})\.json$")

DDL = f"""
CREATE SCHEMA IF NOT EXISTS {SCHEMA};

CREATE TABLE IF NOT EXISTS {SCHEMA}.ingest_runs (
    batch_id UUID PRIMARY KEY,
    source TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    tickers INTEGER NOT NULL DEFAULT 0,
    periods INTEGER NOT NULL DEFAULT 0,
    holders INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',
    notes TEXT
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.periods (
    ticker TEXT NOT NULL,
    company_id BIGINT NOT NULL,
    report_date DATE NOT NULL,
    report_date_label TEXT,
    holder_total_shares NUMERIC(24, 0),
    holder_total_pct NUMERIC(12, 6),
    holder_count INTEGER NOT NULL,
    first_available_date DATE,
    last_available_date DATE,
    source TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, report_date)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.holders (
    ticker TEXT NOT NULL,
    report_date DATE NOT NULL,
    investor_id BIGINT NOT NULL,
    name TEXT NOT NULL,
    investor_type TEXT,
    classification TEXT,
    location TEXT,
    nationality TEXT,
    domicile TEXT,
    pct NUMERIC(12, 6),
    total_shares NUMERIC(24, 0),
    scrip NUMERIC(24, 0),
    scripless NUMERIC(24, 0),
    previous_total_shares NUMERIC(24, 0),
    previous_pct NUMERIC(12, 6),
    change_shares NUMERIC(24, 0),
    change_pct NUMERIC(12, 6),
    change_scrip NUMERIC(24, 0),
    change_scripless NUMERIC(24, 0),
    source TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, report_date, investor_id),
    FOREIGN KEY (ticker, report_date)
        REFERENCES {SCHEMA}.periods (ticker, report_date) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.holder_aliases (
    alias_norm TEXT PRIMARY KEY,
    canonical_norm TEXT NOT NULL,
    confidence NUMERIC(4, 3) NOT NULL DEFAULT 1.000
        CHECK (confidence > 0 AND confidence <= 1),
    reviewed_by TEXT NOT NULL,
    notes TEXT,
    source TEXT NOT NULL DEFAULT 'manual_review',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS holders_investor_idx
    ON {SCHEMA}.holders (investor_id);
CREATE INDEX IF NOT EXISTS holders_name_idx
    ON {SCHEMA}.holders (name);
CREATE INDEX IF NOT EXISTS holder_aliases_canonical_idx
    ON {SCHEMA}.holder_aliases (canonical_norm);
CREATE INDEX IF NOT EXISTS periods_report_date_idx
    ON {SCHEMA}.periods (report_date);

-- Family/provenance fields for the widened backfill. Existing holder runs keep
-- the default family so the original ingest remains backward compatible.
ALTER TABLE {SCHEMA}.ingest_runs
    ADD COLUMN IF NOT EXISTS family TEXT NOT NULL DEFAULT 'holders';
ALTER TABLE {SCHEMA}.ingest_runs
    ADD COLUMN IF NOT EXISTS rows_written INTEGER NOT NULL DEFAULT 0;
ALTER TABLE {SCHEMA}.ingest_runs
    ADD COLUMN IF NOT EXISTS args JSONB;

CREATE TABLE IF NOT EXISTS {SCHEMA}.company_meta (
    ticker TEXT PRIMARY KEY,
    company_id BIGINT,
    name TEXT,
    exchange TEXT,
    sector TEXT,
    sub_sector TEXT,
    status TEXT,
    country TEXT,
    source_updated_at TEXT,
    source TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.composition_periods (
    ticker TEXT NOT NULL,
    report_date DATE NOT NULL,
    total_shares NUMERIC(24, 0),
    total_scrip NUMERIC(24, 0),
    total_scripless NUMERIC(24, 0),
    scrip_pct NUMERIC(12, 6),
    scripless_pct NUMERIC(12, 6),
    previous_report_date DATE,
    first_available_date DATE,
    last_available_date DATE,
    source TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, report_date)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.composition_items (
    ticker TEXT NOT NULL,
    report_date DATE NOT NULL,
    position INTEGER NOT NULL,
    label TEXT NOT NULL,
    item_kind TEXT NOT NULL,
    shares NUMERIC(24, 0),
    pct NUMERIC(12, 6),
    previous_shares NUMERIC(24, 0),
    previous_pct NUMERIC(12, 6),
    color_light TEXT,
    color_dark TEXT,
    source TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (ticker, report_date, position),
    FOREIGN KEY (ticker, report_date)
        REFERENCES {SCHEMA}.composition_periods (ticker, report_date)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.ownership_chart_snapshots (
    ticker TEXT NOT NULL,
    value_year INTEGER NOT NULL,
    shareholder_type TEXT NOT NULL DEFAULT 'all',
    last_update TEXT,
    first_available_date DATE,
    last_available_date DATE,
    source TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, value_year)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.ownership_chart_points (
    ticker TEXT NOT NULL,
    value_year INTEGER NOT NULL,
    point_date DATE NOT NULL,
    label TEXT,
    category TEXT NOT NULL,
    pct NUMERIC(12, 6),
    shares NUMERIC(24, 0),
    total_shares NUMERIC(24, 0),
    total_pct NUMERIC(12, 6),
    source TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (ticker, value_year, point_date, category),
    FOREIGN KEY (ticker, value_year)
        REFERENCES {SCHEMA}.ownership_chart_snapshots (ticker, value_year)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.majorholder_movements (
    ticker TEXT NOT NULL,
    movement_id TEXT NOT NULL,
    movement_date DATE NOT NULL,
    name TEXT NOT NULL,
    symbol TEXT,
    previous_shares NUMERIC(24, 0),
    previous_pct NUMERIC(12, 6),
    current_shares NUMERIC(24, 0),
    current_pct NUMERIC(12, 6),
    change_shares NUMERIC(24, 0),
    change_pct NUMERIC(12, 6),
    action_type TEXT,
    nationality TEXT,
    broker_code TEXT,
    broker_group TEXT,
    price NUMERIC(24, 6),
    value NUMERIC(24, 0),
    is_estimated_price BOOLEAN,
    data_source_label TEXT,
    data_source_type TEXT,
    badges JSONB,
    source TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, movement_id, movement_date)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.ubo_snapshots (
    ticker TEXT NOT NULL,
    from_report_date DATE NOT NULL,
    to_report_date DATE NOT NULL,
    source TEXT NOT NULL,
    source_endpoint TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, from_report_date, to_report_date)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.ubo_owners (
    ticker TEXT NOT NULL,
    from_report_date DATE NOT NULL,
    to_report_date DATE NOT NULL,
    name TEXT NOT NULL,
    pct_to NUMERIC(12, 6),
    pct_from NUMERIC(12, 6),
    subholdings JSONB,
    source TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (ticker, from_report_date, to_report_date, name),
    FOREIGN KEY (ticker, from_report_date, to_report_date)
        REFERENCES {SCHEMA}.ubo_snapshots (ticker, from_report_date, to_report_date)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.backfill_state (
    family TEXT NOT NULL,
    ticker TEXT NOT NULL,
    period_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (family, ticker, period_key)
);

CREATE INDEX IF NOT EXISTS composition_items_label_idx
    ON {SCHEMA}.composition_items (label);
CREATE INDEX IF NOT EXISTS chart_points_date_idx
    ON {SCHEMA}.ownership_chart_points (point_date);
CREATE INDEX IF NOT EXISTS majorholder_date_idx
    ON {SCHEMA}.majorholder_movements (movement_date);
CREATE INDEX IF NOT EXISTS backfill_state_status_idx
    ON {SCHEMA}.backfill_state (family, status);

-- Reverse index over the source-backed holder snapshots. Derived, not synthesized:
-- it exposes exactly the staged holder rows, with period provenance.
CREATE OR REPLACE VIEW {SCHEMA}.investor_holdings AS
SELECT
    h.name,
    h.ticker,
    p.report_date,
    h.pct,
    h.total_shares,
    h.scrip,
    h.scripless,
    h.classification,
    h.nationality,
    h.source,
    h.fetched_at
FROM {SCHEMA}.holders h
JOIN {SCHEMA}.periods p
  ON p.ticker = h.ticker AND p.report_date = h.report_date;

CREATE OR REPLACE VIEW {SCHEMA}.investor_index AS
SELECT name, COUNT(DISTINCT ticker) AS ticker_count, SUM(total_shares) AS total_shares
FROM {SCHEMA}.investor_holdings
GROUP BY name;

-- 1. Normalized Composition View (Resolves broken total_shares=1 in Exodus)
CREATE OR REPLACE VIEW {SCHEMA}.v_composition_normalized AS
SELECT 
    ci.ticker,
    ci.report_date,
    ci.position,
    ci.label,
    ci.item_kind,
    ci.shares,
    ci.pct AS raw_pct,
    CASE 
        WHEN cp.total_shares IS NOT NULL AND cp.total_shares > 1 THEN ci.pct
        WHEN cs.listed_shares IS NOT NULL AND cs.listed_shares > 0 THEN 
            ROUND((ci.shares / cs.listed_shares) * 100.0, 4)
        ELSE ci.pct
    END AS normalized_pct,
    COALESCE(NULLIF(cp.total_shares, 1), cs.listed_shares) AS effective_total_shares,
    ci.color_light,
    ci.color_dark,
    ci.source,
    ci.fetched_at
FROM {SCHEMA}.composition_items ci
JOIN {SCHEMA}.composition_periods cp
  ON cp.ticker = ci.ticker AND cp.report_date = ci.report_date
LEFT JOIN public.company_shares cs
  ON cs.ticker = ci.ticker;

-- 2. Explorer: Big Player Menambah Porsi Bulan Ini
CREATE OR REPLACE VIEW {SCHEMA}.v_explorer_naik_porsi AS
SELECT 
    h.ticker,
    h.report_date,
    SUM(COALESCE(h.change_pct, 0)) AS total_pct_change,
    SUM(COALESCE(h.change_shares, 0)) AS total_shares_change,
    COUNT(h.investor_id) AS increasing_holders_count
FROM {SCHEMA}.holders h
WHERE h.change_pct > 0.0
GROUP BY h.ticker, h.report_date
HAVING SUM(COALESCE(h.change_pct, 0)) > 0.1;

-- 3. Explorer: Masuknya Big Player Baru Bulan Ini
CREATE OR REPLACE VIEW {SCHEMA}.v_explorer_baru AS
SELECT 
    h.ticker,
    h.report_date,
    h.name AS new_holder_name,
    h.pct AS new_holder_pct,
    h.total_shares AS new_holder_shares,
    h.classification,
    h.nationality
FROM {SCHEMA}.holders h
WHERE (h.previous_pct IS NULL OR h.previous_pct = 0 OR h.previous_total_shares IS NULL OR h.previous_total_shares = 0)
  AND h.pct >= 1.0;

-- 4. Explorer: Pemegang Saham Mayoritas Menambah Porsi
CREATE OR REPLACE VIEW {SCHEMA}.v_explorer_mayoritas AS
SELECT 
    h.ticker,
    h.report_date,
    h.name AS majority_holder_name,
    h.pct AS current_pct,
    h.previous_pct,
    h.change_pct,
    h.change_shares
FROM {SCHEMA}.holders h
WHERE h.pct >= 10.0
  AND h.previous_pct IS NOT NULL 
  AND h.previous_pct > 0
  AND h.change_pct > 0.0;

-- 5. Explorer: Kepemilikan Foreign Meningkat >= 0.1 pp
CREATE OR REPLACE VIEW {SCHEMA}.v_explorer_foreign_naik AS
WITH foreign_ranks AS (
    SELECT 
        ticker,
        point_date,
        pct AS foreign_pct,
        LAG(pct) OVER (PARTITION BY ticker ORDER BY point_date) AS prev_foreign_pct
    FROM {SCHEMA}.ownership_chart_points
    WHERE category = 'Foreign'
)
SELECT 
    ticker,
    point_date,
    foreign_pct,
    prev_foreign_pct,
    (foreign_pct - prev_foreign_pct) AS foreign_pct_change
FROM foreign_ranks
WHERE (foreign_pct - prev_foreign_pct) >= 0.1;

-- 6. Explorer: Foreign Akumulasi 3 Bulan Beruntun
CREATE OR REPLACE VIEW {SCHEMA}.v_explorer_foreign_3bulan AS
WITH foreign_series AS (
    SELECT 
        ticker,
        point_date,
        pct AS p0,
        LAG(pct, 1) OVER (PARTITION BY ticker ORDER BY point_date) AS p1,
        LAG(pct, 2) OVER (PARTITION BY ticker ORDER BY point_date) AS p2,
        LAG(pct, 3) OVER (PARTITION BY ticker ORDER BY point_date) AS p3
    FROM {SCHEMA}.ownership_chart_points
    WHERE category = 'Foreign'
)
SELECT 
    ticker,
    point_date,
    p0 AS current_foreign_pct,
    p1 AS m1_foreign_pct,
    p2 AS m2_foreign_pct,
    p3 AS m3_foreign_pct,
    (p0 - p3) AS total_3m_change
FROM foreign_series
WHERE p3 IS NOT NULL 
  AND p0 > p1 
  AND p1 > p2 
  AND p2 > p3;

-- 7. Explorer: Pembelian Aktif Majorholder Sebulan Terakhir
CREATE OR REPLACE VIEW {SCHEMA}.v_explorer_aktif_beli AS
SELECT 
    ticker,
    name AS buyer_name,
    COUNT(*) AS buy_transactions_count,
    SUM(COALESCE(value, 0)) AS total_buy_value,
    SUM(COALESCE(change_shares, 0)) AS total_buy_shares,
    MAX(movement_date) AS last_buy_date
FROM {SCHEMA}.majorholder_movements
WHERE action_type = 'BUY'
  AND movement_date >= (CURRENT_DATE - INTERVAL '30 days')
GROUP BY ticker, name
HAVING COUNT(*) >= 2;

-- 8. Explorer: Emiten Buyback Bulan Ini
CREATE OR REPLACE VIEW {SCHEMA}.v_explorer_buyback AS
SELECT 
    h.ticker,
    h.report_date,
    h.name AS treasury_holder_name,
    h.pct AS treasury_pct,
    h.change_pct,
    h.change_shares
FROM {SCHEMA}.holders h
WHERE (h.name ILIKE '%TREASURY%' OR h.name ILIKE '%BUYBACK%' OR h.name ILIKE '%SAHAM TERCATAT KEMBALI%')
   OR (h.classification ILIKE '%TREASURY%');

-- 9. Explorer: Investor Aktif Sebulan Terakhir
CREATE OR REPLACE VIEW {SCHEMA}.v_explorer_investor_aktif AS
SELECT 
    name AS investor_name,
    COUNT(DISTINCT ticker) AS tickers_traded_count,
    COUNT(*) AS transactions_count,
    SUM(CASE WHEN action_type = 'BUY' THEN COALESCE(value, 0) ELSE -COALESCE(value, 0) END) AS net_value,
    SUM(CASE WHEN action_type = 'BUY' THEN 1 ELSE 0 END) AS buy_count,
    SUM(CASE WHEN action_type = 'SELL' THEN 1 ELSE 0 END) AS sell_count,
    MAX(movement_date) AS last_transaction_date
FROM {SCHEMA}.majorholder_movements
WHERE movement_date >= (CURRENT_DATE - INTERVAL '30 days')
GROUP BY name
HAVING COUNT(*) >= 5;

-- 10. Explorer: Investor Menambah Porsi >= Rp5 Miliar Sebulan Terakhir
CREATE OR REPLACE VIEW {SCHEMA}.v_explorer_investor_nambah AS
SELECT 
    name AS investor_name,
    COUNT(DISTINCT ticker) AS tickers_bought_count,
    COUNT(*) AS buy_transactions_count,
    SUM(COALESCE(value, 0)) AS total_buy_value,
    MAX(movement_date) AS last_buy_date
FROM {SCHEMA}.majorholder_movements
WHERE action_type = 'BUY'
  AND movement_date >= (CURRENT_DATE - INTERVAL '30 days')
GROUP BY name
HAVING SUM(COALESCE(value, 0)) >= 5000000000;

-- 11. Conglomerate Groups & Dynamic Members
CREATE TABLE IF NOT EXISTS {SCHEMA}.stockbit_conglomerate_catalogs (
    catalog_id text,
    catalog_code text PRIMARY KEY,
    catalog_name text NOT NULL,
    slug text NOT NULL UNIQUE,
    logo_url text,
    catalog_desc text,
    sort_order integer DEFAULT 0,
    is_active boolean DEFAULT true,
    member_count integer DEFAULT 0,
    synced_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.stockbit_conglomerate_members (
    catalog_code text REFERENCES {SCHEMA}.stockbit_conglomerate_catalogs(catalog_code) ON DELETE CASCADE,
    ticker text NOT NULL,
    company_id text,
    company_name text,
    last_price numeric,
    market_cap numeric,
    icon_url text,
    updated_at timestamptz DEFAULT now(),
    PRIMARY KEY (catalog_code, ticker)
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.conglomerate_groups (
    slug text PRIMARY KEY,
    name text NOT NULL,
    hub_entity text,
    description text,
    patterns text[],
    logo_url text,
    catalog_code text
);

ALTER TABLE {SCHEMA}.conglomerate_groups ADD COLUMN IF NOT EXISTS logo_url text;
ALTER TABLE {SCHEMA}.conglomerate_groups ADD COLUMN IF NOT EXISTS catalog_code text;

CREATE OR REPLACE VIEW {SCHEMA}.v_conglomerate_members AS
WITH manual_members AS (
    SELECT 
        lower(regexp_replace(g.group_name, '[^a-zA-Z0-9]+', '-', 'g')) AS group_slug,
        COALESCE(cg.name, g.group_name) AS group_name,
        m.ticker,
        'curated_baseline' AS match_source
    FROM ct_baseline.groups g
    JOIN ct_baseline.group_members m ON m.group_name = g.group_name
    LEFT JOIN {SCHEMA}.conglomerate_groups cg 
      ON cg.slug = lower(regexp_replace(g.group_name, '[^a-zA-Z0-9]+', '-', 'g'))
),
ubo_matches AS (
    SELECT 
        cg.slug AS group_slug,
        cg.name AS group_name,
        u.ticker,
        'ubo_match' AS match_source
    FROM {SCHEMA}.conglomerate_groups cg
    CROSS JOIN LATERAL (
        SELECT DISTINCT ticker
        FROM {SCHEMA}.ubo_owners uo
        WHERE EXISTS (
            SELECT 1 FROM unnest(cg.patterns) pat
            WHERE uo.name ILIKE pat OR uo.subholdings::text ILIKE pat
        )
    ) u
),
stockbit_matches AS (
    SELECT
        scc.slug AS group_slug,
        COALESCE(cg.name, scc.catalog_name) AS group_name,
        scm.ticker,
        'stockbit_catalog' AS match_source
    FROM {SCHEMA}.stockbit_conglomerate_catalogs scc
    JOIN {SCHEMA}.stockbit_conglomerate_members scm ON scm.catalog_code = scc.catalog_code
    LEFT JOIN {SCHEMA}.conglomerate_groups cg ON cg.slug = scc.slug
),
combined AS (
    SELECT group_slug, group_name, ticker, match_source FROM manual_members
    UNION
    SELECT group_slug, group_name, ticker, match_source FROM ubo_matches
    UNION
    SELECT group_slug, group_name, ticker, match_source FROM stockbit_matches
)
SELECT 
    group_slug,
    group_name,
    ticker,
    string_agg(DISTINCT match_source, '+') AS source_detail
FROM combined
GROUP BY group_slug, group_name, ticker;

-- 12. Corporate Action Splits & Factor Adjustment
CREATE TABLE IF NOT EXISTS {SCHEMA}.corporate_action_splits (
    ticker varchar(16) NOT NULL,
    action_type varchar(32) NOT NULL,
    ex_date date NOT NULL,
    ratio_old numeric,
    ratio_new numeric,
    split_factor numeric NOT NULL,
    raw_payload jsonb,
    fetched_at timestamp with time zone DEFAULT now(),
    PRIMARY KEY (ticker, action_type, ex_date)
);

CREATE OR REPLACE FUNCTION {SCHEMA}.fn_split_adjustment_factor(p_ticker text, p_as_of_date date)
RETURNS numeric AS $fn$
DECLARE
    v_factor numeric := 1.0;
    r RECORD;
BEGIN
    FOR r IN 
        SELECT split_factor 
        FROM {SCHEMA}.corporate_action_splits
        WHERE ticker = p_ticker 
          AND ex_date > p_as_of_date
    LOOP
        v_factor := v_factor * r.split_factor;
    END LOOP;
    RETURN v_factor;
END;
$fn$ LANGUAGE plpgsql STABLE;

-- 13. KSEI Balancepos (Official Monthly Securities Ownership Breakdown)
CREATE TABLE IF NOT EXISTS {SCHEMA}.ksei_balancepos_periods (
    period_date DATE PRIMARY KEY,
    total_emitens INTEGER NOT NULL DEFAULT 0,
    source_url TEXT NOT NULL,
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.ksei_balancepos_items (
    period_date DATE NOT NULL,
    ticker TEXT NOT NULL,
    sec_type TEXT NOT NULL DEFAULT 'EQUITY',
    sec_num NUMERIC(24, 0) NOT NULL,
    price NUMERIC(15, 2),
    local_is NUMERIC(24, 0) DEFAULT 0,
    local_cp NUMERIC(24, 0) DEFAULT 0,
    local_pf NUMERIC(24, 0) DEFAULT 0,
    local_ib NUMERIC(24, 0) DEFAULT 0,
    local_id NUMERIC(24, 0) DEFAULT 0,
    local_mf NUMERIC(24, 0) DEFAULT 0,
    local_sc NUMERIC(24, 0) DEFAULT 0,
    local_fd NUMERIC(24, 0) DEFAULT 0,
    local_ot NUMERIC(24, 0) DEFAULT 0,
    local_total NUMERIC(24, 0) NOT NULL,
    foreign_is NUMERIC(24, 0) DEFAULT 0,
    foreign_cp NUMERIC(24, 0) DEFAULT 0,
    foreign_pf NUMERIC(24, 0) DEFAULT 0,
    foreign_ib NUMERIC(24, 0) DEFAULT 0,
    foreign_id NUMERIC(24, 0) DEFAULT 0,
    foreign_mf NUMERIC(24, 0) DEFAULT 0,
    foreign_sc NUMERIC(24, 0) DEFAULT 0,
    foreign_fd NUMERIC(24, 0) DEFAULT 0,
    foreign_ot NUMERIC(24, 0) DEFAULT 0,
    foreign_total NUMERIC(24, 0) NOT NULL,
    total_scriptless NUMERIC(24, 0) NOT NULL,
    pct_scriptless NUMERIC(8, 4),
    pct_asing NUMERIC(8, 4),
    pct_ritel NUMERIC(8, 4),
    source TEXT NOT NULL DEFAULT 'ksei_balancepos',
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (period_date, ticker)
);
CREATE INDEX IF NOT EXISTS idx_ksei_bp_ticker ON {SCHEMA}.ksei_balancepos_items (ticker);
CREATE INDEX IF NOT EXISTS idx_ksei_bp_period ON {SCHEMA}.ksei_balancepos_items (period_date);

-- 14. KSEI Statis (Official Monthly Master Securities File)
CREATE TABLE IF NOT EXISTS {SCHEMA}.ksei_statis_items (
    period_date DATE NOT NULL,
    ticker TEXT NOT NULL,
    description TEXT,
    sec_type TEXT,
    isin_code TEXT,
    issuer_name TEXT,
    status TEXT,
    listing_date DATE,
    nominal_value NUMERIC(18, 2),
    num_of_sec NUMERIC(24, 0),
    total_scripless NUMERIC(24, 0),
    local_pct NUMERIC(8, 4),
    foreign_pct NUMERIC(8, 4),
    sector TEXT,
    closing_price NUMERIC(15, 2),
    source TEXT NOT NULL DEFAULT 'ksei_statis',
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (period_date, ticker)
);
CREATE INDEX IF NOT EXISTS idx_ksei_statis_ticker ON {SCHEMA}.ksei_statis_items (ticker);

-- 15. View: Normalized KSEI Composition (Local, Foreign, Retail, Institution)
DROP VIEW IF EXISTS {SCHEMA}.v_composition_ksei_normalized;
CREATE OR REPLACE VIEW {SCHEMA}.v_composition_ksei_normalized AS
WITH period_holder_date AS (
    SELECT
        kp.period_date,
        (
            SELECT MAX(hp.report_date)
            FROM (SELECT DISTINCT report_date FROM {SCHEMA}.holders) hp
            WHERE hp.report_date <= kp.period_date
        ) AS effective_holder_date
    FROM (SELECT DISTINCT period_date FROM {SCHEMA}.ksei_balancepos_items) kp
),
for_named AS (
    SELECT 
        k.ticker,
        k.period_date,
        SUM(h.pct) AS raw_for_total_pct,
        ROUND((SUM(h.scripless) * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS named_for_gt1_pct
    FROM {SCHEMA}.ksei_balancepos_items k
    JOIN period_holder_date phd ON phd.period_date = k.period_date
    JOIN {SCHEMA}.holders h 
      ON h.ticker = k.ticker AND h.report_date = phd.effective_holder_date
    WHERE 
        UPPER(TRIM(COALESCE(h.location, ''))) = 'A'
        OR (
            NULLIF(TRIM(h.location), '') IS NULL AND (
                (NULLIF(TRIM(h.nationality), '') IS NOT NULL AND UPPER(TRIM(h.nationality)) NOT IN ('INDONESIAN', 'INDONESIA', 'LOCAL'))
                OR (NULLIF(TRIM(h.domicile), '') IS NOT NULL AND UPPER(TRIM(h.domicile)) NOT IN ('INDONESIA', 'INDONESIAN', 'LOCAL'))
                OR h.classification ILIKE '%FOREIGN%'
            )
        )
    GROUP BY k.ticker, k.period_date, k.total_scriptless
),
ind_named AS (
    SELECT 
        k.ticker,
        k.period_date,
        SUM(h.pct) AS raw_ind_total_pct,
        ROUND((SUM(h.scripless) * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS named_ind_gt1_pct
    FROM {SCHEMA}.ksei_balancepos_items k
    JOIN period_holder_date phd ON phd.period_date = k.period_date
    JOIN {SCHEMA}.holders h 
      ON h.ticker = k.ticker AND h.report_date = phd.effective_holder_date
    WHERE 
        NOT (
            UPPER(TRIM(COALESCE(h.location, ''))) = 'A'
            OR (
                NULLIF(TRIM(h.location), '') IS NULL AND (
                    (NULLIF(TRIM(h.nationality), '') IS NOT NULL AND UPPER(TRIM(h.nationality)) NOT IN ('INDONESIAN', 'INDONESIA', 'LOCAL'))
                    OR (NULLIF(TRIM(h.domicile), '') IS NOT NULL AND UPPER(TRIM(h.domicile)) NOT IN ('INDONESIA', 'INDONESIAN', 'LOCAL'))
                    OR h.classification ILIKE '%FOREIGN%'
                )
            )
        )
        AND (
            h.classification IN ('Individual', 'Perorangan')
            OR h.investor_type = 'ID'
        )
    GROUP BY k.ticker, k.period_date, k.total_scriptless
)
SELECT
    k.period_date,
    k.ticker,
    k.sec_num AS total_shares,
    k.total_scriptless,
    k.pct_scriptless,
    k.pct_asing,
    CASE 
        WHEN COALESCE(fn.named_for_gt1_pct, 0.0) <= k.pct_asing + 0.01 
        THEN COALESCE(fn.named_for_gt1_pct, 0.0)
        ELSE k.pct_asing 
    END AS pct_asing_gt1,
    CASE 
        WHEN COALESCE(fn.named_for_gt1_pct, 0.0) <= k.pct_asing + 0.01 
        THEN ROUND(GREATEST(0.0, k.pct_asing - COALESCE(fn.named_for_gt1_pct, 0.0))::numeric, 4)
        ELSE 0.0 
    END AS pct_asing_lt1,
    k.pct_ritel AS pct_ritel_ksei_id,
    CASE 
        WHEN COALESCE(i.named_ind_gt1_pct, 0.0) <= k.pct_ritel + 0.01 
        THEN COALESCE(i.named_ind_gt1_pct, 0.0)
        ELSE k.pct_ritel 
    END AS pct_individual_gt1,
    CASE 
        WHEN COALESCE(i.named_ind_gt1_pct, 0.0) <= k.pct_ritel + 0.01 
        THEN ROUND(GREATEST(0.0, k.pct_ritel - COALESCE(i.named_ind_gt1_pct, 0.0))::numeric, 4)
        ELSE 0.0 
    END AS pct_ritel_pure,
    ROUND((k.local_cp * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_local_corporate,
    ROUND((k.local_is * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_local_insurance,
    ROUND((k.local_pf * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_local_pension,
    ROUND((k.local_mf * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_local_mutual_fund,
    ROUND((k.local_ib * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_local_bank,
    ROUND((k.local_sc * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_local_securities,
    ROUND((k.local_fd * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_local_foundation,
    ROUND((k.local_ot * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_local_other,
    ROUND(((k.local_total - k.local_id) * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_local_institution,
    ROUND((k.foreign_cp * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_foreign_corporate,
    ROUND((k.foreign_is * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_foreign_insurance,
    ROUND((k.foreign_pf * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_foreign_pension,
    ROUND((k.foreign_mf * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_foreign_mutual_fund,
    ROUND((k.foreign_ib * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_foreign_bank,
    ROUND((k.foreign_sc * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_foreign_securities,
    ROUND((k.foreign_fd * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_foreign_foundation,
    ROUND((k.foreign_ot * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_foreign_other,
    ROUND(((k.foreign_total - k.foreign_id) * 100.0 / NULLIF(k.total_scriptless, 0)), 4) AS pct_foreign_institution,
    COALESCE(fn.named_for_gt1_pct, 0.0) AS raw_foreign_gt1_pct,
    COALESCE(i.named_ind_gt1_pct, 0.0) AS raw_individual_gt1_pct,
    (
        COALESCE(fn.named_for_gt1_pct, 0.0) <= k.pct_asing + 0.01 
        AND COALESCE(i.named_ind_gt1_pct, 0.0) <= k.pct_ritel + 0.01
    ) AS is_valid
FROM {SCHEMA}.ksei_balancepos_items k
LEFT JOIN ind_named i 
  ON i.ticker = k.ticker AND i.period_date = k.period_date
LEFT JOIN for_named fn 
  ON fn.ticker = k.ticker AND fn.period_date = k.period_date;

-- 16. View: T5 Transactions (Compatible with Majorholder Movements)
CREATE OR REPLACE VIEW {SCHEMA}.v_t5_transactions AS
SELECT 
    ticker,
    movement_date,
    name AS investor_name,
    broker_code AS broker,
    action_type AS action,
    ROUND(change_shares / 100.0) AS change_lot,
    ROUND(value / 1000000000.0, 4) AS value_m,
    price,
    change_pct
FROM {SCHEMA}.majorholder_movements
WHERE broker_code IS NOT NULL AND broker_code != '';

-- 17. IDX BAE Monthly Shareholder Registration Reports (SID History)
CREATE TABLE IF NOT EXISTS {SCHEMA}.idx_shareholder_reports (
    period_date DATE NOT NULL,
    ticker VARCHAR(16) NOT NULL,
    total_shareholders INTEGER NOT NULL,
    prev_shareholders INTEGER,
    change_shareholders INTEGER,
    pct_shareholders_change NUMERIC(8, 4),
    bae_name VARCHAR(150),
    announcement_id VARCHAR(100),
    attachment_url TEXT,
    source TEXT NOT NULL DEFAULT 'idx_bae',
    batch_id UUID NOT NULL REFERENCES {SCHEMA}.ingest_runs (batch_id),
    fetched_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (period_date, ticker)
);
CREATE INDEX IF NOT EXISTS idx_idx_sh_ticker ON {SCHEMA}.idx_shareholder_reports (ticker);
CREATE INDEX IF NOT EXISTS idx_idx_sh_period ON {SCHEMA}.idx_shareholder_reports (period_date);

-- 18. View: Monthly SID Growth & Retail Distribution
DROP VIEW IF EXISTS {SCHEMA}.v_sid_history;
CREATE OR REPLACE VIEW {SCHEMA}.v_sid_history AS
SELECT
    r.ticker,
    r.period_date,
    to_char(r.period_date, 'YYYY-MM') AS month_key,
    r.total_shareholders,
    r.prev_shareholders,
    r.change_shareholders,
    r.pct_shareholders_change,
    r.bae_name,
    k.pct_ritel AS ksei_pct_ritel,
    k.local_id AS ksei_local_id_shares,
    ROUND(k.local_id / NULLIF(r.total_shareholders, 0)) AS avg_retail_shares,
    r.attachment_url,
    r.fetched_at
FROM {SCHEMA}.idx_shareholder_reports r
LEFT JOIN {SCHEMA}.ksei_balancepos_items k
  ON k.ticker = r.ticker AND k.period_date = r.period_date;
"""


def _raw(node: Any) -> Any:
    """Unwrap the API's ``{"raw": ..., "formatted": ...}`` envelopes."""
    if isinstance(node, dict):
        return node.get("raw")
    return node


def _raw_value(node: Any) -> Any:
    """Unwrap nested ``{"raw": {"value": ...}}`` price/value envelopes."""
    if isinstance(node, dict):
        if "raw" in node:
            return _raw_value(node.get("raw"))
        if "value" in node:
            return _raw_value(node.get("value"))
        return None
    return node


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        value = value.strip().replace(",", "")
        if not value or value == "-":
            return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def label_date(value: Any) -> date | None:
    """Parse the display label used by the API, e.g. ``30 Jun 26``."""
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%d %b %y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _month_date(value: Any) -> date | None:
    """Parse ``YYYY-MM`` from the chart metadata into the first day of the month."""
    if value is None or value == "":
        return None
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:7] + "-01")
    except ValueError:
        return _date(text)


def _chart_date(unix_value: Any, label: Any) -> date | None:
    """Resolve chart points to the Jakarta calendar date.

    The API's epoch timestamps are midnight Jakarta time; converting in UTC
    would shift every point one day earlier and break CT month parity.
    """
    if unix_value not in (None, ""):
        try:
            stamp = int(str(unix_value).strip())
            return datetime.fromtimestamp(stamp, tz=timezone.utc).astimezone(JAKARTA).date()
        except (TypeError, ValueError, OSError):
            pass
    if label:
        try:
            return datetime.strptime(str(label).strip(), "%b %y").date()
        except ValueError:
            return None
    return None


def _bool(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


# Category labels observed on the Exodus composition view. Anything else is a
# named holder row (for example ``DWIMURIA INVESTAMA ANDALAN`` or ``TOYOTA MOTOR``).
_COMPOSITION_CATEGORIES = frozenset(
    {
        "ASSOC/SOCIAL ORG",
        "BANK",
        "BROKERAGE FIRMS",
        "CAPITAL MARKET INST.",
        "CENTRAL BANK",
        "COOPERATIVES",
        "CORPORATE",
        "CV / LIMITED PARTNERSHIP",
        "EDUCATIONAL INSTITUTION",
        "EXCHANGE TRADED FUNDS",
        "FINANCIAL INSTITUTIONAL",
        "FIRM",
        "FOUNDATION",
        "GOVERNMENT",
        "HEDGE FUND",
        "INDIVIDUAL",
        "INSURANCE",
        "INTERNATIONAL ORGANIZATION",
        "INVESTMENT ADVISORS",
        "INVESTMENT MANAGER",
        "MUTUAL FUNDS",
        "PARTNERSHIP",
        "PENSION FUNDS",
        "PRIVATE BANK",
        "PRIVATE EQUITY",
        "SECURITIES COMPANY",
        "SOVEREIGN WEALTH FUND",
        "STATE OWNED COMPANY",
        "STATE OWNED ENTERPRISES",
        "TRUST",
        "TRUSTEE BANK",
        "VENTURE CAPITAL",
    }
)


def composition_item_kind(label: str) -> str:
    text = " ".join(str(label or "").upper().split())
    return "category" if text in _COMPOSITION_CATEGORIES else "named_holder"


def composition_period_issue(
    period: Mapping[str, Any], items: Sequence[Mapping[str, Any]]
) -> str | None:
    """Return a reason when a source composition period is internally invalid.

    Exodus occasionally returns a broken period (observed on BBCA 2026-08-31:
    ``total_shares=1`` and percentages equal to ``shares * 100``). Writing that
    row would poison parity checks, so the period is skipped rather than
    repaired or synthesized. The valid periods from the same response are kept.
    """
    total = period.get("total_shares")
    if total is None or total <= 0:
        return f"total_shares tidak valid: {total!r}"

    item_shares = [item.get("shares") for item in items]
    if not item_shares or any(value is None for value in item_shares):
        return "shares item tidak lengkap"
    item_sum = sum(item_shares)
    if item_sum <= 0:
        return "jumlah shares item nol"

    pcts = [item.get("pct") for item in items]
    if not pcts or any(value is None for value in pcts):
        return "percentage item tidak lengkap"
    if any(value < 0 or value > Decimal("100.0001") for value in pcts):
        return "percentage item di luar 0..100"
    pct_sum = sum(pcts)
    if not (Decimal("99") <= pct_sum <= Decimal("101")):
        return f"total percentage {pct_sum:.4f} bukan ~100"

    if abs(item_sum - total) / total > Decimal("0.05"):
        return f"total_shares {total} tidak cocok dengan jumlah item {item_sum}"

    scrip = period.get("scrip_pct")
    scripless = period.get("scripless_pct")
    if scrip is not None and scripless is not None:
        combined = scrip + scripless
        if not (Decimal("99") <= combined <= Decimal("101")):
            return f"scrip+scripless {combined:.4f} bukan ~100"
    return None


def parse_payload(payload: dict[str, Any], *, ticker: str, report_date: date) -> dict[str, Any]:
    """Validate one API payload and return normalized period/holder rows."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload tidak memiliki objek data")

    symbol = str(data.get("symbol") or "").strip().upper()
    if symbol != ticker.upper():
        raise ValueError(f"Symbol payload {symbol!r} tidak cocok dengan {ticker!r}")

    label = data.get("report_date")
    parsed_label = label_date(label)
    if parsed_label and parsed_label != report_date:
        raise ValueError(
            f"report_date payload {label!r} ({parsed_label}) tidak cocok dengan {report_date}"
        )

    holders = data.get("holders")
    if not isinstance(holders, list) or not holders:
        raise ValueError("Payload tidak memiliki holders")

    company_id = data.get("id")
    if company_id is None:
        raise ValueError("Payload tidak memiliki company id")
    try:
        company_id = int(company_id)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"company id tidak valid: {company_id!r}") from exc

    seen: set[int] = set()
    holder_rows: list[dict[str, Any]] = []
    for holder in holders:
        investor = holder.get("investor") or {}
        investor_id = investor.get("id")
        if investor_id is None:
            raise ValueError(f"Holder tanpa investor.id: {investor.get('name')!r}")
        try:
            investor_id = int(investor_id)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"investor.id tidak valid: {investor_id!r}") from exc
        if investor_id in seen:
            raise ValueError(f"investor.id duplikat dalam satu periode: {investor_id}")
        seen.add(investor_id)

        holding = holder.get("shareholding") or {}
        previous = holder.get("previous_shareholding") or {}
        change = holder.get("change") or {}

        holder_rows.append(
            {
                "ticker": ticker.upper(),
                "report_date": report_date,
                "investor_id": investor_id,
                "name": str(investor.get("name") or "").strip(),
                "investor_type": _raw(investor.get("investor_type")),
                "classification": _raw(investor.get("investor_classification")),
                "location": _raw(investor.get("location")),
                "nationality": _raw(investor.get("nationality")),
                "domicile": _raw(investor.get("domicile")),
                "pct": _dec(_raw(holding.get("percentage"))),
                "total_shares": _dec(_raw(holding.get("total_shares"))),
                "scrip": _dec(_raw(holding.get("scrip"))),
                "scripless": _dec(_raw(holding.get("scripless"))),
                "previous_total_shares": _dec(_raw(previous.get("total_shares"))),
                "previous_pct": _dec(_raw(previous.get("percentage"))),
                "change_shares": _dec(_raw(change.get("total_shares"))),
                "change_pct": _dec(_raw(change.get("percentage"))),
                "change_scrip": _dec(_raw((change.get("scrip") or {}).get("absolute"))),
                "change_scripless": _dec(_raw((change.get("scripless") or {}).get("absolute"))),
                "source": SOURCE,
            }
        )

    grand_total = data.get("grand_total") or {}
    period = {
        "ticker": ticker.upper(),
        "company_id": company_id,
        "report_date": report_date,
        "report_date_label": label,
        "holder_total_shares": _dec(_raw(grand_total.get("total_shares"))),
        "holder_total_pct": _dec(_raw(grand_total.get("percentage"))),
        "holder_count": len(holder_rows),
        "first_available_date": _date(data.get("first_available_date")),
        "last_available_date": _date(data.get("last_available_date")),
        "source": SOURCE,
        "source_endpoint": ENDPOINT.format(company_id=company_id, report_date=report_date),
    }
    return {"period": period, "holders": holder_rows}


def parse_company_info(payload: dict[str, Any], *, ticker: str) -> dict[str, Any]:
    """Normalize ``GET /emitten/{symbol}/info`` into the company metadata row."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload company info tidak memiliki objek data")

    symbol = str(data.get("symbol") or "").strip().upper()
    if symbol != ticker.upper():
        raise ValueError(f"Symbol company info {symbol!r} tidak cocok dengan {ticker!r}")

    company_id = data.get("id")
    if company_id in (None, ""):
        raise ValueError("Company info tidak memiliki id")
    try:
        company_id = int(company_id)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Company info id tidak valid: {company_id!r}") from exc

    return {
        "ticker": ticker.upper(),
        "company_id": company_id,
        "name": str(data.get("name") or "").strip() or None,
        "exchange": str(data.get("exchange") or "").strip() or None,
        "sector": str(data.get("sector") or "").strip() or None,
        "sub_sector": str(data.get("sub_sector") or "").strip() or None,
        "status": str(data.get("status") or "").strip() or None,
        "country": str(data.get("country") or "").strip() or None,
        "source_updated_at": str(data.get("updated") or "").strip() or None,
        "source": SOURCE,
        "source_endpoint": f"/emitten/{ticker.upper()}/info",
    }


def parse_composition_payload(payload: dict[str, Any], *, ticker: str) -> dict[str, Any]:
    """Normalize the composition endpoint (named holders + category buckets)."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload composition tidak memiliki objek data")

    periods = data.get("periods")
    if not isinstance(periods, list) or not periods:
        raise ValueError("Payload composition tidak memiliki periods")

    parsed_periods: list[dict[str, Any]] = []
    skipped_periods: list[dict[str, Any]] = []
    seen_dates: set[date] = set()
    for period in periods:
        if not isinstance(period, dict):
            raise ValueError("Item periods composition bukan objek")
        report_date = _date(period.get("report_date"))
        if report_date is None:
            raise ValueError(f"Composition period tanpa report_date: {period!r}")
        if report_date in seen_dates:
            raise ValueError(f"Composition period duplikat: {report_date}")
        seen_dates.add(report_date)

        compositions = period.get("compositions")
        if not isinstance(compositions, list):
            raise ValueError(f"Composition {report_date} tidak memiliki compositions")
        items: list[dict[str, Any]] = []
        for position, item in enumerate(compositions):
            if not isinstance(item, dict):
                raise ValueError(f"Composition item {report_date}/{position} bukan objek")
            label = str(item.get("label") or "").strip()
            if not label:
                raise ValueError(f"Composition item {report_date}/{position} tanpa label")
            colors = item.get("colors") or {}
            items.append(
                {
                    "position": position,
                    "label": label,
                    "item_kind": composition_item_kind(label),
                    "shares": _dec(_raw(item.get("shares"))),
                    "pct": _dec(_raw(item.get("percentage"))),
                    "previous_shares": _dec(_raw(item.get("previous_shares"))),
                    "previous_pct": _dec(_raw(item.get("previous_percentage"))),
                    "color_light": colors.get("light") if isinstance(colors, dict) else None,
                    "color_dark": colors.get("dark") if isinstance(colors, dict) else None,
                }
            )

        normalized_period = {
            "ticker": ticker.upper(),
            "report_date": report_date,
            "total_shares": _dec(_raw(period.get("total_shares"))),
            "total_scrip": _dec(_raw(period.get("total_scrip"))),
            "total_scripless": _dec(_raw(period.get("total_scripless"))),
            "scrip_pct": _dec(_raw(period.get("scrip_percentage"))),
            "scripless_pct": _dec(_raw(period.get("scripless_percentage"))),
            "previous_report_date": _date(period.get("previous_report_date")),
            "first_available_date": _date(data.get("first_available_date")),
            "last_available_date": _date(data.get("last_available_date")),
            "source": SOURCE,
            "source_endpoint": f"/insider/shareholding/composition/companies/{ticker.upper()}",
        }
        issue = composition_period_issue(normalized_period, items)
        if issue:
            skipped_periods.append(
                {"report_date": report_date, "reason": issue}
            )
            continue
        parsed_periods.append({"period": normalized_period, "items": items})

    if not parsed_periods:
        reasons = "; ".join(
            f"{item['report_date']}: {item['reason']}" for item in skipped_periods
        )
        raise ValueError(f"Payload composition tidak memiliki periods valid ({reasons})")

    return {
        "ticker": ticker.upper(),
        "first_available_date": _date(data.get("first_available_date")),
        "last_available_date": _date(data.get("last_available_date")),
        "periods": parsed_periods,
        "skipped_periods": skipped_periods,
    }


def parse_chart_payload(
    payload: dict[str, Any], *, ticker: str, value_year: int
) -> dict[str, Any]:
    """Normalize the shareholder chart (Local/Foreign monthly points)."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload chart tidak memiliki objek data")

    legend = data.get("legend")
    if not isinstance(legend, list) or not legend:
        raise ValueError("Payload chart tidak memiliki legend")
    summary = data.get("summary")
    summary_by_date: dict[date, dict[str, Any]] = {}
    if isinstance(summary, list):
        for row in summary:
            if not isinstance(row, dict):
                continue
            point_date = _chart_date(row.get("unix_date"), row.get("date"))
            if point_date:
                summary_by_date[point_date] = row

    points: list[dict[str, Any]] = []
    seen: set[tuple[date, str]] = set()
    for series in legend:
        if not isinstance(series, dict):
            raise ValueError("Chart legend item bukan objek")
        category = str(series.get("item_name") or "").strip()
        if not category:
            raise ValueError("Chart legend item tanpa item_name")
        chart_data = series.get("chart_data")
        if not isinstance(chart_data, list):
            raise ValueError(f"Chart legend {category!r} tidak memiliki chart_data")
        for point in chart_data:
            if not isinstance(point, dict):
                raise ValueError(f"Chart point {category!r} bukan objek")
            point_date = _chart_date(point.get("unix_date"), point.get("date"))
            if point_date is None:
                raise ValueError(f"Chart point {category!r} tanpa tanggal valid")
            key = (point_date, category.upper())
            if key in seen:
                continue
            seen.add(key)
            total = summary_by_date.get(point_date) or {}
            points.append(
                {
                    "point_date": point_date,
                    "label": str(point.get("date") or "").strip() or None,
                    "category": category,
                    "pct": _dec(point.get("value")),
                    "shares": _dec(_raw(point.get("shares"))),
                    "total_shares": _dec(_raw(total.get("shares"))),
                    "total_pct": _dec(_raw(total.get("percentage"))),
                }
            )

    if not points:
        raise ValueError("Payload chart tidak memiliki titik data")

    return {
        "ticker": ticker.upper(),
        "value_year": int(value_year),
        "shareholder_type": "all",
        "last_update": str(data.get("last_update") or "").strip() or None,
        "first_available_date": _month_date(data.get("first_available_date")),
        "last_available_date": _month_date(data.get("last_available_date")),
        "points": points,
    }


def parse_majorholder_payload(payload: dict[str, Any], *, ticker: str) -> dict[str, Any]:
    """Normalize one page of major-holder movements. This is not T5."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload majorholder tidak memiliki objek data")

    movements = data.get("movement")
    if movements is None:
        movements = []
    if not isinstance(movements, list):
        raise ValueError("Payload majorholder movement bukan list")

    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, date]] = set()
    for movement in movements:
        if not isinstance(movement, dict):
            raise ValueError("Majorholder movement bukan objek")
        movement_id = str(movement.get("id") or "").strip()
        if not movement_id:
            raise ValueError("Majorholder movement tanpa id")
        movement_date = label_date(movement.get("date"))
        if movement_date is None:
            raise ValueError(f"Majorholder movement {movement_id} tanpa tanggal valid")
        symbol = str(movement.get("symbol") or "").strip().upper()
        if symbol and symbol != ticker.upper():
            raise ValueError(f"Majorholder symbol {symbol!r} tidak cocok dengan {ticker!r}")
        key = (movement_id, movement_date)
        if key in seen:
            continue
        seen.add(key)

        previous = movement.get("previous") or {}
        current = movement.get("current") or {}
        changes = movement.get("changes") or {}
        broker = movement.get("broker_detail") or {}
        data_source = movement.get("data_source") or {}
        action = str(movement.get("action_type") or "").strip()
        if action.startswith("ACTION_TYPE_"):
            action = action[len("ACTION_TYPE_") :]

        rows.append(
            {
                "ticker": ticker.upper(),
                "movement_id": movement_id,
                "movement_date": movement_date,
                "name": str(movement.get("name") or "").strip(),
                "symbol": symbol or ticker.upper(),
                "previous_shares": _dec(previous.get("value")),
                "previous_pct": _dec(previous.get("percentage")),
                "current_shares": _dec(current.get("value")),
                "current_pct": _dec(current.get("percentage")),
                "change_shares": _dec(changes.get("value")),
                "change_pct": _dec(changes.get("percentage")),
                "action_type": action or None,
                "nationality": str(movement.get("nationality") or "").strip() or None,
                "broker_code": str(broker.get("code") or "").strip() or None,
                "broker_group": str(broker.get("group") or "").strip() or None,
                "price": _dec(_raw_value(movement.get("price"))),
                "value": _dec(_raw_value(movement.get("value"))),
                "is_estimated_price": _bool(movement.get("is_estimated_price")),
                "data_source_label": str(data_source.get("label") or "").strip() or None,
                "data_source_type": str(data_source.get("type") or "").strip() or None,
                "badges": movement.get("badges") if isinstance(movement.get("badges"), list) else [],
            }
        )

    return {
        "ticker": ticker.upper(),
        "is_more": bool(data.get("is_more")),
        "movements": rows,
    }


def parse_ubo_payload(payload: dict[str, Any], *, ticker: str) -> dict[str, Any]:
    """Normalize the UBO endpoint. UBO is not the CT 29-group mapping."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Payload UBO tidak memiliki objek data")

    symbol = str(data.get("company_symbol") or "").strip().upper()
    if symbol and symbol != ticker.upper():
        raise ValueError(f"UBO company_symbol {symbol!r} tidak cocok dengan {ticker!r}")

    to_report_date = _date(data.get("to_report_date"))
    from_report_date = _date(data.get("from_report_date"))
    if from_report_date is None or to_report_date is None:
        raise ValueError("UBO tidak memiliki from_report_date/to_report_date")

    owners = data.get("owners")
    if owners is None:
        owners = []
    if not isinstance(owners, list):
        raise ValueError("UBO owners bukan list")

    owner_rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for owner in owners:
        if not isinstance(owner, dict):
            raise ValueError("UBO owner bukan objek")
        name = str(owner.get("name") or "").strip()
        if not name:
            raise ValueError("UBO owner tanpa name")
        if name in seen:
            raise ValueError(f"UBO owner duplikat: {name}")
        seen.add(name)

        pct = owner.get("ownership_percentage") or {}
        pct_to = (pct.get("to") or {}) if isinstance(pct, dict) else {}
        pct_from = (pct.get("from") or {}) if isinstance(pct, dict) else {}
        subholdings = []
        for sub in owner.get("subholdings") or []:
            if not isinstance(sub, dict):
                continue
            sub_pct = sub.get("ownership_percentage") or {}
            sub_to = (sub_pct.get("to") or {}) if isinstance(sub_pct, dict) else {}
            sub_pct_value = _dec(_raw(sub_to))
            subholdings.append(
                {
                    "name": str(sub.get("name") or "").strip(),
                    "pct_to": float(sub_pct_value) if sub_pct_value is not None else None,
                }
            )

        owner_rows.append(
            {
                "name": name,
                "pct_to": _dec(_raw(pct_to)),
                "pct_from": _dec(_raw(pct_from)),
                "subholdings": subholdings,
            }
        )

    return {
        "ticker": ticker.upper(),
        "from_report_date": from_report_date,
        "to_report_date": to_report_date,
        "owners": owner_rows,
        "source": SOURCE,
        "source_endpoint": f"/insider/shareholding/ubo/companies/{ticker.upper()}",
    }


def load_payload_files(
    directory: str | Path,
    *,
    tickers: Iterable[str] | None = None,
    periods: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Read ``TICKER_YYYY-MM-DD.json`` files and return parsed records."""
    root = Path(directory)
    wanted_tickers = {t.upper() for t in tickers} if tickers else None
    wanted_periods = set(periods) if periods else None
    records: list[dict[str, Any]] = []

    for path in sorted(root.glob("*.json")):
        match = _FILE_RE.match(path.name)
        if not match:
            continue
        ticker = match.group("ticker")
        period_text = match.group("date")
        if wanted_tickers and ticker not in wanted_tickers:
            continue
        if wanted_periods and period_text not in wanted_periods:
            continue
        report_date = date.fromisoformat(period_text)
        payload = json.loads(path.read_text())
        parsed = parse_payload(payload, ticker=ticker, report_date=report_date)
        parsed["fetched_at"] = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        records.append(parsed)

    return records


_LEGAL_PHRASES = (
    re.compile(r"\bB\s+V\b"),
    re.compile(r"\bS\s+A\b"),
)
_LEGAL_TOKENS = frozenset(
    {
        "PT",
        "TBK",
        "PERSERO",
        "PERSEROAN",
        "LTD",
        "LIMITED",
        "PTE",
        "SDN",
        "BHD",
        "LLC",
        "INC",
        "INCORPORATED",
        "CORP",
        "CORPORATION",
        "COMPANY",
        "CO",
        "PLC",
        "AG",
        "NV",
        "BV",
        "SA",
        "IR",
        "DR",
    }
)


def normalize_holder_name(name: str) -> str:
    """Normalize a holder name for CT/Exodus matching.

    Legal forms and titles are removed because the two sources abbreviate them
    differently. Substantive differences (custodian prefixes, short names,
    former names) are handled explicitly in ``ALIAS_SEEDS``.
    """
    text = unicodedata.normalize("NFKD", str(name or ""))
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.upper().replace("&", " AND ")
    text = re.sub(r"[^A-Z0-9]+", " ", text)
    for pattern in _LEGAL_PHRASES:
        text = pattern.sub(" ", text)
    return " ".join(token for token in text.split() if token not in _LEGAL_TOKENS)


# Reviewed name aliases from the Aug/Sep 2026 probe. Keep this list small and
# evidence-based; normalization already removes legal forms and titles.
#
# ``alias_raw -> canonical_raw``. The table stores normalized keys, but raw
# names are kept here so the mapping remains auditable.
ALIAS_SEEDS: tuple[tuple[str, str, float, str], ...] = (
    (
        "SVF GT SUBCO SINGAPORE PTE LTD",
        "SVF GT SUBCO",
        1.0,
        "GOTO: CT legal/country suffix vs Exodus short name; Aug/Sep 7.65 exact.",
    ),
    (
        "UBS AG HONGKONG",
        "UBS AG HONGKONG NON-TREATY OMNIBUS ACCOUNT",
        0.95,
        "GOTO: CT short custodian vs Exodus omnibus account; Aug/Sep 2.68 exact.",
    ),
    (
        "TELEKOMUNIKASI SELULAR TELKOMSEL",
        "TELEKOMUNIKASI SELULAR",
        1.0,
        "GOTO: CT adds the Telkomsel brand; Aug/Sep 1.99 exact.",
    ),
    (
        "CAPRET SG PTE LTD",
        "CAPRET",
        1.0,
        "GOTO: CT legal/country suffix vs Exodus short name; Aug/Sep 1.98 exact.",
    ),
    (
        "ASTRA",
        "ASTRA INTERNATIONAL TBK",
        1.0,
        "ASII/GOTO/HEAL: Exodus short name vs CT legal name; Exodus investor_id 1000000759.",
    ),
    (
        "CITIBANK HONG KONG S A BHINNEKA HOLDINGS 22 LIMITED",
        "BHINNEKA HOLDINGS",
        0.95,
        "GOTO: CT custodian string vs Exodus fund; Aug/Sep 1.43 exact.",
    ),
    (
        "MORGAN STANLEY",
        "MORGAN STANLEY AND CO LLC CLIENT ACCOUNT",
        0.95,
        "GOTO: Exodus investor_id 8832 vs CT client-account name; Sep 1.35 exact.",
    ),
    (
        "CITIBANK NEW YORK S A ORBIS SICAV",
        "ORBIS SICAV",
        0.95,
        "ASII: CT custodian string vs Exodus fund; Aug/Sep exact.",
    ),
    (
        "BOS LTD S A ANBO HOLDINGS LIMITED",
        "ANBO HOLDINGS",
        0.95,
        "BRPT: CT custodian string vs Exodus fund; Aug/Sep 1.31 exact.",
    ),
    (
        "PERUSAHAAN PERSEROAN (PERSERO) PT DANANTARA ASSET MANAGEMENT",
        "DANANTARA ASSET MANAGEMENT",
        1.0,
        "BBRI/BMRI/TLKM: Exodus legal name vs CT short name; exact. "
        "Exodus investor_id differs by company (1000000286/1000004007).",
    ),
    (
        "UNILEVER INDONESIA",
        "UNILEVER INDONESIA HOLDING B V",
        1.0,
        "UNVR: Exodus short name vs CT legal name; Aug/Sep 84.99 exact.",
    ),
    (
        "MEDCO ENERGI",
        "MEDCO ENERGI INTERNASIONAL TBK",
        1.0,
        "AMMN: Exodus short name vs CT legal name; Aug/Sep 20.92 exact.",
    ),
    (
        "SAJIR",
        "SAJIR 9 LLC",
        1.0,
        "AMMN: Exodus short name vs CT 'Sajir 9 LLC'; Aug/Sep 5.10 exact.",
    ),
    (
        "YULISAR K",
        "YULISAR KHIAT",
        1.0,
        "HEAL: former name; Aug 993,800,666 and Sep 994,961,466 match CT/Exodus.",
    ),
    (
        "B P SIMORANGKIR SPOG",
        "BINSAR PARASIAN SIMORANGKIR",
        1.0,
        "HEAL: former/clinical name; 789,863,411 shares match.",
    ),
    (
        "CS SG TRUST ACC CLIENT BINSAR PARASIAN SIMORANGKIR",
        "BINSAR PARASIAN SIMORANGKIR",
        1.0,
        "HEAL: custodian prefix for the same beneficial holder; Sep 5.14 exact.",
    ),
    (
        "MORGAN STANLEY SMITH BARNEY LLC S A MSSB LLC SECURITIES CLEARANCE",
        "MSSB LLC SECURITIES CLEARANCE",
        1.0,
        "SSIA: CT long custodian string vs Exodus short name; Aug/Sep 3.28 exact.",
    ),
    # Full-universe residuals found by one-to-one reconciliation on the
    # Aug/Sep slots. Each pair is the only unmatched row in its slot and has
    # identical percentage and scripless shares, so the mapping is auditable.
    (
        "KAIROS EKSPRES INTERNASIONAL",
        "KAIROS EKSPRES",
        1.0,
        "ABBA: CT full name vs Exodus short name; Aug/Sep 1.33 exact.",
    ),
    (
        "NOBLE INVESTMENT CORPORATION SPC LTD",
        "NOBLE INVESTMENT",
        1.0,
        "ABMM: CT legal suffix vs Exodus short name; Aug/Sep 3.50 exact.",
    ),
    (
        "NT TST CO S A EDGBASTON ASIAN EQUITY JERSEY TRUST",
        "EDGBASTON ASIAN EQUITY (JERSEY) TRUST",
        0.95,
        "ACES: CT custodian prefix vs Exodus fund; Aug/Sep 1.37 exact.",
    ),
    (
        "ZICO TRUST S LTD",
        "ZICO TRUST",
        1.0,
        "AGII: CT legal suffix vs Exodus short name; Aug/Sep 2.99 exact.",
    ),
    (
        "KOREA INVESTMENT AND SEKURITAS INDONESIA",
        "KOREA INVESTMENT AND SEKURITAS INDONESIA - REGISTRAR",
        1.0,
        "AGRS: CT name vs Exodus registrar suffix; Aug/Sep 2.96 exact.",
    ),
    (
        "THE NT TST CO S A CIM INVESTMENT FUND ICAV",
        "CIM INVESTMENT FUND ICAV",
        0.95,
        "AKRA: CT custodian prefix vs Exodus fund; Aug/Sep 1.74 exact.",
    ),
    (
        "GOLDEN ARISTA INTERNATIONAL",
        "GOLDEN ARISTA",
        1.0,
        "ALDO: CT full name vs Exodus short name; Aug/Sep 67.04 exact.",
    ),
    (
        "DANAREKSA A C SPECIAL",
        "SPECIAL",
        0.95,
        "ALTO: CT broker/account prefix vs Exodus short name; Aug/Sep 6.82 exact.",
    ),
    (
        "GRIYA PRIMA AMANDA GPA",
        "GRIYA PRIMA AMANDA",
        1.0,
        "AMAN: CT legal suffix vs Exodus short name; Aug/Sep 81.54 exact.",
    ),
    (
        "KGI SECURITIES SINGAPORE PTE LTD",
        "KGI SECURITIES",
        1.0,
        "AMFG: CT country/legal suffix vs Exodus short name; Aug/Sep 1.90 exact.",
    ),
    (
        "YSW CO LTD",
        "YSW&CO",
        1.0,
        "AMRT: CT legal suffix vs Exodus ampersand form; Aug/Sep 4.14 exact.",
    ),
    (
        "REKSA DANA SUCORINVEST CITRA DANA BERIMBANG",
        "TRADA",
        0.95,
        "ANDI: CT fund name vs Exodus short code; Aug/Sep 1.92 exact.",
    ),
    (
        "DANIEL BUDI SETIAWAN",
        "DANIEL BUDI SETIAWAN, MM.IR",
        1.0,
        "ASDM: CT name vs Exodus title suffix; Aug/Sep 3.00 exact.",
    ),
    (
        "INTI SUKSES INTERNATIONAL",
        "INTI SUKSES",
        1.0,
        "ASHA: CT full name vs Exodus short name; Aug/Sep 11.00 exact.",
    ),
    # --- Full-Universe 1-to-1 Reconciled Aliases (Sep 2026 Audit) ---
    (
        'Abakus Asia Pacific Pte Ltd',
        'ABAKUS',
        1.0,
        'DEFI: CT Abakus Asia Pacific Pte Ltd vs Exodus ABAKUS; Sep 4.92% exact, shares 33,800,000.',
    ),
    (
        'Ade Mariani',
        'ADE MARIANI LEMEWU',
        1.0,
        'POOL: CT Ade Mariani vs Exodus ADE MARIANI LEMEWU; Sep 2.41% exact, shares 56,454,800.',
    ),
    (
        'Ahmad Reza',
        'AHMAD REZA SEPTIAN SE',
        1.0,
        'PPGL: CT Ahmad Reza vs Exodus AHMAD REZA SEPTIAN SE; Sep 1.30% exact, shares 10,000,000.',
    ),
    (
        'Airstar International Limited',
        'AIRSTAR',
        1.0,
        'CASA: CT Airstar International Limited vs Exodus AIRSTAR; Sep 1.64% exact, shares 892,142,500.',
    ),
    (
        'Akhbar Wahyudianto',
        'WAHYUDI',
        1.0,
        'CSMI: CT Akhbar Wahyudianto vs Exodus WAHYUDI; Sep 1.38% exact, shares 11,259,900.',
    ),
    (
        'Akraya International',
        'AKRAYA',
        1.0,
        'ESSA: CT Akraya International vs Exodus AKRAYA; Sep 7.84% exact, shares 1,350,266,700.',
    ),
    (
        'Ananto',
        'BENI PRANANTO',
        1.0,
        'JAST: CT Ananto vs Exodus BENI PRANANTO; Sep 1.21% exact, shares 13,050,600.',
    ),
    (
        'Andrew Seliang',
        'ANDREW',
        1.0,
        'CHEK: CT Andrew Seliang vs Exodus ANDREW; Sep 1.02% exact, shares 42,065,000.',
    ),
    (
        'Andy Tamin',
        'ANDY',
        1.0,
        'RUIS: CT Andy Tamin vs Exodus ANDY; Sep 1.07% exact, shares 8,243,500.',
    ),
    (
        'Aneka Sakti Bakti Asaba',
        'ANEKA SAKTI BAKTI',
        1.0,
        'AXIO: CT Aneka Sakti Bakti Asaba vs Exodus ANEKA SAKTI BAKTI; Sep 4.99% exact, shares 291,510,400.',
    ),
    (
        'Apac Investment 2 Pte Ltd',
        'APAC INVESTMENT',
        1.0,
        'IPAC: CT Apac Investment 2 Pte Ltd vs Exodus APAC INVESTMENT; Sep 90.60% exact, shares 860,562,600.',
    ),
    (
        'Argo Manunggal International',
        'ARGO MANUNGGAL',
        1.0,
        'ASRI: CT Argo Manunggal International vs Exodus ARGO MANUNGGAL; Sep 3.24% exact, shares 635,737,600.',
    ),
    (
        'Asia Agri International Pte Ltd',
        'ASIA AGRI',
        1.0,
        'BEEF: CT Asia Agri International Pte Ltd vs Exodus ASIA AGRI; Sep 70.59% exact, shares 5,732,270,843.',
    ),
    (
        'Asiawide H K Limited',
        'ASIAWIDE',
        1.0,
        'NATO: CT Asiawide H K Limited vs Exodus ASIAWIDE; Sep 4.66% exact, shares 372,857,300.',
    ),
    (
        'Asus International Limited',
        'ASUS',
        1.0,
        'PTSN: CT Asus International Limited vs Exodus ASUS; Sep 4.91% exact, shares 260,977,800.',
    ),
    (
        'Augusta Investments I Pte Ltd Id134190500001',
        'AUGUSTA INVESTMENTS I PTE.LTD. ID',
        1.0,
        'APEX: CT Augusta Investments I Pte Ltd Id134190500001 vs Exodus AUGUSTA INVESTMENTS I PTE.LTD. ID; Sep 6.23% exact, shares 220,767,550.',
    ),
    (
        'Axiata Investments Indonesia Sdn Bhd',
        'AXIATA INVESTMENTS',
        1.0,
        'EXCL: CT Axiata Investments Indonesia Sdn Bhd vs Exodus AXIATA INVESTMENTS; Sep 34.69% exact, shares 6,313,716,868.',
    ),
    (
        'Bakrie Brothers Tbk',
        'BAKRIE & BROTHERS',
        1.0,
        'VKTR: CT Bakrie Brothers Tbk vs Exodus BAKRIE & BROTHERS; Sep 24.40% exact, shares 10,676,843,318.',
    ),
    (
        'Bali Private Villa S Pte Ltd',
        'BALI PRIVATE VILLA',
        1.0,
        'DILD: CT Bali Private Villa S Pte Ltd vs Exodus BALI PRIVATE VILLA; Sep 7.48% exact, shares 775,871,346.',
    ),
    (
        'Bank J Safra Sarasin Ltd Singapore Branch For Clients A C',
        'BANK J.SAFRA SARASIN LTD,SINGAPORE BRANCH FOR CLIENTS',
        1.0,
        'GTBO: CT Bank J Safra Sarasin Ltd Singapore Branch For Clients A C vs Exodus BANK J.SAFRA SARASIN LTD,SINGAPORE BRANCH FOR CLIENTS; Sep 32.78% exact, shares 819,501,800.',
    ),
    (
        'Bank Julius Baer Co Ltd',
        'BANK JULIUS BAER &',
        0.95,
        'BACA: CT Bank Julius Baer Co Ltd vs Exodus BANK JULIUS BAER &; Sep 24.03% exact, shares 4,795,302,489.',
    ),
    (
        'Bank Negara Indonesia',
        'PERUSAHAAN PERSEROAN (PERSERO) BANK NEGARA INDONESIA',
        1.0,
        'BRIS: CT Bank Negara Indonesia vs Exodus PERUSAHAAN PERSEROAN (PERSERO) BANK NEGARA INDONESIA; Sep 23.24% exact, shares 10,720,230,418.',
    ),
    (
        'Bank Smbc Indonesia Tbk Registrar',
        'BANK SMBC INDONESIA',
        1.0,
        'BTPS: CT Bank Smbc Indonesia Tbk Registrar vs Exodus BANK SMBC INDONESIA; Sep 70.00% exact, shares 5,315,553,000.',
    ),
    (
        'Banque Pictet And Cie Sa Arjuna Fund Pte Ltd',
        'BANQUE PICTET AND CIE SA',
        1.0,
        'PRDA: CT Banque Pictet And Cie Sa Arjuna Fund Pte Ltd vs Exodus BANQUE PICTET AND CIE SA; Sep 1.04% exact, shares 9,782,480.',
    ),
    (
        'Batavia Prosperindo Internasional Tbk',
        'BATAVIA PROSPERINDO',
        1.0,
        'BPFI: CT Batavia Prosperindo Internasional Tbk vs Exodus BATAVIA PROSPERINDO; Sep 7.78% exact, shares 208,108,444.',
    ),
    (
        'Bbh Boston S A Kopernik Global All Cap Fund',
        'KOPERNIK GLOBAL ALL-CAP FUND',
        1.0,
        'MNCN: CT Bbh Boston S A Kopernik Global All Cap Fund vs Exodus KOPERNIK GLOBAL ALL-CAP FUND; Sep 2.78% exact, shares 418,517,600.',
    ),
    (
        'Bellegade International Ltd',
        'BELLEGADE',
        1.0,
        'CASA: CT Bellegade International Ltd vs Exodus BELLEGADE; Sep 4.90% exact, shares 2,669,337,000.',
    ),
    (
        'Benny',
        'BENNY TJOKROSAPUTRO',
        1.0,
        'CBMF: CT Benny vs Exodus BENNY TJOKROSAPUTRO; Sep 1.33% exact, shares 25,000,000.',
    ),
    (
        'Bhakti Investama International Ltd',
        'BHAKTI INVESTAMA',
        1.0,
        'BMTR: CT Bhakti Investama International Ltd vs Exodus BHAKTI INVESTAMA; Sep 1.03% exact, shares 170,901,600.',
    ),
    (
        'Bloom International Ltd',
        'BLOOM',
        1.0,
        'UNIT: CT Bloom International Ltd vs Exodus BLOOM; Sep 7.62% exact, shares 5,749,750.',
    ),
    (
        'Bnp Paribas Securities Services Jersey S A Non Tax Treaty Clients Taxable Eur',
        'NON TAX TREATY CLIENTS/TAXABLE',
        0.95,
        'CTBN: CT Bnp Paribas Securities Services Jersey S A Non Tax Treaty Clients Taxable Eur vs Exodus NON TAX TREATY CLIENTS/TAXABLE; Sep 1.22% exact, shares 9,764,800.',
    ),
    (
        'Bongkar Muat Tri Mulia Baruna Perkasa',
        'PERUSAHAAN BONGKAR MUAT TRI MULIA BARUNA PERKASA',
        1.0,
        'SQMI: CT Bongkar Muat Tri Mulia Baruna Perkasa vs Exodus PERUSAHAAN BONGKAR MUAT TRI MULIA BARUNA PERKASA; Sep 1.19% exact, shares 185,000,000.',
    ),
    (
        'Boom Securities H K Limited',
        'BOOM SECURITIES',
        0.95,
        'FUJI: CT Boom Securities H K Limited vs Exodus BOOM SECURITIES; Sep 3.73% exact, shares 48,519,300.',
    ),
    (
        'Bortoli International Ltd',
        'BORTOLI',
        1.0,
        'BANK: CT Bortoli International Ltd vs Exodus BORTOLI; Sep 4.32% exact.',
    ),
    (
        'Bourke International Ltd',
        'BOURKE',
        1.0,
        'BHIT: CT Bourke International Ltd vs Exodus BOURKE; Sep 4.09% exact, shares 3,518,352,440.',
    ),
    (
        'Btel Internasional Singapura',
        'BTEL',
        1.0,
        'BTEL: CT Btel Internasional Singapura vs Exodus BTEL; Sep 26.10% exact, shares 16,143,540,000.',
    ),
    (
        'Budi Mulio Utomo Wm Cl',
        'BUDI MULIO UTOMO',
        1.0,
        'ZINC: CT Budi Mulio Utomo Wm Cl vs Exodus BUDI MULIO UTOMO; Sep 10.15% exact, shares 2,562,000,000.',
    ),
    (
        'Budianto Johannes',
        'JOHANNES',
        1.0,
        'SMKM: CT Budianto Johannes vs Exodus JOHANNES; Sep 1.12% exact, shares 14,000,000.',
    ),
    (
        'Burlingham International Ltd',
        'BURLINGHAM',
        1.0,
        'PBRX: CT Burlingham International Ltd vs Exodus BURLINGHAM; Sep 18.00% exact, shares 3,866,456,000.',
    ),
    (
        'Cai Long',
        'LONG CAI',
        1.0,
        'BOSS: CT Cai Long vs Exodus LONG CAI; Sep 1.45% exact, shares 20,250,000.',
    ),
    (
        'Capital Plan International Limited',
        'CAPITAL PLAN',
        1.0,
        'TAMU: CT Capital Plan International Limited vs Exodus CAPITAL PLAN; Sep 4.68% exact, shares 1,754,100,000.',
    ),
    (
        'Cask Cash Pte Ltd',
        'CASK & CASH',
        1.0,
        'BUVA: CT Cask Cash Pte Ltd vs Exodus CASK & CASH; Sep 1.79% exact, shares 441,319,059.',
    ),
    (
        'Cassell International Pte Ltd',
        'CASSELL',
        1.0,
        'SRIL: CT Cassell International Pte Ltd vs Exodus CASSELL; Sep 3.59% exact, shares 733,734,000.',
    ),
    (
        'Chesney International Pte Ltd',
        'CHESNEY',
        1.0,
        'SRIL: CT Chesney International Pte Ltd vs Exodus CHESNEY; Sep 4.52% exact, shares 925,000,000.',
    ),
    (
        'Ciputra Internasional',
        'CIPUTRA',
        1.0,
        'MTLA: CT Ciputra Internasional vs Exodus CIPUTRA; Sep 2.65% exact, shares 202,634,375.',
    ),
    (
        'Citibank Hong Kong S A Citibank Hk Sa Pbg Clients Hk',
        'CITIBANK HK SA PBG CLIENTS HK',
        0.95,
        'DSSA: CT Citibank Hong Kong S A Citibank Hk Sa Pbg Clients Hk vs Exodus CITIBANK HK SA PBG CLIENTS HK; Sep 2.97% exact, shares 5,725,665,800.',
    ),
    (
        'Citibank N A',
        'CITIBANK',
        0.95,
        'BISI: CT Citibank N A vs Exodus CITIBANK; Sep 4.92% exact, shares 147,500,000.',
    ),
    (
        'Citibank New York S A International Finance Corporation',
        'FINANCE',
        0.95,
        'ASSA: CT Citibank New York S A International Finance Corporation vs Exodus FINANCE; Sep 2.64% exact, shares 97,443,900.',
    ),
    (
        'Citibank New York S A Rainbow Fund Lp',
        'RAINBOW FUND LP',
        0.95,
        'DUCK: CT Citibank New York S A Rainbow Fund Lp vs Exodus RAINBOW FUND LP; Sep 4.88% exact, shares 62,620,000.',
    ),
    (
        'Clsa Global Markets Pte Ltd',
        'CLSA',
        1.0,
        'WBSA: CT Clsa Global Markets Pte Ltd vs Exodus CLSA; Sep 1.37% exact, shares 118,638,900.',
    ),
    (
        'Credit Suisse Sec Europe Limited 94644000',
        'CREDIT SUISSE SEC',
        0.95,
        'LCGP: CT Credit Suisse Sec Europe Limited 94644000 vs Exodus CREDIT SUISSE SEC; Sep 2.31% exact, shares 130,000,000.',
    ),
    (
        'D K Lim Sons Investment Pte Ltd',
        'D.K LIM & SONS INVESTMENT',
        1.0,
        'KICI: CT D K Lim Sons Investment Pte Ltd vs Exodus D.K LIM & SONS INVESTMENT; Sep 31.40% exact.',
    ),
    (
        'Daiwa Capital Markets Singapore Limited Sub A C Meiji Sangyo Company',
        'MEIJI SANGYO COMPANY',
        1.0,
        'BOLT: CT Daiwa Capital Markets Singapore Limited Sub A C Meiji Sangyo Company vs Exodus MEIJI SANGYO COMPANY; Sep 2.30% exact, shares 54,000,000.',
    ),
    (
        'Dani Samsul Ependi',
        'DANI SAMSUL EPENDI SE',
        1.0,
        'KETR: CT Dani Samsul Ependi vs Exodus DANI SAMSUL EPENDI SE; Sep 1.70% exact, shares 48,301,257.',
    ),
    (
        'Darmayanti Siswoyo',
        'YANTI',
        1.0,
        'JECX: CT Darmayanti Siswoyo vs Exodus YANTI; Sep 1.16% exact, shares 37,750,000.',
    ),
    (
        'Dbs Bank Ltd S A Pemberton Asian Opportunities Fund',
        'PEMBERTON ASIAN OPPORTUNITIES FUND',
        0.95,
        'ARNA: CT Dbs Bank Ltd S A Pemberton Asian Opportunities Fund vs Exodus PEMBERTON ASIAN OPPORTUNITIES FUND; Sep 2.59% exact, shares 189,941,200.',
    ),
    (
        'Denzin International Limited',
        'DENZIN',
        1.0,
        'RICY: CT Denzin International Limited vs Exodus DENZIN; Sep 13.10% exact.',
    ),
    (
        'Diana Dewi Se',
        'HJ. DIANA DEWI, SE',
        1.0,
        'BEEF: CT Diana Dewi Se vs Exodus HJ. DIANA DEWI, SE; Sep 2.56% exact, shares 207,880,691.',
    ),
    (
        'Digital Edge Hong Kong Limited',
        'DIGITAL EDGE',
        1.0,
        'EDGE: CT Digital Edge Hong Kong Limited vs Exodus DIGITAL EDGE; Sep 59.47% exact, shares 1,201,448,300.',
    ),
    (
        'Drs Hermawan Budi Santoso',
        'HERMAWAN BUDI SANTOSO',
        1.0,
        'HOME: CT Drs Hermawan Budi Santoso vs Exodus HERMAWAN BUDI SANTOSO; Sep 1.01% exact, shares 225,000,000.',
    ),
    (
        'Drs Johnny',
        'JOHNNY',
        1.0,
        'MCOR: CT Drs Johnny vs Exodus JOHNNY; Sep 6.94% exact, shares 2,509,223,853.',
    ),
    (
        'Drs Masrizal A S',
        'MASRIZAL.A.S',
        1.0,
        'PEHA: CT Drs Masrizal A S vs Exodus MASRIZAL.A.S; Sep 10.56% exact, shares 88,697,950.',
    ),
    (
        'E R I S',
        'MERISA DARWIS',
        1.0,
        'ASPI: CT E R I S vs Exodus MERISA DARWIS; Sep 3.22% exact, shares 22,000,000.',
    ),
    (
        'Elidawati',
        'HJ ELIDAWATI',
        1.0,
        'ZATA: CT Elidawati vs Exodus HJ ELIDAWATI; Sep 4.59% exact, shares 390,000,000.',
    ),
    (
        'Empu Sahid International',
        'EMPU SAHID',
        1.0,
        'SHID: CT Empu Sahid International vs Exodus EMPU SAHID; Sep 78.97% exact, shares 868,951,142.',
    ),
    (
        'Equity Global International Limited',
        'EQUITY GLOBAL',
        1.0,
        'BGTG: CT Equity Global International Limited vs Exodus EQUITY GLOBAL; Sep 23.93% exact, shares 5,736,363,400.',
    ),
    (
        'Eralink International',
        'ERALINK',
        1.0,
        'ERAA: CT Eralink International vs Exodus ERALINK; Sep 55.17% exact, shares 2,605,311,200.',
    ),
    (
        'Escomindo Pte Ltd Cpf031149811431',
        'ESCOMINDO PTE.LTD - CPF',
        1.0,
        'TRIO: CT Escomindo Pte Ltd Cpf031149811431 vs Exodus ESCOMINDO PTE.LTD - CPF; Sep 1.41% exact, shares 367,529,716.',
    ),
    (
        'Fangionoperkasa Sejati',
        'FANGIONO PERKASA SEJATI',
        1.0,
        'FAPA: CT Fangionoperkasa Sejati vs Exodus FANGIONO PERKASA SEJATI; Sep 6.98% exact, shares 253,325,670.',
    ),
    (
        'Federal International 2000 Ltd',
        'FEDERAL INVESTMENT HOLDING',
        1.0,
        'SKRN: CT Federal International 2000 Ltd vs Exodus FEDERAL INVESTMENT HOLDING; Sep 5.45% exact, shares 408,813,499.',
    ),
    (
        'Fitzgerald Wilkinson Investments Ltd',
        'FITZGERALD & WILKINSON INVESTMENTS',
        1.0,
        'DSSA: CT Fitzgerald Wilkinson Investments Ltd vs Exodus FITZGERALD & WILKINSON INVESTMENTS; Sep 3.45% exact, shares 6,638,433,650.',
    ),
    (
        'Fraburg Pty Limited',
        'FRABURG',
        1.0,
        'SOHO: CT Fraburg Pty Limited vs Exodus FRABURG; Sep 9.24% exact, shares 1,173,205,040.',
    ),
    (
        'Francis Street Pty Ltd',
        'FRANCIS STREET',
        1.0,
        'ICON: CT Francis Street Pty Ltd vs Exodus FRANCIS STREET; Sep 1.51% exact.',
    ),
    (
        'Ga Robusta F B Company Pte Ltd',
        'GA ROBUSTA F&B COMPANY',
        1.0,
        'MAPB: CT Ga Robusta F B Company Pte Ltd vs Exodus GA ROBUSTA F&B COMPANY; Sep 20.14% exact, shares 480,834,533.',
    ),
    (
        'Gho Tie Teng Mr',
        'GHO TIE TENG',
        1.0,
        'MTSM: CT Gho Tie Teng Mr vs Exodus GHO TIE TENG; Sep 1.42% exact.',
    ),
    (
        'Glas Trust S Ltd',
        'GLAS TRUST',
        1.0,
        'BRMS: CT Glas Trust S Ltd vs Exodus GLAS TRUST; Sep 7.61% exact, shares 10,784,607,811.',
    ),
    (
        'Golden Energy And Resources Limited 2',
        'GOLDEN ENERGY AND RESOURCES',
        1.0,
        'GEMS: CT Golden Energy And Resources Limited 2 vs Exodus GOLDEN ENERGY AND RESOURCES; Sep 6.99% exact, shares 411,192,353.',
    ),
    (
        'Goldman Sachs International',
        'GOLDMAN SACHS',
        1.0,
        'SUGI: CT Goldman Sachs International vs Exodus GOLDMAN SACHS; Sep 1.44% exact, shares 357,868,850.',
    ),
    (
        'Goodridge International Ltd',
        'GOODRIDGE',
        1.0,
        'SMRA: CT Goodridge International Ltd vs Exodus GOODRIDGE; Sep 3.28% exact.',
    ),
    (
        'Goodstar H K Limited',
        'GOODSTAR',
        1.0,
        'BANK: CT Goodstar H K Limited vs Exodus GOODSTAR; Sep 1.23% exact, shares 183,487,414.',
    ),
    (
        'Grand Legacy International Limited',
        'GRAND LEGACY',
        1.0,
        'FAPA: CT Grand Legacy International Limited vs Exodus GRAND LEGACY; Sep 2.03% exact, shares 73,501,900.',
    ),
    (
        'Gsco LLC S A Eschaton Opportunities Fund Ii Lp',
        'ESCHATON OPPORTUNITIES FUND II LP',
        1.0,
        'BFIN: CT Gsco LLC S A Eschaton Opportunities Fund Ii Lp vs Exodus ESCHATON OPPORTUNITIES FUND II LP; Sep 1.73% exact, shares 259,628,048.',
    ),
    (
        'Gsco LLC S A Truffle Hound Global Value LLC',
        'TRUFFLE HOUND GLOBAL VALUE',
        1.0,
        'MSTI: CT Gsco LLC S A Truffle Hound Global Value LLC vs Exodus TRUFFLE HOUND GLOBAL VALUE; Sep 1.59% exact, shares 50,000,000.',
    ),
    (
        'Gsi S A Capitalight Investments Pte Ltd',
        'CAPITALIGHT INVESTMENTS',
        1.0,
        'TRST: CT Gsi S A Capitalight Investments Pte Ltd vs Exodus CAPITALIGHT INVESTMENTS; Sep 3.56% exact, shares 100,000,000.',
    ),
    (
        'Guardian Management Investment Services Pte Ltd',
        'GUARDIAN MANAGEMENT & INVESTMENT SERVICES',
        1.0,
        'SMRA: CT Guardian Management Investment Services Pte Ltd vs Exodus GUARDIAN MANAGEMENT & INVESTMENT SERVICES; Sep 2.92% exact, shares 481,363,146.',
    ),
    (
        'H Purnomo Prawiro',
        'PURNOMO PRAWIRO',
        1.0,
        'BIRD: CT H Purnomo Prawiro vs Exodus PURNOMO PRAWIRO; Sep 14.18% exact, shares 115,734,300.',
    ),
    (
        'H Singgih Januratmoko S K H',
        'SINGGIH JANURATMOKO',
        1.0,
        'AYAM: CT H Singgih Januratmoko S K H vs Exodus SINGGIH JANURATMOKO; Sep 76.55% exact, shares 3,061,926,000.',
    ),
    (
        'Dr Hadisudjono S Sp M',
        'SUDJONO',
        1.0,
        'JECX: CT Dr Hadisudjono S Sp M vs Exodus SUDJONO; Sep 1.61% exact, shares 52,450,000.',
    ),
    (
        'Halim Mitradana Internasional',
        'HALIM MITRADANA',
        1.0,
        'LRNA: CT Halim Mitradana Internasional vs Exodus HALIM MITRADANA; Sep 3.61% exact, shares 12,619,800.',
    ),
    (
        'Harvest Capital International',
        'HARVEST CAPITAL',
        1.0,
        'DIGI: CT Harvest Capital International vs Exodus HARVEST CAPITAL; Sep 35.99% exact, shares 584,817,200.',
    ),
    (
        'Haryanto',
        'CORNELIS ANDRIE HARYANTO',
        1.0,
        'BCIP: CT Haryanto vs Exodus CORNELIS ANDRIE HARYANTO; Sep 1.07% exact, shares 15,315,000.',
    ),
    (
        'Hasnur Jaya International',
        'HASNUR JAYA',
        1.0,
        'HAIS: CT Hasnur Jaya International vs Exodus HASNUR JAYA; Sep 1.39% exact, shares 36,500,000.',
    ),
    (
        'Hendra Adi Jayanto',
        'HENDRA',
        1.0,
        'SMKM: CT Hendra Adi Jayanto vs Exodus HENDRA; Sep 1.40% exact, shares 17,577,700.',
    ),
    (
        'Hendrik',
        'HENDRI',
        1.0,
        'BCIP: CT Hendrik vs Exodus HENDRI; Sep 3.78% exact, shares 54,012,600.',
    ),
    (
        'Hendy Fu',
        'ENDY',
        1.0,
        'EMMI: CT Hendy Fu vs Exodus ENDY; Sep 3.84% exact, shares 67,004,200.',
    ),
    (
        'Hengtong Optic Electric International Co Limited',
        'HENGTONG OPTIC ELECTRIC',
        1.0,
        'VOKS: CT Hengtong Optic Electric International Co Limited vs Exodus HENGTONG OPTIC ELECTRIC; Sep 54.67% exact, shares 2,271,920,320.',
    ),
    (
        'Heni Hanifah',
        'HANIF',
        1.0,
        'SMKM: CT Heni Hanifah vs Exodus HANIF; Sep 1.09% exact, shares 13,610,000.',
    ),
    (
        'Herman Oei',
        'ERMAN',
        1.0,
        'PPGL: CT Herman Oei vs Exodus ERMAN; Sep 3.24% exact, shares 25,000,000.',
    ),
    (
        'Hetty Soetikno',
        'DRA HETTY SOETIKNO',
        1.0,
        'MDLA: CT Hetty Soetikno vs Exodus DRA HETTY SOETIKNO; Sep 20.98% exact, shares 2,940,000,000.',
    ),
    (
        'Hongkong Brunp Catl Co Limited',
        'HONGKONG BRUNP & CATL',
        1.0,
        'MDKA: CT Hongkong Brunp Catl Co Limited vs Exodus HONGKONG BRUNP & CATL; Sep 4.93% exact, shares 1,205,542,539.',
    ),
    (
        'Hormel Foods International Corporation',
        'HORMEL FOODS',
        1.0,
        'GOOD: CT Hormel Foods International Corporation vs Exodus HORMEL FOODS; Sep 30.17% exact, shares 11,133,317,364.',
    ),
    (
        'Hsf S Pte Ltd',
        'HSF',
        1.0,
        'KMTR: CT Hsf S Pte Ltd vs Exodus HSF; Sep 62.50% exact, shares 5,134,603,987.',
    ),
    (
        'Huayong International Hong Kong Limited',
        'HUAYONG',
        1.0,
        'MBMA: CT Huayong International Hong Kong Limited vs Exodus HUAYONG; Sep 7.55% exact.',
    ),
    (
        'Humpuss Maritim Internasional',
        'HUMPUSS MARITIM',
        1.0,
        'GTSI: CT Humpuss Maritim Internasional vs Exodus HUMPUSS MARITIM; Sep 84.80% exact, shares 13,414,263,079.',
    ),
    (
        'Indomobil Sukses Internasional Tbk',
        'INDOMOBIL SUKSES',
        1.0,
        'IMJS: CT Indomobil Sukses Internasional Tbk vs Exodus INDOMOBIL SUKSES; Sep 91.97% exact, shares 9,978,217,076.',
    ),
    (
        'Indoritel Makmur Internasional Tbk',
        'INDORITEL MAKMUR',
        1.0,
        'FAST: CT Indoritel Makmur Internasional Tbk vs Exodus INDORITEL MAKMUR; Sep 37.51% exact, shares 1,696,782,159.',
    ),
    (
        'Ing Bank Nv Sg Branch S A Powerside Investments Limited',
        'POWERSIDE INVESTMENTS',
        1.0,
        'INTP: CT Ing Bank Nv Sg Branch S A Powerside Investments Limited vs Exodus POWERSIDE INVESTMENTS; Sep 2.29% exact, shares 78,635,898.',
    ),
    (
        'Intan Investama Internasional',
        'INTAN INVESTAMA',
        1.0,
        'TRIN: CT Intan Investama Internasional vs Exodus INTAN INVESTAMA; Sep 26.84% exact, shares 1,221,574,500.',
    ),
    (
        'International Sawo Resources',
        'SAWO RESOURCES',
        1.0,
        'MKAP: CT International Sawo Resources vs Exodus SAWO RESOURCES; Sep 76.00% exact, shares 2,470,000,000.',
    ),
    (
        'Interra Resources Indonesia Investment',
        'INTERRA RESOURCES',
        1.0,
        'MUTU: CT Interra Resources Indonesia Investment vs Exodus INTERRA RESOURCES; Sep 2.37% exact, shares 81,958,800.',
    ),
    (
        'Intidana Wijaya',
        'DANA WIJAYA',
        1.0,
        'BIPP: CT Intidana Wijaya vs Exodus DANA WIJAYA; Sep 1.66% exact, shares 83,403,000.',
    ),
    (
        'Invesco Gold Special Minerals Fund',
        'ALMI',
        1.0,
        'ANTM: CT Invesco Gold Special Minerals Fund vs Exodus ALMI; Sep 1.08% exact, shares 260,327,300.',
    ),
    (
        'Investasi Bersama Mandiri',
        'MANDIRI INVESTASI BERSAMA',
        1.0,
        'BSBK: CT Investasi Bersama Mandiri vs Exodus MANDIRI INVESTASI BERSAMA; Sep 1.01% exact, shares 252,639,600.',
    ),
    (
        'Irmayanti Mine',
        'YANTI',
        1.0,
        'HBAT: CT Irmayanti Mine vs Exodus YANTI; Sep 1.56% exact, shares 16,237,500.',
    ),
    (
        'Johnny Hendrawan',
        'JOHNNY',
        1.0,
        'VIVA: CT Johnny Hendrawan vs Exodus JOHNNY; Sep 1.11% exact, shares 183,560,000.',
    ),
    (
        'Jpmcb Na Re Ora Pro Nobis International Corp',
        'JPMCB NA RE-ORA PRO NOBIS',
        0.95,
        'SKYB: CT Jpmcb Na Re Ora Pro Nobis International Corp vs Exodus JPMCB NA RE-ORA PRO NOBIS; Sep 18.37% exact, shares 107,444,000.',
    ),
    (
        'Kaelesha Afiati',
        'HJ KAELESHA AFIATI',
        1.0,
        'EAST: CT Kaelesha Afiati vs Exodus HJ KAELESHA AFIATI; Sep 4.12% exact, shares 170,000,000.',
    ),
    (
        'Karyawan Pemegang Saham Pembangunan Kkpspp',
        'KARYAWAN PEMEGANG SAHAM PT.PEMBANGUNAN',
        1.0,
        'PPRE: CT Karyawan Pemegang Saham Pembangunan Kkpspp vs Exodus KARYAWAN PEMEGANG SAHAM PT.PEMBANGUNAN; Sep 4.38% exact, shares 448,037,624.',
    ),
    (
        'Kioe Nata Wm Client',
        'KIOE NATA',
        1.0,
        'ZINC: CT Kioe Nata Wm Client vs Exodus KIOE NATA; Sep 12.33% exact, shares 3,113,992,000.',
    ),
    (
        'Koperasi Gapura Sejahtera Mandiri',
        'GAPURA SEJAHTERA MANDIRI',
        1.0,
        'GPRA: CT Koperasi Gapura Sejahtera Mandiri vs Exodus GAPURA SEJAHTERA MANDIRI; Sep 1.11% exact, shares 47,377,300.',
    ),
    (
        'Koperasi Karya Mitra Satya',
        'KARYA MITRA SATYA',
        1.0,
        'WEGE: CT Koperasi Karya Mitra Satya vs Exodus KARYA MITRA SATYA; Sep 3.29% exact, shares 315,271,500.',
    ),
    (
        'Koperasi Karyawan Smart Kantor Pusat Jakarta',
        'KARYAWAN SMART KANTOR PUSAT JAKARTA',
        1.0,
        'SMAR: CT Koperasi Karyawan Smart Kantor Pusat Jakarta vs Exodus KARYAWAN SMART KANTOR PUSAT JAKARTA; Sep 4.82% exact, shares 138,309,100.',
    ),
    (
        'Koperasi Konsumen Asuransi Ramayana',
        'KONSUMEN PT ASURANSI RAMAYANA',
        1.0,
        'ASRM: CT Koperasi Konsumen Asuransi Ramayana vs Exodus KONSUMEN PT ASURANSI RAMAYANA; Sep 1.60% exact, shares 20,447,956.',
    ),
    (
        'Koperasi Konsumen Karyawan Berkah Abadi',
        'KONSUMEN KARYAWAN BERKAH ABADI',
        1.0,
        'WMPP: CT Koperasi Konsumen Karyawan Berkah Abadi vs Exodus KONSUMEN KARYAWAN BERKAH ABADI; Sep 3.34% exact, shares 982,101,600.',
    ),
    (
        'Koperasi Konsumen Karyawan Mandiri Widodo Makmur',
        'KONSUMEN KARYAWAN MANDIRI WIDODO MAKMUR',
        1.0,
        'WMPP: CT Koperasi Konsumen Karyawan Mandiri Widodo Makmur vs Exodus KONSUMEN KARYAWAN MANDIRI WIDODO MAKMUR; Sep 1.04% exact, shares 306,229,400.',
    ),
    (
        'Koperasi Pegawai Indosat Tbk Kopindosat',
        'PEGAWAI PT INDOSAT',
        1.0,
        'PADA: CT Koperasi Pegawai Indosat Tbk Kopindosat vs Exodus PEGAWAI PT INDOSAT; Sep 17.86% exact, shares 562,545,000.',
    ),
    (
        'Koperasi Purna Bakti Energi',
        'PURNA BAKTI ENERGI',
        1.0,
        'BUKK: CT Koperasi Purna Bakti Energi vs Exodus PURNA BAKTI ENERGI; Sep 4.43% exact, shares 116,896,974.',
    ),
    (
        'Koperasi Simpan Pinjam Jasa',
        'SIMPAN PINJAM JASA',
        1.0,
        'JMAS: CT Koperasi Simpan Pinjam Jasa vs Exodus SIMPAN PINJAM JASA; Sep 57.95% exact, shares 579,500,000.',
    ),
    (
        'Koperasi Simpan Pinjam Nusantara Sejahtera Mandiri',
        'SIMPAN PINJAM NUSANTARA SEJAHTERA MANDIRI',
        1.0,
        'YULE: CT Koperasi Simpan Pinjam Nusantara Sejahtera Mandiri vs Exodus SIMPAN PINJAM NUSANTARA SEJAHTERA MANDIRI; Sep 4.26% exact, shares 76,031,706.',
    ),
    (
        'Kresna Asset Management S A Kresna Usaha Kreatif',
        'KRESNA USAHA KREATIF',
        1.0,
        'MCAS: CT Kresna Asset Management S A Kresna Usaha Kreatif vs Exodus KRESNA USAHA KREATIF; Sep 3.65% exact, shares 31,702,400.',
    ),
    (
        'Kresna Asset Management S A M Cash Integrasi Tbk',
        'M CASH INTEGRASI',
        1.0,
        'NFCX: CT Kresna Asset Management S A M Cash Integrasi Tbk vs Exodus M CASH INTEGRASI; Sep 51.29% exact, shares 341,953,100.',
    ),
    (
        'Lc Investments Singapore Pte Ltd',
        'LC INVESTMENTS',
        1.0,
        'LION: CT Lc Investments Singapore Pte Ltd vs Exodus LC INVESTMENTS; Sep 4.71% exact.',
    ),
    (
        'Legacy Times International Limited',
        'LEGACY TIMES',
        1.0,
        'BNBR: CT Legacy Times International Limited vs Exodus LEGACY TIMES; Sep 3.04% exact.',
    ),
    (
        'Liliana Setyadharma Gunawan',
        'LILIANA S GUNAWAN',
        1.0,
        'MPMX: CT Liliana Setyadharma Gunawan vs Exodus LILIANA S GUNAWAN; Sep 1.20% exact, shares 52,678,000.',
    ),
    (
        'Lion Trust Singapore Limited',
        'LION TRUST',
        1.0,
        'WBSA: CT Lion Trust Singapore Limited vs Exodus LION TRUST; Sep 3.42% exact, shares 296,905,800.',
    ),
    (
        'Lo Hendrawan Wijaya',
        'HENDRA',
        1.0,
        'ELTY: CT Lo Hendrawan Wijaya vs Exodus HENDRA; Sep 1.00% exact, shares 435,309,700.',
    ),
    (
        'Lotte Chemical Titan International Sdn Bhd',
        'LOTTE CHEMICAL TITAN',
        1.0,
        'FPNI: CT Lotte Chemical Titan International Sdn Bhd vs Exodus LOTTE CHEMICAL TITAN; Sep 92.50% exact, shares 116,622,055.',
    ),
    (
        'Lucas',
        'LUCAS SH CN',
        1.0,
        'ARTA: CT Lucas vs Exodus LUCAS SH CN; Sep 82.13% exact, shares 366,858,600.',
    ),
    (
        'Lx_international Singapore Pte Ltd',
        'LX_INTERNATIONAL',
        1.0,
        'KKGI: CT Lx_international Singapore Pte Ltd vs Exodus LX_INTERNATIONAL; Sep 5.21% exact, shares 260,372,700.',
    ),
    (
        'Mach Energy Hongkong Limited',
        'MACH ENERGY',
        1.0,
        'BUMI: CT Mach Energy Hongkong Limited vs Exodus MACH ENERGY; Sep 45.78% exact, shares 170,000,000,000.',
    ),
    (
        'Margaretha Undarsa',
        'DRA MARGARETHA UNDARSA',
        1.0,
        'FOOD: CT Margaretha Undarsa vs Exodus DRA MARGARETHA UNDARSA; Sep 1.95% exact, shares 12,643,900.',
    ),
    (
        'Mdih Singapore Pte Ltd',
        'MDIH',
        1.0,
        'MDIY: CT Mdih Singapore Pte Ltd vs Exodus MDIH; Sep 35.58% exact, shares 8,963,736,100.',
    ),
    (
        'Megawati Taufiq',
        'HJ MEGAWATI TAUFIQ',
        1.0,
        'BKSL: CT Megawati Taufiq vs Exodus HJ MEGAWATI TAUFIQ; Sep 1.09% exact, shares 1,829,400,000.',
    ),
    (
        'Meka Epta International',
        'MEKA EPTA',
        1.0,
        'IBOS: CT Meka Epta International vs Exodus MEKA EPTA; Sep 2.80% exact, shares 226,000,000.',
    ),
    (
        'Merah Putih International Limited',
        'MERAH PUTIH',
        1.0,
        'CMNP: CT Merah Putih International Limited vs Exodus MERAH PUTIH; Sep 4.96% exact, shares 331,989,901.',
    ),
    (
        'Meridian Pacific International Pte Ltd',
        'MERIDIAN-PACIFIC',
        1.0,
        'CTTH: CT Meridian Pacific International Pte Ltd vs Exodus MERIDIAN-PACIFIC; Sep 5.51% exact.',
    ),
    (
        'Metropolitan Persada Internasional',
        'METROPOLITAN PERSADA',
        1.0,
        'MTLA: CT Metropolitan Persada Internasional vs Exodus METROPOLITAN PERSADA; Sep 37.45% exact, shares 62,500,000.',
    ),
    (
        'Mineral Industri Indonesia',
        'PERUSAHAAN PERSEROAN (PERSERO) PT MINERAL INDUSTRI INDONESIA',
        1.0,
        'ANTM: CT Mineral Industri Indonesia vs Exodus PERUSAHAAN PERSEROAN (PERSERO) PT MINERAL INDUSTRI INDONESIA; Sep 65.00% exact.',
    ),
    (
        'Miss Paporn Mahattanobol',
        'PAPORN MAHATTANOBOL',
        1.0,
        'BOBA: CT Miss Paporn Mahattanobol vs Exodus PAPORN MAHATTANOBOL; Sep 4.39% exact, shares 50,775,000.',
    ),
    (
        'Mtrustee Berhad',
        'MTRUSTEE',
        1.0,
        'HYGN: CT Mtrustee Berhad vs Exodus MTRUSTEE; Sep 1.13% exact, shares 28,500,000.',
    ),
    (
        'Muhamad',
        'MUHAMAD LUTFI',
        1.0,
        'NANO: CT Muhamad vs Exodus MUHAMAD LUTFI; Sep 1.04% exact, shares 44,501,000.',
    ),
    (
        'Muhammad Sulthan Alhakim',
        'MUHAMMAD SULTHAN AL HAKIM',
        1.0,
        'BIKE: CT Muhammad Sulthan Alhakim vs Exodus MUHAMMAD SULTHAN AL HAKIM; Sep 2.70% exact, shares 34,935,743.',
    ),
    (
        'New Ferra International Limited',
        'NEW FERRA',
        1.0,
        'INPC: CT New Ferra International Limited vs Exodus NEW FERRA; Sep 1.01% exact.',
    ),
    (
        'Niramas Utama International',
        'NIRAMAS UTAMA',
        1.0,
        'JELI: CT Niramas Utama International vs Exodus NIRAMAS UTAMA; Sep 78.83% exact.',
    ),
    (
        'Noble Ox International Ltd',
        'NOBLE OX',
        1.0,
        'IPOL: CT Noble Ox International Ltd vs Exodus NOBLE OX; Sep 23.15% exact.',
    ),
    (
        'Nomura Singapore Limited S A Metal One Corporation',
        'METAL ONE',
        1.0,
        'NIKL: CT Nomura Singapore Limited S A Metal One Corporation vs Exodus METAL ONE; Sep 5.00% exact, shares 126,167,500.',
    ),
    (
        'Nusa Perkasa International',
        'NUSA PERKASA',
        1.0,
        'RELF: CT Nusa Perkasa International vs Exodus NUSA PERKASA; Sep 10.53% exact, shares 603,360,000.',
    ),
    (
        'Nusantara Infrastructure Tbk Cpd010982852331',
        'NUSANTARA INFRASTRUCTURE TBK - CPD',
        1.0,
        'META: CT Nusantara Infrastructure Tbk Cpd010982852331 vs Exodus NUSANTARA INFRASTRUCTURE TBK - CPD; Sep 2.18% exact, shares 385,455,000.',
    ),
    (
        'Ocp Asia Fund Iv Sf 1 Pte Limited',
        'OCP ASIA FUND IV',
        1.0,
        'LEAD: CT Ocp Asia Fund Iv Sf 1 Pte Limited vs Exodus OCP ASIA FUND IV; Sep 2.59% exact, shares 150,295,500.',
    ),
    (
        'Ocp Asia Fund V Sf 1 Pte Limited',
        'OCP ASIA FUND V',
        1.0,
        'LEAD: CT Ocp Asia Fund V Sf 1 Pte Limited vs Exodus OCP ASIA FUND V; Sep 4.39% exact, shares 254,704,500.',
    ),
    (
        'Osville Energy Corporation S Pte Ltd',
        'OSVILLE ENERGY',
        1.0,
        'ETWA: CT Osville Energy Corporation S Pte Ltd vs Exodus OSVILLE ENERGY; Sep 1.32% exact, shares 61,500,000.',
    ),
    (
        'Panin Bank Tbk',
        'DANA PENSIUN KARYAWAN PANIN BANK',
        1.0,
        'CFIN: CT Panin Bank Tbk vs Exodus DANA PENSIUN KARYAWAN PANIN BANK; Sep 51.49% exact, shares 2,051,421,264.',
    ),
    (
        'Pasar Dana Pinjaman',
        'PASAR DANA',
        1.0,
        'BSIM: CT Pasar Dana Pinjaman vs Exodus PASAR DANA; Sep 3.58% exact, shares 704,894,412.',
    ),
    (
        'Pemenang Nusantara Internasional',
        'PEMENANG NUSANTARA',
        1.0,
        'WINR: CT Pemenang Nusantara Internasional vs Exodus PEMENANG NUSANTARA; Sep 46.11% exact, shares 2,414,104,100.',
    ),
    (
        'Pengelola Aset',
        'PERUSAHAAN PENGELOLA ASET',
        1.0,
        'ISAT: CT Pengelola Aset vs Exodus PERUSAHAAN PENGELOLA ASET; Sep 9.63% exact, shares 3,106,499,996.',
    ),
    (
        'Permata Buana International',
        'PERMATA BUANA',
        1.0,
        'DGIK: CT Permata Buana International vs Exodus PERMATA BUANA; Sep 1.35% exact.',
    ),
    (
        'Petroliam Nasional Berhad Petronas',
        'PETROLIAM NASIONAL',
        1.0,
        'PGAS: CT Petroliam Nasional Berhad Petronas vs Exodus PETROLIAM NASIONAL; Sep 1.27% exact, shares 307,260,500.',
    ),
    (
        'Pharmaniaga International Corporation Sdn Bhd',
        'PHARMANIAGA',
        1.0,
        'SDPC: CT Pharmaniaga International Corporation Sdn Bhd vs Exodus PHARMANIAGA; Sep 73.43% exact, shares 935,541,534.',
    ),
    (
        'Pheim Asset Management Sdn Bhd 269564 A',
        'PHEIM ASSET MANAGEMENT',
        1.0,
        'WIRG: CT Pheim Asset Management Sdn Bhd 269564 A vs Exodus PHEIM ASSET MANAGEMENT; Sep 1.00% exact, shares 119,700,700.',
    ),
    (
        'Philip Surya Djusman',
        'USMAN',
        1.0,
        'PPGL: CT Philip Surya Djusman vs Exodus USMAN; Sep 3.24% exact, shares 25,000,000.',
    ),
    (
        'Phillip Securities Hong Kong Limited',
        'PHILLIP SECURITIES',
        1.0,
        'NICK: CT Phillip Securities Hong Kong Limited vs Exodus PHILLIP SECURITIES; Sep 4.35% exact, shares 28,299,400.',
    ),
    (
        'Port Fraser International Ltd',
        'PORT FRASER',
        1.0,
        'BNBR: CT Port Fraser International Ltd vs Exodus PORT FRASER; Sep 9.43% exact, shares 24,835,389,857.',
    ),
    (
        'Prime Hill Fund',
        'ZHAOCAI VCC - PRIME HILL FUND',
        1.0,
        'BREN: CT Prime Hill Fund vs Exodus ZHAOCAI VCC - PRIME HILL FUND; Sep 2.83% exact, shares 3,787,466,067.',
    ),
    (
        'Prodana Indo Investa',
        'RODA',
        1.0,
        'POOL: CT Prodana Indo Investa vs Exodus RODA; Sep 4.34% exact, shares 101,553,900.',
    ),
    (
        'R Djulianto Handayani',
        'HANDAYANI',
        1.0,
        'MAXI: CT R Djulianto Handayani vs Exodus HANDAYANI; Sep 1.56% exact, shares 150,000,000.',
    ),
    (
        'R7 Rigel 1 Pte Ltd',
        'R7 RIGEL',
        1.0,
        'SBAT: CT R7 Rigel 1 Pte Ltd vs Exodus R7 RIGEL; Sep 1.18% exact, shares 55,982,200.',
    ),
    (
        'Raiffeisen Bank International Ag Singapore Branch S A Best Quality Global Limited',
        'BEST QUALITY GLOBAL',
        1.0,
        'BTEL: CT Raiffeisen Bank International Ag Singapore Branch S A Best Quality Global Limited vs Exodus BEST QUALITY GLOBAL; Sep 3.58% exact, shares 2,213,279,000.',
    ),
    (
        'Rajawali Capital International',
        'RAJAWALI CAPITAL',
        1.0,
        'BWPT: CT Rajawali Capital International vs Exodus RAJAWALI CAPITAL; Sep 37.70% exact, shares 11,886,121,516.',
    ),
    (
        'Rbc Singapore Clients A C',
        'RBC SINGAPORE - CLIENTS',
        1.0,
        'BISI: CT Rbc Singapore Clients A C vs Exodus RBC SINGAPORE - CLIENTS; Sep 3.02% exact, shares 90,500,000.',
    ),
    (
        'Recapital Sekuritas Indonesia Rekening Tampungan Ksei Untuk Closed Member Lk001',
        'RECAPITAL SEKURITAS INDONESIA',
        1.0,
        'MDIA: CT Recapital Sekuritas Indonesia Rekening Tampungan Ksei Untuk Closed Member Lk001 vs Exodus RECAPITAL SEKURITAS INDONESIA; Sep 1.12% exact, shares 441,159,000.',
    ),
    (
        'Rendy Halim',
        'ENDY',
        1.0,
        'INPS: CT Rendy Halim vs Exodus ENDY; Sep 1.16% exact, shares 7,560,000.',
    ),
    (
        'Rhb Investment Bank Berhad',
        'RHB INVESTMENT BANK',
        1.0,
        'LINK: CT Rhb Investment Bank Berhad vs Exodus RHB INVESTMENT BANK; Sep 1.28% exact, shares 36,692,377.',
    ),
    (
        'Rhb Sekuritas Indonesia',
        'RITA',
        1.0,
        'UNSP: CT Rhb Sekuritas Indonesia vs Exodus RITA; Sep 4.88% exact, shares 830,253,525.',
    ),
    (
        'Richard R Wiriarahardja',
        'RICHARD',
        1.0,
        'RBMS: CT Richard R Wiriarahardja vs Exodus RICHARD; Sep 51.88% exact, shares 1,378,060,918.',
    ),
    (
        'Ridwan Gunawan',
        'RIDWAN',
        1.0,
        'DKHH: CT Ridwan Gunawan vs Exodus RIDWAN; Sep 1.13% exact, shares 28,896,000.',
    ),
    (
        'Rudijanto Tanoesoedibjo',
        'B. RUDIJANTO TANOESOEDIBJO',
        1.0,
        'ZBRA: CT Rudijanto Tanoesoedibjo vs Exodus B. RUDIJANTO TANOESOEDIBJO; Sep 2.27% exact, shares 56,984,200.',
    ),
    (
        'Samsudin Andi Arsyad',
        'H SAMSUDIN ANDI ARSYAD',
        1.0,
        'PACK: CT Samsudin Andi Arsyad vs Exodus H SAMSUDIN ANDI ARSYAD; Sep 20.04% exact, shares 6,836,867,700.',
    ),
    (
        'Samudra Investment Pte Ltd',
        'SAMUDRA BIRU',
        1.0,
        'MAPI: CT Samudra Investment Pte Ltd vs Exodus SAMUDRA BIRU; Sep 30.28% exact, shares 5,026,978,400.',
    ),
    (
        'Samuel Aset Manajemen',
        'SAMUEL',
        1.0,
        'FILM: CT Samuel Aset Manajemen vs Exodus SAMUEL; Sep 2.83% exact, shares 308,478,600.',
    ),
    (
        'San Miguel Malaysia L Pte Ltd',
        'SAN MIGUEL MALAYSIA',
        1.0,
        'DLTA: CT San Miguel Malaysia L Pte Ltd vs Exodus SAN MIGUEL MALAYSIA; Sep 58.33% exact.',
    ),
    (
        'Sata Samudra Internasional',
        'SATA SAMUDRA',
        1.0,
        'LCGP: CT Sata Samudra Internasional vs Exodus SATA SAMUDRA; Sep 2.23% exact, shares 125,329,000.',
    ),
    (
        'Sats Ltd S A Sats Investments Ii Pte Ltd',
        'SATS INVESTMENTS',
        1.0,
        'CASS: CT Sats Ltd S A Sats Investments Ii Pte Ltd vs Exodus SATS INVESTMENTS; Sep 21.65% exact, shares 451,830,800.',
    ),
    (
        'Scgp Solutions Singapore Pte Ltd',
        'SCGP SOLUTIONS',
        1.0,
        'FASW: CT Scgp Solutions Singapore Pte Ltd vs Exodus SCGP SOLUTIONS; Sep 39.93% exact, shares 1,286,163,358.',
    ),
    (
        'Serial System International Pte Ltd',
        'SERIAL SYSTEM',
        1.0,
        'LUCK: CT Serial System International Pte Ltd vs Exodus SERIAL SYSTEM; Sep 14.93% exact, shares 106,889,040.',
    ),
    (
        'Sharp Triumph International Limited',
        'SHARP TRIUMPH',
        1.0,
        'FAPA: CT Sharp Triumph International Limited vs Exodus SHARP TRIUMPH; Sep 2.26% exact, shares 82,044,200.',
    ),
    (
        'Sigit P Djokosoetono',
        'SIGIT P DJOKOSOETONO,IR,MBA',
        1.0,
        'BIRD: CT Sigit P Djokosoetono vs Exodus SIGIT P DJOKOSOETONO,IR,MBA; Sep 6.13% exact, shares 4,001,300.',
    ),
    (
        'Sim Antony Wm Client',
        'SIM ANTONY',
        1.0,
        'ZINC: CT Sim Antony Wm Client vs Exodus SIM ANTONY; Sep 14.42% exact, shares 3,639,992,000.',
    ),
    (
        'Sinar Unggul Internasional',
        'SINAR UNGGUL',
        1.0,
        'SMMT: CT Sinar Unggul Internasional vs Exodus SINAR UNGGUL; Sep 2.51% exact, shares 85,916,000.',
    ),
    (
        'Solu Sindo Kreasi Pratama',
        'INDO KREASI PRATAMA',
        1.0,
        'BTEL: CT Solu Sindo Kreasi Pratama vs Exodus INDO KREASI PRATAMA; Sep 2.44% exact, shares 1,507,578,500.',
    ),
    (
        'Sparta 24 Ltd',
        'SPARTA',
        1.0,
        'DMAS: CT Sparta 24 Ltd vs Exodus SPARTA; Sep 1.28% exact, shares 618,728,900.',
    ),
    (
        'Spring Vista International Limited',
        'SPRING VISTA',
        1.0,
        'BANK: CT Spring Vista International Limited vs Exodus SPRING VISTA; Sep 4.49% exact, shares 670,920,100.',
    ),
    (
        'Sri Wahyuningsih Apth',
        'DRA SRI WAHYUNINGSIH APTH',
        1.0,
        'PEHA: CT Sri Wahyuningsih Apth vs Exodus DRA SRI WAHYUNINGSIH APTH; Sep 2.70% exact, shares 22,677,400.',
    ),
    (
        'St International Corporation',
        'WING HARVEST',
        1.0,
        'MYOH: CT St International Corporation vs Exodus WING HARVEST; Sep 59.03% exact, shares 1,302,479,275.',
    ),
    (
        'Standard Chartered Bank Sg S A Vp Bank A C Diamond Millenium Ltd Id005464400003',
        'DIAMOND MILLENIUM',
        0.95,
        'BAYU: CT Standard Chartered Bank Sg S A Vp Bank A C Diamond Millenium Ltd Id005464400003 vs Exodus DIAMOND MILLENIUM; Sep 3.85% exact, shares 13,609,000.',
    ),
    (
        'Standard Chartered Bank Sg S A Vp Bank A C Sapphire Link Ltd Id005464400008',
        'SAPPHIRE LINK',
        0.95,
        'BAYU: CT Standard Chartered Bank Sg S A Vp Bank A C Sapphire Link Ltd Id005464400008 vs Exodus SAPPHIRE LINK; Sep 4.81% exact, shares 17,000,000.',
    ),
    (
        'Standard Chartered Bank Singapore Limited',
        'STANDARD CHARTERED BANK',
        0.95,
        'BEBS: CT Standard Chartered Bank Singapore Limited vs Exodus STANDARD CHARTERED BANK; Sep 3.99% exact, shares 1,796,272,500.',
    ),
    (
        'Standard Chartered Bank Singapore S A Sixteenth Street Asian Gems Fund Id134041400003',
        'SIXTEENTH STREET ASIAN GEMS FUND ID134041400003',
        0.95,
        'DRMA: CT Standard Chartered Bank Singapore S A Sixteenth Street Asian Gems Fund Id134041400003 vs Exodus SIXTEENTH STREET ASIAN GEMS FUND ID134041400003; Sep 1.76% exact, shares 82,854,500.',
    ),
    (
        'Steven Christopher',
        'STEVEN',
        1.0,
        'MAXI: CT Steven Christopher vs Exodus STEVEN; Sep 1.36% exact, shares 130,976,400.',
    ),
    (
        'Steven Wimenta',
        'STEVEN',
        1.0,
        'SMLE: CT Steven Wimenta vs Exodus STEVEN; Sep 1.75% exact, shares 40,653,200.',
    ),
    (
        'Suharjono Sutanto',
        'HARJONO',
        1.0,
        'YULE: CT Suharjono Sutanto vs Exodus HARJONO; Sep 1.11% exact, shares 19,872,233.',
    ),
    (
        'Sumber Arus Mulia',
        'SUMBER ARUSMULIA',
        1.0,
        'DMAS: CT Sumber Arus Mulia vs Exodus SUMBER ARUSMULIA; Sep 57.28% exact.',
    ),
    (
        'Sumitomo Corporation Asia Oceania Pte Ltd',
        'SUMITOMO CORPORATION ASIA & OCEANIA',
        1.0,
        'CTBN: CT Sumitomo Corporation Asia Oceania Pte Ltd vs Exodus SUMITOMO CORPORATION ASIA & OCEANIA; Sep 1.80% exact, shares 14,414,200.',
    ),
    (
        'Surya Prima International',
        'SURYA PRIMA',
        1.0,
        'SIPD: CT Surya Prima International vs Exodus SURYA PRIMA; Sep 2.54% exact, shares 46,636,300.',
    ),
    (
        'Suyanto',
        'SUYANTO GONDOKUSUMO',
        1.0,
        'GRPH: CT Suyanto vs Exodus SUYANTO GONDOKUSUMO; Sep 1.16% exact, shares 11,609,300.',
    ),
    (
        'Swedbank Robur Small Cap Emerging Markets',
        'JPMCB NA RE - SWEDBANK ROBUR SMALL CAP EMERGING MARKETS',
        0.95,
        'ARNA: CT Swedbank Robur Small Cap Emerging Markets vs Exodus JPMCB NA RE - SWEDBANK ROBUR SMALL CAP EMERGING MARKETS; Sep 2.79% exact, shares 205,000,000.',
    ),
    (
        'Swiss Life Singapore Pte Ltd',
        'SWISS LIFE',
        1.0,
        'INDS: CT Swiss Life Singapore Pte Ltd vs Exodus SWISS LIFE; Sep 4.90% exact, shares 321,500,000.',
    ),
    (
        'Tan Tjoe Liang',
        'TJOE LIANG TAN',
        1.0,
        'TRON: CT Tan Tjoe Liang vs Exodus TJOE LIANG TAN; Sep 1.80% exact, shares 53,052,100.',
    ),
    (
        'Tata Power International Pte Limited',
        'TATA POWER',
        1.0,
        'BSSR: CT Tata Power International Pte Limited vs Exodus TATA POWER; Sep 26.00% exact, shares 680,290,000.',
    ),
    (
        'Tecable Hk Co Limited',
        'TECABLE',
        1.0,
        'MARK: CT Tecable Hk Co Limited vs Exodus TECABLE; Sep 42.39% exact, shares 166,752,061.',
    ),
    (
        'Th M Nelly Susanti',
        'DRA TH M NELLY SUSANTI',
        1.0,
        'CHEK: CT Th M Nelly Susanti vs Exodus DRA TH M NELLY SUSANTI; Sep 15.81% exact.',
    ),
    (
        'The Goodyear Tire Rubber',
        'THE GOODYEAR TIRE & RUBBER',
        1.0,
        'GDYR: CT The Goodyear Tire Rubber vs Exodus THE GOODYEAR TIRE & RUBBER; Sep 85.00% exact.',
    ),
    (
        'Tiberias 96 Pty Ltd',
        'TIBERIAS',
        1.0,
        'SOHO: CT Tiberias 96 Pty Ltd vs Exodus TIBERIAS; Sep 10.00% exact, shares 1,269,168,240.',
    ),
    (
        'Tigadari Fiesta Cpd2505k0189508',
        'TIGADARI FIESTA .PT - CPD2505K',
        1.0,
        'TRIO: CT Tigadari Fiesta Cpd2505k0189508 vs Exodus TIGADARI FIESTA .PT - CPD2505K; Sep 8.69% exact, shares 2,259,227,224.',
    ),
    (
        'Tisi Inc',
        'TIS INC',
        1.0,
        'ATIC: CT Tisi Inc vs Exodus TIS INC; Sep 29.84% exact, shares 863,645,841.',
    ),
    (
        'Totok Darminto',
        'TOTO',
        1.0,
        'NANO: CT Totok Darminto vs Exodus TOTO; Sep 1.08% exact, shares 46,162,300.',
    ),
    (
        'Transpex International',
        'TRANSPEX',
        1.0,
        'GSMF: CT Transpex International vs Exodus TRANSPEX; Sep 1.26% exact, shares 194,709,000.',
    ),
    (
        'Triple Bersama Berkah',
        'TRIPLE BERKAH BERSAMA',
        1.0,
        'EPAC: CT Triple Bersama Berkah vs Exodus TRIPLE BERKAH BERSAMA; Sep 38.84% exact, shares 1,283,071,100.',
    ),
    (
        'Trisula International Tbk',
        'TRISULA',
        1.0,
        'BELL: CT Trisula International Tbk vs Exodus TRISULA; Sep 78.11% exact, shares 5,662,850,000.',
    ),
    (
        'United Overseas Bank Nominees Private Limited',
        'UNITED OVERSEAS BANK NOMINEES',
        1.0,
        'ARTA: CT United Overseas Bank Nominees Private Limited vs Exodus UNITED OVERSEAS BANK NOMINEES; Sep 4.48% exact, shares 20,000,000.',
    ),
    (
        'Uob Kay Hian Credit Pte Ltd A C Buana Graha Utama',
        'BUANA GRAHA UTAMA',
        0.95,
        'MICE: CT Uob Kay Hian Credit Pte Ltd A C Buana Graha Utama vs Exodus BUANA GRAHA UTAMA; Sep 48.62% exact, shares 291,741,718.',
    ),
    (
        'Uob Kay Hian Hong Kong Ltd',
        'UOB KAY HIAN',
        0.95,
        'APEX: CT Uob Kay Hian Hong Kong Ltd vs Exodus UOB KAY HIAN; Sep 21.75% exact, shares 771,356,500.',
    ),
    (
        'Utah State Retirement Systems',
        'UTAH STATE RETIREMENT SYST',
        1.0,
        'INDF: CT Utah State Retirement Systems vs Exodus UTAH STATE RETIREMENT SYST; Sep 1.13% exact, shares 99,598,600.',
    ),
    (
        'Verah Wahyudi Singgih Wong',
        'WAHYUDI',
        1.0,
        'ATAP: CT Verah Wahyudi Singgih Wong vs Exodus WAHYUDI; Sep 4.95% exact, shares 61,815,200.',
    ),
    (
        'Votraint No 1103 Pty Ltd',
        'VOTRAINT NO',
        1.0,
        'PNBN: CT Votraint No 1103 Pty Ltd vs Exodus VOTRAINT NO; Sep 38.82% exact, shares 9,349,793,152.',
    ),
    (
        'W I L S O N',
        'WILSON SUTANTIO',
        1.0,
        'MRAT: CT W I L S O N vs Exodus WILSON SUTANTIO; Sep 2.55% exact, shares 10,934,300.',
    ),
    (
        'Waskita Karya A C Mesa',
        'MESA',
        1.0,
        'WSBP: CT Waskita Karya A C Mesa vs Exodus MESA; Sep 28.12% exact.',
    ),
    (
        'Watervale Worldwide Inc Wwi',
        'WATERVALE WORLDWIDE',
        1.0,
        'ETWA: CT Watervale Worldwide Inc Wwi vs Exodus WATERVALE WORLDWIDE; Sep 4.53% exact.',
    ),
    (
        'Wijaya Karya Tbk',
        'PERUSAHAAN PERSEROAN (PERSERO) PT WIJAYA KARYA',
        1.0,
        'WEGE: CT Wijaya Karya Tbk vs Exodus PERUSAHAAN PERSEROAN (PERSERO) PT WIJAYA KARYA; Sep 69.30% exact.',
    ),
    (
        'William Wm Cl',
        'WILLIAM',
        1.0,
        'ZINC: CT William Wm Cl vs Exodus WILLIAM; Sep 9.16% exact, shares 2,314,000,000.',
    ),
    (
        'Xing Wang International Limited',
        'XING WANG',
        1.0,
        'TDPM: CT Xing Wang International Limited vs Exodus XING WANG; Sep 2.51% exact, shares 263,044,000.',
    ),
    (
        'Yabes Plantation International',
        'YABES PLANTATION',
        1.0,
        'MAGP: CT Yabes Plantation International vs Exodus YABES PLANTATION; Sep 15.79% exact, shares 1,421,361,800.',
    ),
    (
        'Yaris International Ltd',
        'YARIS',
        1.0,
        'BHIT: CT Yaris International Ltd vs Exodus YARIS; Sep 2.63% exact, shares 2,266,272,430.',
    ),
    (
        'Yustin Natalia Kadarusman',
        'USMAN',
        1.0,
        'IBOS: CT Yustin Natalia Kadarusman vs Exodus USMAN; Sep 1.93% exact, shares 155,860,000.',
    ),
    (
        'Zannuba Arifah Ch R',
        'DRA ZANNUBA ARIFAH CH R',
        1.0,
        'WIRG: CT Zannuba Arifah Ch R vs Exodus DRA ZANNUBA ARIFAH CH R; Sep 1.49% exact, shares 177,821,000.',
    ),
    (
        'Zico Trust S Ltd Ato Straits One Fund',
        'ZICO TRUST',
        1.0,
        'SPTO: CT Zico Trust S Ltd Ato Straits One Fund vs Exodus ZICO TRUST; Sep 3.88% exact, shares 104,625,000.',
    ),
    (
        'Zurich Assets International Ltd',
        'ZURICH ASSETS',
        1.0,
        'DEWA: CT Zurich Assets International Ltd vs Exodus ZURICH ASSETS; Sep 6.18% exact, shares 2,513,178,390.',
    ),

)


def alias_rows(
    reviewed_by: str = "manual",
) -> list[tuple[str, str, Decimal, str, str, str]]:
    """Return normalized, validated alias rows for the staging table."""
    rows: list[tuple[str, str, Decimal, str, str, str]] = []
    seen: dict[str, str] = {}
    for alias_raw, canonical_raw, confidence, notes in ALIAS_SEEDS:
        alias_norm = normalize_holder_name(alias_raw)
        canonical_norm = normalize_holder_name(canonical_raw)
        if not alias_norm or not canonical_norm:
            raise ValueError(f"Alias/canonical kosong: {alias_raw!r} -> {canonical_raw!r}")
        if alias_norm == canonical_norm:
            # Normalization already handles this variant.
            continue
        if alias_norm in seen:
            if seen[alias_norm] != canonical_norm:
                raise ValueError(
                    f"Alias {alias_norm!r} memiliki dua canonical: "
                    f"{seen[alias_norm]!r} dan {canonical_norm!r}"
                )
            continue
        seen[alias_norm] = canonical_norm
        rows.append(
            (
                alias_norm,
                canonical_norm,
                Decimal(str(confidence)),
                reviewed_by,
                notes,
                "manual_review",
            )
        )
    for alias_norm, canonical_norm in seen.items():
        if canonical_norm in seen:
            raise ValueError(
                f"Alias chain tidak didukung: {alias_norm} -> {canonical_norm} "
                f"-> {seen[canonical_norm]}"
            )
    return rows


def seed_holder_aliases(conn, *, reviewed_by: str = "manual") -> int:
    """Upsert the reviewed alias seeds into ``ownership_staging``."""
    ensure_schema(conn)
    rows = alias_rows(reviewed_by)
    if not rows:
        return 0
    with conn.cursor() as cur:
        execute_values(
            cur,
            f"""
            INSERT INTO {SCHEMA}.holder_aliases (
                alias_norm, canonical_norm, confidence,
                reviewed_by, notes, source
            ) VALUES %s
            ON CONFLICT (alias_norm) DO UPDATE SET
                canonical_norm = EXCLUDED.canonical_norm,
                confidence = EXCLUDED.confidence,
                reviewed_by = EXCLUDED.reviewed_by,
                notes = EXCLUDED.notes,
                source = EXCLUDED.source,
                updated_at = now()
            """,
            rows,
            page_size=100,
        )
    conn.commit()
    return len(rows)


def load_alias_map(conn) -> dict[str, str]:
    """Load ``alias_norm -> canonical_norm`` once for bulk reconciliation."""
    with conn.cursor() as cur:
        cur.execute(f"SELECT alias_norm, canonical_norm FROM {SCHEMA}.holder_aliases")
        return dict(cur.fetchall())


def canonical_holder_name(
    name: str, alias_map: Mapping[str, str] | None = None
) -> str:
    """Normalize ``name`` and apply one reviewed alias hop, if present."""
    normalized = normalize_holder_name(name)
    if alias_map:
        return alias_map.get(normalized, normalized)
    return normalized


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(DDL)
    conn.commit()


def _upsert_period(cur, period: dict[str, Any], batch_id: UUID, fetched_at: datetime) -> None:
    cur.execute(
        f"""
        INSERT INTO {SCHEMA}.periods (
            ticker, company_id, report_date, report_date_label,
            holder_total_shares, holder_total_pct, holder_count,
            first_available_date, last_available_date,
            source, source_endpoint, batch_id, fetched_at
        ) VALUES (
            %(ticker)s, %(company_id)s, %(report_date)s, %(report_date_label)s,
            %(holder_total_shares)s, %(holder_total_pct)s, %(holder_count)s,
            %(first_available_date)s, %(last_available_date)s,
            %(source)s, %(source_endpoint)s, %(batch_id)s, %(fetched_at)s
        )
        ON CONFLICT (ticker, report_date) DO UPDATE SET
            company_id = EXCLUDED.company_id,
            report_date_label = EXCLUDED.report_date_label,
            holder_total_shares = EXCLUDED.holder_total_shares,
            holder_total_pct = EXCLUDED.holder_total_pct,
            holder_count = EXCLUDED.holder_count,
            first_available_date = EXCLUDED.first_available_date,
            last_available_date = EXCLUDED.last_available_date,
            source = EXCLUDED.source,
            source_endpoint = EXCLUDED.source_endpoint,
            batch_id = EXCLUDED.batch_id,
            fetched_at = EXCLUDED.fetched_at,
            ingested_at = now()
        """,
        {**period, "batch_id": batch_id, "fetched_at": fetched_at},
    )


HOLDER_COLUMNS = (
    "ticker",
    "report_date",
    "investor_id",
    "name",
    "investor_type",
    "classification",
    "location",
    "nationality",
    "domicile",
    "pct",
    "total_shares",
    "scrip",
    "scripless",
    "previous_total_shares",
    "previous_pct",
    "change_shares",
    "change_pct",
    "change_scrip",
    "change_scripless",
    "source",
    "batch_id",
    "fetched_at",
)


def _replace_holders(
    cur,
    *,
    ticker: str,
    report_date: date,
    holders: Sequence[dict[str, Any]],
    batch_id: UUID,
    fetched_at: datetime,
) -> None:
    # The payload is the authoritative full snapshot for this ticker/period.
    cur.execute(
        f"DELETE FROM {SCHEMA}.holders WHERE ticker = %s AND report_date = %s",
        (ticker, report_date),
    )
    values = [
        tuple(
            batch_id
            if column == "batch_id"
            else fetched_at
            if column == "fetched_at"
            else holder.get(column)
            for column in HOLDER_COLUMNS
        )
        for holder in holders
    ]

    execute_values(
        cur,
        f"""
        INSERT INTO {SCHEMA}.holders ({", ".join(HOLDER_COLUMNS)})
        VALUES %s
        """,
        values,
        page_size=500,
    )


def ingest_records(
    conn,
    records: Sequence[dict[str, Any]],
    *,
    source: str = SOURCE,
    ensure: bool = True,
) -> UUID:
    """Upsert parsed holder records into staging. Returns the batch id."""
    if not records:
        raise ValueError("Tidak ada record untuk di-ingest")

    if ensure:
        ensure_schema(conn)
    batch_id = uuid4()
    tickers = sorted({record["period"]["ticker"] for record in records})
    holder_count = sum(len(record["holders"]) for record in records)

    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.ingest_runs (
                batch_id, source, family, tickers, periods, holders,
                rows_written, status
            ) VALUES (%s, %s, 'holders', %s, %s, %s, %s, 'running')
            """,
            (batch_id, source, len(tickers), len(records), holder_count, holder_count),
        )
    conn.commit()

    try:
        with conn.cursor() as cur:
            for record in records:
                period = record["period"]
                fetched_at = record["fetched_at"]
                _upsert_period(cur, period, batch_id, fetched_at)
                _replace_holders(
                    cur,
                    ticker=period["ticker"],
                    report_date=period["report_date"],
                    holders=record["holders"],
                    batch_id=batch_id,
                    fetched_at=fetched_at,
                )
        conn.commit()
    except Exception:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE {SCHEMA}.ingest_runs
                SET finished_at = now(), status = 'failed', notes = %s
                WHERE batch_id = %s
                """,
                ("ingest gagal; transaksi di-rollback", batch_id),
            )
        conn.commit()
        raise

    with conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE {SCHEMA}.ingest_runs
            SET finished_at = now(), status = 'completed',
                tickers = %s, periods = %s, holders = %s,
                rows_written = %s
            WHERE batch_id = %s
            """,
            (len(tickers), len(records), holder_count, holder_count, batch_id),
        )
    conn.commit()
    return batch_id


def _new_run(
    conn,
    *,
    family: str,
    tickers: int = 0,
    periods: int = 0,
    rows: int = 0,
    args: Mapping[str, Any] | None = None,
    notes: str | None = None,
) -> UUID:
    batch_id = uuid4()
    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.ingest_runs (
                batch_id, source, family, tickers, periods, holders,
                rows_written, status, args, notes
            ) VALUES (%s, %s, %s, %s, %s, 0, %s, 'running', %s, %s)
            """,
            (
                batch_id,
                SOURCE,
                family,
                tickers,
                periods,
                rows,
                Json(dict(args)) if args else None,
                notes,
            ),
        )
    conn.commit()
    return batch_id


def _finish_run(
    conn,
    batch_id: UUID,
    *,
    status: str,
    tickers: int,
    periods: int,
    rows: int,
    notes: str | None = None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE {SCHEMA}.ingest_runs
            SET finished_at = now(), status = %s, tickers = %s,
                periods = %s, rows_written = %s, notes = COALESCE(%s, notes)
            WHERE batch_id = %s
            """,
            (status, tickers, periods, rows, notes, batch_id),
        )
    conn.commit()


def _fail_run(conn, batch_id: UUID, exc: Exception) -> None:
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE {SCHEMA}.ingest_runs
            SET finished_at = now(), status = 'failed', notes = %s
            WHERE batch_id = %s
            """,
            (str(exc)[:1000], batch_id),
        )
    conn.commit()


def ingest_company_meta(
    conn, meta: Mapping[str, Any], *, ensure: bool = True
) -> UUID:
    """Upsert one company metadata row and its provenance batch."""
    if ensure:
        ensure_schema(conn)
    batch_id = _new_run(conn, family="company_meta", tickers=1, rows=1)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO {SCHEMA}.company_meta (
                    ticker, company_id, name, exchange, sector, sub_sector,
                    status, country, source_updated_at,
                    source, source_endpoint, batch_id, fetched_at
                ) VALUES (
                    %(ticker)s, %(company_id)s, %(name)s, %(exchange)s,
                    %(sector)s, %(sub_sector)s, %(status)s, %(country)s,
                    %(source_updated_at)s, %(source)s, %(source_endpoint)s,
                    %(batch_id)s, %(fetched_at)s
                )
                ON CONFLICT (ticker) DO UPDATE SET
                    company_id = EXCLUDED.company_id,
                    name = EXCLUDED.name,
                    exchange = EXCLUDED.exchange,
                    sector = EXCLUDED.sector,
                    sub_sector = EXCLUDED.sub_sector,
                    status = EXCLUDED.status,
                    country = EXCLUDED.country,
                    source_updated_at = EXCLUDED.source_updated_at,
                    source = EXCLUDED.source,
                    source_endpoint = EXCLUDED.source_endpoint,
                    batch_id = EXCLUDED.batch_id,
                    fetched_at = EXCLUDED.fetched_at,
                    ingested_at = now()
                """,
                {**dict(meta), "batch_id": batch_id, "fetched_at": datetime.now(timezone.utc)},
            )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _fail_run(conn, batch_id, exc)
        raise
    _finish_run(conn, batch_id, status="completed", tickers=1, periods=0, rows=1)
    return batch_id


def ingest_composition(
    conn,
    parsed: Mapping[str, Any],
    *,
    ensure: bool = True,
    notes: str | None = None,
) -> UUID:
    """Replace all valid composition periods/items returned for one ticker."""
    periods = list(parsed.get("periods") or [])
    if not periods:
        raise ValueError("Tidak ada composition period untuk di-ingest")
    if ensure:
        ensure_schema(conn)

    rows = sum(len(period.get("items") or []) for period in periods)
    batch_id = _new_run(
        conn,
        family="composition",
        tickers=1,
        periods=len(periods),
        rows=rows,
        notes=notes,
    )
    try:
        with conn.cursor() as cur:
            for entry in periods:
                period = entry["period"]
                cur.execute(
                    f"""
                    INSERT INTO {SCHEMA}.composition_periods (
                        ticker, report_date, total_shares, total_scrip,
                        total_scripless, scrip_pct, scripless_pct,
                        previous_report_date, first_available_date,
                        last_available_date, source, source_endpoint,
                        batch_id, fetched_at
                    ) VALUES (
                        %(ticker)s, %(report_date)s, %(total_shares)s,
                        %(total_scrip)s, %(total_scripless)s, %(scrip_pct)s,
                        %(scripless_pct)s, %(previous_report_date)s,
                        %(first_available_date)s, %(last_available_date)s,
                        %(source)s, %(source_endpoint)s, %(batch_id)s, %(fetched_at)s
                    )
                    ON CONFLICT (ticker, report_date) DO UPDATE SET
                        total_shares = EXCLUDED.total_shares,
                        total_scrip = EXCLUDED.total_scrip,
                        total_scripless = EXCLUDED.total_scripless,
                        scrip_pct = EXCLUDED.scrip_pct,
                        scripless_pct = EXCLUDED.scripless_pct,
                        previous_report_date = EXCLUDED.previous_report_date,
                        first_available_date = EXCLUDED.first_available_date,
                        last_available_date = EXCLUDED.last_available_date,
                        source = EXCLUDED.source,
                        source_endpoint = EXCLUDED.source_endpoint,
                        batch_id = EXCLUDED.batch_id,
                        fetched_at = EXCLUDED.fetched_at,
                        ingested_at = now()
                    """,
                    {
                        **period,
                        "batch_id": batch_id,
                        "fetched_at": datetime.now(timezone.utc),
                    },
                )
                cur.execute(
                    f"DELETE FROM {SCHEMA}.composition_items "
                    "WHERE ticker = %s AND report_date = %s",
                    (period["ticker"], period["report_date"]),
                )
                item_values = [
                    (
                        period["ticker"],
                        period["report_date"],
                        item["position"],
                        item["label"],
                        item["item_kind"],
                        item["shares"],
                        item["pct"],
                        item["previous_shares"],
                        item["previous_pct"],
                        item["color_light"],
                        item["color_dark"],
                        SOURCE,
                        batch_id,
                        datetime.now(timezone.utc),
                    )
                    for item in entry.get("items") or []
                ]
                if item_values:
                    execute_values(
                        cur,
                        f"""
                        INSERT INTO {SCHEMA}.composition_items (
                            ticker, report_date, position, label, item_kind,
                            shares, pct, previous_shares, previous_pct,
                            color_light, color_dark, source, batch_id, fetched_at
                        ) VALUES %s
                        """,
                        item_values,
                        page_size=500,
                    )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _fail_run(conn, batch_id, exc)
        raise
    _finish_run(
        conn,
        batch_id,
        status="completed",
        tickers=1,
        periods=len(periods),
        rows=rows,
        notes=notes,
    )
    return batch_id


def ingest_chart(
    conn, chart: Mapping[str, Any], *, ensure: bool = True
) -> UUID:
    """Replace the full chart series for one ticker/value_year."""
    points = list(chart.get("points") or [])
    if not points:
        raise ValueError("Tidak ada chart point untuk di-ingest")
    if ensure:
        ensure_schema(conn)

    ticker = chart["ticker"]
    value_year = int(chart["value_year"])
    batch_id = _new_run(
        conn, family="chart", tickers=1, periods=1, rows=len(points)
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO {SCHEMA}.ownership_chart_snapshots (
                    ticker, value_year, shareholder_type, last_update,
                    first_available_date, last_available_date,
                    source, source_endpoint, batch_id, fetched_at
                ) VALUES (
                    %(ticker)s, %(value_year)s, %(shareholder_type)s,
                    %(last_update)s, %(first_available_date)s,
                    %(last_available_date)s, %(source)s, %(source_endpoint)s,
                    %(batch_id)s, %(fetched_at)s
                )
                ON CONFLICT (ticker, value_year) DO UPDATE SET
                    shareholder_type = EXCLUDED.shareholder_type,
                    last_update = EXCLUDED.last_update,
                    first_available_date = EXCLUDED.first_available_date,
                    last_available_date = EXCLUDED.last_available_date,
                    source = EXCLUDED.source,
                    source_endpoint = EXCLUDED.source_endpoint,
                    batch_id = EXCLUDED.batch_id,
                    fetched_at = EXCLUDED.fetched_at,
                    ingested_at = now()
                """,
                {
                    **dict(chart),
                    "source": SOURCE,
                    "source_endpoint": (
                        f"/emitten-metadata/shareholders/{ticker}/chart"
                    ),
                    "batch_id": batch_id,
                    "fetched_at": datetime.now(timezone.utc),
                },
            )
            cur.execute(
                f"DELETE FROM {SCHEMA}.ownership_chart_points "
                "WHERE ticker = %s AND value_year = %s",
                (ticker, value_year),
            )
            point_values = [
                (
                    ticker,
                    value_year,
                    point["point_date"],
                    point["label"],
                    point["category"],
                    point["pct"],
                    point["shares"],
                    point["total_shares"],
                    point["total_pct"],
                    SOURCE,
                    batch_id,
                    datetime.now(timezone.utc),
                )
                for point in points
            ]
            execute_values(
                cur,
                f"""
                INSERT INTO {SCHEMA}.ownership_chart_points (
                    ticker, value_year, point_date, label, category,
                    pct, shares, total_shares, total_pct,
                    source, batch_id, fetched_at
                ) VALUES %s
                """,
                point_values,
                page_size=500,
            )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _fail_run(conn, batch_id, exc)
        raise
    _finish_run(
        conn, batch_id, status="completed", tickers=1, periods=1, rows=len(points)
    )
    return batch_id


def ingest_majorholder(
    conn, parsed: Mapping[str, Any], *, ensure: bool = True
) -> UUID:
    """Upsert major-holder movements. These rows are not T5 transactions."""
    movements = list(parsed.get("movements") or [])
    if ensure:
        ensure_schema(conn)

    batch_id = _new_run(
        conn, family="majorholder", tickers=1, periods=0, rows=len(movements)
    )
    try:
        with conn.cursor() as cur:
            for movement in movements:
                cur.execute(
                    f"""
                    INSERT INTO {SCHEMA}.majorholder_movements (
                        ticker, movement_id, movement_date, name, symbol,
                        previous_shares, previous_pct, current_shares,
                        current_pct, change_shares, change_pct, action_type,
                        nationality, broker_code, broker_group, price, value,
                        is_estimated_price, data_source_label, data_source_type,
                        badges, source, batch_id, fetched_at
                    ) VALUES (
                        %(ticker)s, %(movement_id)s, %(movement_date)s,
                        %(name)s, %(symbol)s, %(previous_shares)s,
                        %(previous_pct)s, %(current_shares)s, %(current_pct)s,
                        %(change_shares)s, %(change_pct)s, %(action_type)s,
                        %(nationality)s, %(broker_code)s, %(broker_group)s,
                        %(price)s, %(value)s, %(is_estimated_price)s,
                        %(data_source_label)s, %(data_source_type)s,
                        %(badges)s, %(source)s, %(batch_id)s, %(fetched_at)s
                    )
                    ON CONFLICT (ticker, movement_id, movement_date) DO UPDATE SET
                        name = EXCLUDED.name,
                        symbol = EXCLUDED.symbol,
                        previous_shares = EXCLUDED.previous_shares,
                        previous_pct = EXCLUDED.previous_pct,
                        current_shares = EXCLUDED.current_shares,
                        current_pct = EXCLUDED.current_pct,
                        change_shares = EXCLUDED.change_shares,
                        change_pct = EXCLUDED.change_pct,
                        action_type = EXCLUDED.action_type,
                        nationality = EXCLUDED.nationality,
                        broker_code = EXCLUDED.broker_code,
                        broker_group = EXCLUDED.broker_group,
                        price = EXCLUDED.price,
                        value = EXCLUDED.value,
                        is_estimated_price = EXCLUDED.is_estimated_price,
                        data_source_label = EXCLUDED.data_source_label,
                        data_source_type = EXCLUDED.data_source_type,
                        badges = EXCLUDED.badges,
                        source = EXCLUDED.source,
                        batch_id = EXCLUDED.batch_id,
                        fetched_at = EXCLUDED.fetched_at,
                        ingested_at = now()
                    """,
                    {
                        **movement,
                        "badges": Json(movement.get("badges") or []),
                        "source": SOURCE,
                        "batch_id": batch_id,
                        "fetched_at": datetime.now(timezone.utc),
                    },
                )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _fail_run(conn, batch_id, exc)
        raise
    _finish_run(
        conn,
        batch_id,
        status="completed",
        tickers=1,
        periods=0,
        rows=len(movements),
    )
    return batch_id


def ingest_ubo(
    conn, parsed: Mapping[str, Any], *, ensure: bool = True
) -> UUID:
    """Replace one UBO snapshot and its owners."""
    if ensure:
        ensure_schema(conn)
    ticker = parsed["ticker"]
    from_date = parsed["from_report_date"]
    to_date = parsed["to_report_date"]
    owners = list(parsed.get("owners") or [])
    batch_id = _new_run(
        conn, family="ubo", tickers=1, periods=1, rows=len(owners)
    )
    fetched_at = datetime.now(timezone.utc)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO {SCHEMA}.ubo_snapshots (
                    ticker, from_report_date, to_report_date,
                    source, source_endpoint, batch_id, fetched_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (ticker, from_report_date, to_report_date)
                DO UPDATE SET
                    source = EXCLUDED.source,
                    source_endpoint = EXCLUDED.source_endpoint,
                    batch_id = EXCLUDED.batch_id,
                    fetched_at = EXCLUDED.fetched_at,
                    ingested_at = now()
                """,
                (
                    ticker,
                    from_date,
                    to_date,
                    SOURCE,
                    parsed["source_endpoint"],
                    batch_id,
                    fetched_at,
                ),
            )
            cur.execute(
                f"DELETE FROM {SCHEMA}.ubo_owners "
                "WHERE ticker = %s AND from_report_date = %s AND to_report_date = %s",
                (ticker, from_date, to_date),
            )
            owner_values = [
                (
                    ticker,
                    from_date,
                    to_date,
                    owner["name"],
                    owner["pct_to"],
                    owner["pct_from"],
                    Json(owner.get("subholdings") or []),
                    SOURCE,
                    batch_id,
                    fetched_at,
                )
                for owner in owners
            ]
            if owner_values:
                execute_values(
                    cur,
                    f"""
                    INSERT INTO {SCHEMA}.ubo_owners (
                        ticker, from_report_date, to_report_date, name,
                        pct_to, pct_from, subholdings,
                        source, batch_id, fetched_at
                    ) VALUES %s
                    """,
                    owner_values,
                    page_size=500,
                )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _fail_run(conn, batch_id, exc)
        raise
    _finish_run(
        conn, batch_id, status="completed", tickers=1, periods=1, rows=len(owners)
    )
    return batch_id


def set_backfill_state(
    conn,
    *,
    family: str,
    ticker: str,
    period_key: str = "",
    status: str,
    error: str | None = None,
) -> None:
    """Record per-family/ticker/period progress for resumable backfills."""
    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.backfill_state (
                family, ticker, period_key, status, attempts, last_error, updated_at
            ) VALUES (%s, %s, %s, %s, 1, %s, now())
            ON CONFLICT (family, ticker, period_key) DO UPDATE SET
                status = EXCLUDED.status,
                attempts = {SCHEMA}.backfill_state.attempts + 1,
                last_error = EXCLUDED.last_error,
                updated_at = now()
            """,
            (family, ticker.upper(), period_key, status, (error or "")[:1000] or None),
        )
    conn.commit()


def get_backfill_state(
    conn, *, family: str, ticker: str, period_key: str = ""
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT status, attempts, last_error, updated_at
            FROM {SCHEMA}.backfill_state
            WHERE family = %s AND ticker = %s AND period_key = %s
            """,
            (family, ticker.upper(), period_key),
        )
        row = cur.fetchone()
    if not row:
        return None
    return {
        "status": row[0],
        "attempts": row[1],
        "last_error": row[2],
        "updated_at": row[3],
    }


def backfill_done(
    conn,
    *,
    family: str,
    ticker: str,
    period_key: str = "",
    max_age_hours: float | None = None,
) -> bool:
    state = get_backfill_state(
        conn, family=family, ticker=ticker, period_key=period_key
    )
    if not state or state["status"] != "ok":
        return False
    if max_age_hours is None:
        return True
    updated = state["updated_at"]
    if updated is None:
        return False
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return updated >= datetime.now(timezone.utc) - timedelta(hours=max_age_hours)


def staging_counts(conn) -> dict[str, int]:
    """Return row counts for the backfill report."""
    tables = {
        "company_meta": f"{SCHEMA}.company_meta",
        "periods": f"{SCHEMA}.periods",
        "holders": f"{SCHEMA}.holders",
        "composition_periods": f"{SCHEMA}.composition_periods",
        "composition_items": f"{SCHEMA}.composition_items",
        "chart_snapshots": f"{SCHEMA}.ownership_chart_snapshots",
        "chart_points": f"{SCHEMA}.ownership_chart_points",
        "majorholder_movements": f"{SCHEMA}.majorholder_movements",
        "ubo_snapshots": f"{SCHEMA}.ubo_snapshots",
        "ubo_owners": f"{SCHEMA}.ubo_owners",
        "holder_aliases": f"{SCHEMA}.holder_aliases",
        "ksei_balancepos_periods": f"{SCHEMA}.ksei_balancepos_periods",
        "ksei_balancepos_items": f"{SCHEMA}.ksei_balancepos_items",
        "ksei_statis_items": f"{SCHEMA}.ksei_statis_items",
        "idx_shareholder_reports": f"{SCHEMA}.idx_shareholder_reports",
    }
    counts: dict[str, int] = {}
    with conn.cursor() as cur:
        for label, table in tables.items():
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            counts[label] = int(cur.fetchone()[0])
    return counts


def parse_ksei_date_str(val: str | None) -> date | None:
    """Parse various KSEI date strings into a standard python date.

    Handles:
    - DD-MON-YYYY (e.g. '30-SEP-2026', '06-NOV-2025')
    - ISO strings (e.g. '2026-09-30T09:53:54.000000Z', '2026-09-30')
    - Compact dates (e.g. '20260930')
    - Filenames containing YYYYMMDD (e.g. 'BalanceposEfek20260930.zip')
    """
    if not val:
        return None
    val = str(val).strip()
    if not val or val == "-":
        return None
    try:
        return date.fromisoformat(val[:10])
    except ValueError:
        pass
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%d/%m/%Y", "%Y%m%d"):
        try:
            return datetime.strptime(val, fmt).date()
        except ValueError:
            pass
    m = re.search(r"(\d{4})(\d{2})(\d{2})", val)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    return None


def download_ksei_file(url: str, timeout: int = 30) -> bytes:
    """Download KSEI binary file via urllib, fallback to curl subprocess if blocked/timed out."""
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "*/*",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception:
        import subprocess
        res = subprocess.run(
            ["curl", "-sSL", "--fail", url],
            capture_output=True,
            timeout=timeout,
            check=True,
        )
        return res.stdout


def fetch_ksei_balancepos_catalog(
    locale: str = "id",
    timeout: int = 15,
    fallback_periods: Sequence[date] | None = None,
) -> list[dict[str, Any]]:
    """Fetch the list of published Balancepos ZIP files from KSEI K15 API.

    If the API endpoint returns 503/error, falls back to direct deterministic
    storage URLs (https://www.ksei.co.id/storage/Download/BalanceposEfekYYYYMMDD.zip).
    """
    url = f"https://www.ksei.co.id/api/securities_ownerships?locale={locale}"
    items: list[dict[str, Any]] = []
    try:
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for item in data.get("data", []):
            dt = parse_ksei_date_str(item.get("date"))
            pdf_list = item.get("pdf_id") or []
            for pdf in pdf_list:
                file_url = pdf.get("url")
                filename = pdf.get("filename")
                if file_url:
                    items.append({
                        "date": dt or parse_ksei_date_str(filename) or parse_ksei_date_str(file_url),
                        "name": item.get("name", ""),
                        "url": file_url,
                        "filename": filename or file_url.split("/")[-1],
                    })
    except Exception:
        dates = list(fallback_periods or [])
        if not dates:
            dates = [date(2026, 9, 30), date(2026, 8, 31), date(2026, 7, 31)]
        for dt in dates:
            fmt = dt.strftime("%Y%m%d")
            items.append({
                "date": dt,
                "name": f"Kepemilikan Efek {dt.strftime('%d %B %Y')}",
                "url": f"https://www.ksei.co.id/storage/Download/BalanceposEfek{fmt}.zip",
                "filename": f"BalanceposEfek{fmt}.zip",
            })
    return items


def fetch_ksei_statis_catalog(
    locale: str = "id",
    timeout: int = 15,
    fallback_periods: Sequence[date] | None = None,
) -> list[dict[str, Any]]:
    """Fetch the list of published StatisEfek ZIP files from KSEI K16 API.

    If the API endpoint returns 503/error, falls back to direct deterministic
    storage URLs (https://www.ksei.co.id/storage/Download/StatisEfekYYYYMMDD.txt.zip).
    """
    url = f"https://www.ksei.co.id/api/static_stocks?locale={locale}"
    items: list[dict[str, Any]] = []
    try:
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for item in data.get("data", []):
            dt = parse_ksei_date_str(item.get("date"))
            pdf_list = item.get("pdf_id") or []
            for pdf in pdf_list:
                file_url = pdf.get("url")
                filename = pdf.get("filename")
                if file_url:
                    items.append({
                        "date": dt or parse_ksei_date_str(filename) or parse_ksei_date_str(file_url),
                        "name": item.get("name", ""),
                        "url": file_url,
                        "filename": filename or file_url.split("/")[-1],
                    })
    except Exception:
        dates = list(fallback_periods or [])
        if not dates:
            dates = [date(2026, 9, 30), date(2026, 8, 31), date(2026, 7, 31)]
        for dt in dates:
            fmt = dt.strftime("%Y%m%d")
            items.append({
                "date": dt,
                "name": f"Master File Efek {dt.strftime('%d %B %Y')}",
                "url": f"https://www.ksei.co.id/storage/Download/StatisEfek{fmt}.txt.zip",
                "filename": f"StatisEfek{fmt}.txt.zip",
            })
    return items


def parse_ksei_balancepos_zip(
    zip_bytes: bytes,
    fallback_date: date | None = None,
    filter_equity_only: bool = True,
) -> tuple[date, list[dict[str, Any]]]:
    """Parse Balancepos zip payload (in-memory) into records."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        namelist = zf.namelist()
        if not namelist:
            raise ValueError("ZIP file is empty")
        filename = namelist[0]
        content = zf.read(filename).decode("latin1")

    lines = content.splitlines()
    if len(lines) <= 1:
        raise ValueError("Balancepos text content has no data rows")

    period_date: date | None = None
    records: list[dict[str, Any]] = []

    for line in lines[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split("|")
        if len(parts) < 25:
            continue

        raw_date_str = parts[0].strip()
        if period_date is None:
            period_date = parse_ksei_date_str(raw_date_str)

        ticker = parts[1].strip().upper()
        sec_type = parts[2].strip().upper()

        if filter_equity_only and sec_type != "EQUITY":
            continue

        sec_num = int(parts[3].strip() or "0")
        raw_price = parts[4].strip()
        price = Decimal(raw_price) if raw_price and raw_price != "-" else None

        local_is = int(parts[5].strip() or "0")
        local_cp = int(parts[6].strip() or "0")
        local_pf = int(parts[7].strip() or "0")
        local_ib = int(parts[8].strip() or "0")
        local_id = int(parts[9].strip() or "0")
        local_mf = int(parts[10].strip() or "0")
        local_sc = int(parts[11].strip() or "0")
        local_fd = int(parts[12].strip() or "0")
        local_ot = int(parts[13].strip() or "0")
        local_total = int(parts[14].strip() or "0")

        foreign_is = int(parts[15].strip() or "0")
        foreign_cp = int(parts[16].strip() or "0")
        foreign_pf = int(parts[17].strip() or "0")
        foreign_ib = int(parts[18].strip() or "0")
        foreign_id = int(parts[19].strip() or "0")
        foreign_mf = int(parts[20].strip() or "0")
        foreign_sc = int(parts[21].strip() or "0")
        foreign_fd = int(parts[22].strip() or "0")
        foreign_ot = int(parts[23].strip() or "0")
        foreign_total = int(parts[24].strip() or "0")

        total_scriptless = local_total + foreign_total

        pct_scriptless = (
            round(Decimal(total_scriptless * 100) / Decimal(sec_num), 4)
            if sec_num > 0
            else Decimal("0.0000")
        )
        pct_asing = (
            round(Decimal(foreign_total * 100) / Decimal(total_scriptless), 4)
            if total_scriptless > 0
            else Decimal("0.0000")
        )
        pct_ritel = (
            round(Decimal(local_id * 100) / Decimal(total_scriptless), 4)
            if total_scriptless > 0
            else Decimal("0.0000")
        )

        records.append({
            "ticker": ticker,
            "sec_type": sec_type,
            "sec_num": sec_num,
            "price": price,
            "local_is": local_is,
            "local_cp": local_cp,
            "local_pf": local_pf,
            "local_ib": local_ib,
            "local_id": local_id,
            "local_mf": local_mf,
            "local_sc": local_sc,
            "local_fd": local_fd,
            "local_ot": local_ot,
            "local_total": local_total,
            "foreign_is": foreign_is,
            "foreign_cp": foreign_cp,
            "foreign_pf": foreign_pf,
            "foreign_ib": foreign_ib,
            "foreign_id": foreign_id,
            "foreign_mf": foreign_mf,
            "foreign_sc": foreign_sc,
            "foreign_fd": foreign_fd,
            "foreign_ot": foreign_ot,
            "foreign_total": foreign_total,
            "total_scriptless": total_scriptless,
            "pct_scriptless": pct_scriptless,
            "pct_asing": pct_asing,
            "pct_ritel": pct_ritel,
        })

    resolved_date = period_date or fallback_date or parse_ksei_date_str(filename)
    if not resolved_date:
        raise ValueError("Could not resolve period date from Balancepos archive")

    return resolved_date, records


def parse_ksei_statis_zip(
    zip_bytes: bytes,
    fallback_date: date | None = None,
    filter_equity_only: bool = True,
) -> tuple[date, list[dict[str, Any]]]:
    """Parse StatisEfek zip payload (in-memory) into records."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        namelist = zf.namelist()
        if not namelist:
            raise ValueError("ZIP file is empty")
        filename = namelist[0]
        content = zf.read(filename).decode("latin1")

    lines = content.splitlines()
    if len(lines) <= 1:
        raise ValueError("StatisEfek text content has no data rows")

    period_date: date | None = None
    records: list[dict[str, Any]] = []

    for line in lines[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split("|")
        if len(parts) < 28:
            continue

        raw_date_str = parts[0].strip()
        if period_date is None:
            period_date = parse_ksei_date_str(raw_date_str)

        ticker = parts[1].strip().upper()
        description = parts[2].strip() or None
        sec_type = parts[3].strip().upper()

        if filter_equity_only and sec_type != "EQUITY":
            continue

        isin_code = parts[4].strip() or None
        issuer_name = parts[5].strip() or None
        status = parts[6].strip() or None
        listing_date = parse_ksei_date_str(parts[8].strip())
        nominal_value = _dec(parts[18].strip())
        num_of_sec = _dec(parts[19].strip())
        total_scripless = _dec(parts[22].strip())
        local_pct = _dec(parts[23].strip())
        foreign_pct = _dec(parts[24].strip())
        sector = parts[26].strip() or None
        closing_price = _dec(parts[27].strip())

        records.append({
            "ticker": ticker,
            "description": description,
            "sec_type": sec_type,
            "isin_code": isin_code,
            "issuer_name": issuer_name,
            "status": status,
            "listing_date": listing_date,
            "nominal_value": nominal_value,
            "num_of_sec": num_of_sec,
            "total_scripless": total_scripless,
            "local_pct": local_pct,
            "foreign_pct": foreign_pct,
            "sector": sector,
            "closing_price": closing_price,
        })

    resolved_date = period_date or fallback_date or parse_ksei_date_str(filename)
    if not resolved_date:
        raise ValueError("Could not resolve period date from StatisEfek archive")

    return resolved_date, records


def ingest_ksei_balancepos(
    conn,
    period_date: date,
    items: list[dict[str, Any]],
    source_url: str = "",
    *,
    batch_id: UUID | None = None,
    ensure: bool = True,
) -> UUID:
    """Ingest market-wide KSEI Balancepos records for a given period."""
    if ensure:
        ensure_schema(conn)

    bid = batch_id or uuid4()
    now_utc = datetime.now(timezone.utc)

    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.ingest_runs (
                batch_id, source, started_at, tickers, periods, holders, status, notes, family, rows_written
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (batch_id) DO NOTHING
            """,
            (
                bid,
                "ksei_balancepos",
                now_utc,
                len(items),
                1,
                len(items),
                "running",
                f"KSEI Balancepos for {period_date.isoformat()}",
                "ksei_balancepos",
                len(items),
            ),
        )

        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.ksei_balancepos_periods (
                period_date, total_emitens, source_url, batch_id, fetched_at, ingested_at
            ) VALUES (%s, %s, %s, %s, %s, now())
            ON CONFLICT (period_date) DO UPDATE SET
                total_emitens = EXCLUDED.total_emitens,
                source_url = EXCLUDED.source_url,
                batch_id = EXCLUDED.batch_id,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            """,
            (period_date, len(items), source_url, bid, now_utc),
        )

        item_rows = [
            (
                period_date,
                it["ticker"],
                it.get("sec_type", "EQUITY"),
                it["sec_num"],
                it.get("price"),
                it.get("local_is", 0),
                it.get("local_cp", 0),
                it.get("local_pf", 0),
                it.get("local_ib", 0),
                it.get("local_id", 0),
                it.get("local_mf", 0),
                it.get("local_sc", 0),
                it.get("local_fd", 0),
                it.get("local_ot", 0),
                it["local_total"],
                it.get("foreign_is", 0),
                it.get("foreign_cp", 0),
                it.get("foreign_pf", 0),
                it.get("foreign_ib", 0),
                it.get("foreign_id", 0),
                it.get("foreign_mf", 0),
                it.get("foreign_sc", 0),
                it.get("foreign_fd", 0),
                it.get("foreign_ot", 0),
                it["foreign_total"],
                it["total_scriptless"],
                it.get("pct_scriptless"),
                it.get("pct_asing"),
                it.get("pct_ritel"),
                "ksei_balancepos",
                bid,
                now_utc,
            )
            for it in items
        ]

        insert_sql = f"""
            INSERT INTO {SCHEMA}.ksei_balancepos_items (
                period_date, ticker, sec_type, sec_num, price,
                local_is, local_cp, local_pf, local_ib, local_id,
                local_mf, local_sc, local_fd, local_ot, local_total,
                foreign_is, foreign_cp, foreign_pf, foreign_ib, foreign_id,
                foreign_mf, foreign_sc, foreign_fd, foreign_ot, foreign_total,
                total_scriptless, pct_scriptless, pct_asing, pct_ritel,
                source, batch_id, fetched_at, ingested_at
            ) VALUES %s
            ON CONFLICT (period_date, ticker) DO UPDATE SET
                sec_type = EXCLUDED.sec_type,
                sec_num = EXCLUDED.sec_num,
                price = EXCLUDED.price,
                local_is = EXCLUDED.local_is,
                local_cp = EXCLUDED.local_cp,
                local_pf = EXCLUDED.local_pf,
                local_ib = EXCLUDED.local_ib,
                local_id = EXCLUDED.local_id,
                local_mf = EXCLUDED.local_mf,
                local_sc = EXCLUDED.local_sc,
                local_fd = EXCLUDED.local_fd,
                local_ot = EXCLUDED.local_ot,
                local_total = EXCLUDED.local_total,
                foreign_is = EXCLUDED.foreign_is,
                foreign_cp = EXCLUDED.foreign_cp,
                foreign_pf = EXCLUDED.foreign_pf,
                foreign_ib = EXCLUDED.foreign_ib,
                foreign_id = EXCLUDED.foreign_id,
                foreign_mf = EXCLUDED.foreign_mf,
                foreign_sc = EXCLUDED.foreign_sc,
                foreign_fd = EXCLUDED.foreign_fd,
                foreign_ot = EXCLUDED.foreign_ot,
                foreign_total = EXCLUDED.foreign_total,
                total_scriptless = EXCLUDED.total_scriptless,
                pct_scriptless = EXCLUDED.pct_scriptless,
                pct_asing = EXCLUDED.pct_asing,
                pct_ritel = EXCLUDED.pct_ritel,
                batch_id = EXCLUDED.batch_id,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
        """
        execute_values(
            cur,
            insert_sql,
            item_rows,
            template="(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())",
        )

        cur.execute(
            f"""
            UPDATE {SCHEMA}.ingest_runs
            SET status = 'finished', finished_at = now()
            WHERE batch_id = %s
            """,
            (bid,),
        )

    conn.commit()
    return bid


def ingest_ksei_statis(
    conn,
    period_date: date,
    items: list[dict[str, Any]],
    source_url: str = "",
    *,
    batch_id: UUID | None = None,
    ensure: bool = True,
) -> UUID:
    """Ingest market-wide KSEI StatisEfek records for a given period."""
    if ensure:
        ensure_schema(conn)

    bid = batch_id or uuid4()
    now_utc = datetime.now(timezone.utc)

    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.ingest_runs (
                batch_id, source, started_at, tickers, periods, holders, status, notes, family, rows_written
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (batch_id) DO NOTHING
            """,
            (
                bid,
                "ksei_statis",
                now_utc,
                len(items),
                1,
                len(items),
                "running",
                f"KSEI Statis for {period_date.isoformat()}",
                "ksei_statis",
                len(items),
            ),
        )

        statis_rows = [
            (
                period_date,
                it["ticker"],
                it.get("description"),
                it.get("sec_type"),
                it.get("isin_code"),
                it.get("issuer_name"),
                it.get("status"),
                it.get("listing_date"),
                it.get("nominal_value"),
                it.get("num_of_sec"),
                it.get("total_scripless"),
                it.get("local_pct"),
                it.get("foreign_pct"),
                it.get("sector"),
                it.get("closing_price"),
                "ksei_statis",
                bid,
                now_utc,
            )
            for it in items
        ]

        insert_sql = f"""
            INSERT INTO {SCHEMA}.ksei_statis_items (
                period_date, ticker, description, sec_type, isin_code,
                issuer_name, status, listing_date, nominal_value, num_of_sec,
                total_scripless, local_pct, foreign_pct, sector, closing_price,
                source, batch_id, fetched_at, ingested_at
            ) VALUES %s
            ON CONFLICT (period_date, ticker) DO UPDATE SET
                description = EXCLUDED.description,
                sec_type = EXCLUDED.sec_type,
                isin_code = EXCLUDED.isin_code,
                issuer_name = EXCLUDED.issuer_name,
                status = EXCLUDED.status,
                listing_date = EXCLUDED.listing_date,
                nominal_value = EXCLUDED.nominal_value,
                num_of_sec = EXCLUDED.num_of_sec,
                total_scripless = EXCLUDED.total_scripless,
                local_pct = EXCLUDED.local_pct,
                foreign_pct = EXCLUDED.foreign_pct,
                sector = EXCLUDED.sector,
                closing_price = EXCLUDED.closing_price,
                batch_id = EXCLUDED.batch_id,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
        """
        execute_values(
            cur,
            insert_sql,
            statis_rows,
            template="(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())",
        )

        cur.execute(
            f"""
            UPDATE {SCHEMA}.ingest_runs
            SET status = 'finished', finished_at = now()
            WHERE batch_id = %s
            """,
            (bid,),
        )

    conn.commit()
    return bid


IDX_HEADERS = [
    "-H", "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "-H", "Accept: application/json, text/plain, */*",
    "-H", "Accept-Language: id-ID,id;q=0.9,en;q=0.8",
    "-H", "Sec-Fetch-Dest: empty",
    "-H", "Sec-Fetch-Mode: cors",
    "-H", "Sec-Fetch-Site: same-origin",
    "-H", "Referer: https://www.idx.co.id/id/market-data",
]

MONTHS_ID = {
    "januari": 1, "februari": 2, "maret": 3, "april": 4,
    "mei": 5, "juni": 6, "juli": 7, "agustus": 8,
    "september": 9, "oktober": 10, "november": 11, "desember": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4,
    "jun": 6, "jul": 7, "agu": 8, "aug": 8,
    "sep": 9, "okt": 10, "oct": 10, "nov": 11, "des": 12, "dec": 12,
}


def fetch_idx_announcements(
    ticker: str,
    query: str = "Registrasi Pemegang Efek",
    pagesize: int = 15,
    timeout: int = 30,
) -> list[dict[str, Any]]:
    """Fetch monthly shareholder registration announcements from IDX API using anti-WAF client."""
    params = {
        "start": "0",
        "pagesize": str(pagesize),
        "language": "id",
        "KodeEmiten": ticker,
        "Query": query,
    }

    data = None
    try:
        from .idx_api import IDXClient
        client = IDXClient(impersonate="chrome124")
        data = client._fetch("/ListedCompany/GetAnnouncement", params=params)
    except Exception:
        data = None

    if not data:
        import urllib.parse
        url = "https://www.idx.co.id/primary/ListedCompany/GetAnnouncement?" + urllib.parse.urlencode(params)
        cmd = ["curl", "-sS", "--compressed", "--max-time", str(timeout)] + IDX_HEADERS + [url]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0:
            try:
                data = json.loads(res.stdout)
            except Exception:
                data = None

    if not data or not isinstance(data, dict):
        return []

    results = []
    for r in data.get("Replies", []):
        p = r.get("pengumuman", {})
        title = p.get("JudulPengumuman", "")
        if "registrasi pemegang efek" in title.lower():
            pdf_url = None
            attachments = r.get("attachments", [])
            for att in attachments:
                if not att.get("IsAttachment"):
                    pdf_url = att.get("FullSavePath")
                    break
            if not pdf_url and attachments:
                pdf_url = attachments[0].get("FullSavePath")

            results.append({
                "announcement_id": p.get("NoPengumuman") or p.get("Id2", ""),
                "announcement_date": p.get("TglPengumuman"),
                "title": title,
                "ticker": (p.get("Kode_Emiten") or ticker).strip(),
                "attachment_url": pdf_url,
            })
    return results


def download_idx_pdf(url: str, timeout: int = 30) -> bytes:
    """Download PDF file from IDX StaticData CDN using anti-WAF client with fallback."""
    if not url:
        return b""

    try:
        from .idx_api import IDXClient
        client = IDXClient(impersonate="chrome124")
        resp = client.session.get(url, timeout=timeout)
        if resp.status_code == 200 and len(resp.content) > 50:
            return resp.content
    except Exception:
        pass

    cmd = ["curl", "-sS", "--compressed", "--max-time", str(timeout)] + IDX_HEADERS + [url]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode == 0:
        return res.stdout
    return b""


def parse_bae_pdf_bytes(pdf_bytes: bytes, fallback_ticker: str | None = None) -> dict[str, Any] | None:
    """Extract monthly SID shareholder counts from an official IDX BAE registration PDF.

    Uses pure standard library (zlib, re) with zero third-party PDF dependencies.
    """
    if not pdf_bytes or len(pdf_bytes) < 50:
        return None

    streams = re.findall(b"stream[\r\n]+(.*?)[\r\n]+endstream", pdf_bytes, re.DOTALL)
    full_text: list[str] = []
    for s in streams:
        try:
            decomp = zlib.decompress(s).decode("latin1", "ignore")
            for t in re.findall(r"\((.*?)\)Tj", decomp):
                clean = t.replace(r"\(", "(").replace(r"\)", ")").strip()
                if clean:
                    full_text.append(clean)
        except Exception:
            pass

    if not full_text:
        return None

    text_blob = "\n".join(full_text)

    ticker = fallback_ticker
    bae_name = None
    period_date = None
    sid_current = None
    sid_prev = None
    sid_change = None

    # 1. Ticker & BAE name
    for i, line in enumerate(full_text[:40]):
        if "Kode Emiten" in line:
            for offset in range(1, min(10, len(full_text) - i)):
                cand = full_text[i + offset].strip().upper()
                if cand.isalpha() and 4 <= len(cand) <= 5:
                    ticker = cand
                    break
        if "Biro Administrasi Efek:" in line:
            bae_name = line.split("Biro Administrasi Efek:")[-1].strip()

    # 2. Period date (end of month)
    m_month = re.search(r"berakhir pada akhir bulan\s+([A-Za-z]+)\s*[-–\s]+\s*(\d{4})", text_blob, re.IGNORECASE)
    if not m_month:
        m_month = re.search(r"([A-Za-z]+)\s*-\s*(\d{4})", text_blob)
    if m_month:
        m_name = m_month.group(1).lower()
        year = int(m_month.group(2))
        if m_name in MONTHS_ID:
            m_num = MONTHS_ID[m_name]
            _, last_d = calendar.monthrange(year, m_num)
            period_date = date(year, m_num, last_d)

    # 3. Extract SID from table
    for i, line in enumerate(full_text):
        if "Jumlah Pemegang Saham Nasabah Pemilik SID" in line:
            numbers = []
            for j in range(i + 1, min(i + 20, len(full_text))):
                val = full_text[j].replace(".", "").replace(",", "")
                if val.isdigit() or (val.startswith("-") and val[1:].isdigit()):
                    numbers.append(int(val))
                if len(numbers) == 3:
                    break
            if len(numbers) >= 2:
                sid_prev, sid_current = numbers[0], numbers[1]
                if len(numbers) >= 3:
                    sid_change = numbers[2]
            break

    # 4. Handle footnote clarifications if prev or current is 0
    m_note = re.search(r"Jumlah Pemegang Saham Nasabah Pemilik SID bulan \w+ \d{4} sebesar ([\d\.]+)", text_blob)
    if m_note and (sid_prev is None or sid_prev == 0):
        try:
            sid_prev = int(m_note.group(1).replace(".", ""))
            if sid_current is not None:
                sid_change = sid_current - sid_prev
        except Exception:
            pass

    pct_change = None
    if sid_current is not None and sid_prev is not None and sid_prev > 0:
        pct_change = round(((sid_current - sid_prev) / sid_prev) * 100.0, 4)

    if not ticker or not period_date or sid_current is None:
        return None

    return {
        "ticker": ticker,
        "period_date": period_date,
        "bae_name": bae_name,
        "total_shareholders": sid_current,
        "prev_shareholders": sid_prev,
        "change_shareholders": sid_change,
        "pct_shareholders_change": pct_change,
    }


def ingest_idx_shareholder_report(
    conn,
    item: dict[str, Any],
    announcement_id: str = "",
    attachment_url: str = "",
    *,
    batch_id: UUID | None = None,
    ensure: bool = True,
) -> UUID:
    """Ingest a single BAE monthly shareholder registration record into ownership_staging."""
    if ensure:
        ensure_schema(conn)

    bid = batch_id or uuid4()
    now_utc = datetime.now(timezone.utc)
    ticker = item["ticker"]
    period_date = item["period_date"]

    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.ingest_runs (
                batch_id, source, started_at, tickers, periods, holders, status, notes, family, rows_written
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (batch_id) DO NOTHING
            """,
            (
                bid,
                "idx_bae",
                now_utc,
                1,
                1,
                1,
                "running",
                f"IDX BAE report for {ticker} {period_date.isoformat()}",
                "idx_shareholder",
                1,
            ),
        )

        insert_sql = f"""
            INSERT INTO {SCHEMA}.idx_shareholder_reports (
                period_date, ticker, total_shareholders, prev_shareholders,
                change_shareholders, pct_shareholders_change, bae_name,
                announcement_id, attachment_url, source, batch_id, fetched_at, ingested_at
            ) VALUES (
                %(period_date)s, %(ticker)s, %(total_shareholders)s, %(prev_shareholders)s,
                %(change_shareholders)s, %(pct_shareholders_change)s, %(bae_name)s,
                %(announcement_id)s, %(attachment_url)s, 'idx_bae', %(batch_id)s, %(fetched_at)s, now()
            )
            ON CONFLICT (period_date, ticker) DO UPDATE SET
                total_shareholders = EXCLUDED.total_shareholders,
                prev_shareholders = EXCLUDED.prev_shareholders,
                change_shareholders = EXCLUDED.change_shareholders,
                pct_shareholders_change = EXCLUDED.pct_shareholders_change,
                bae_name = EXCLUDED.bae_name,
                announcement_id = EXCLUDED.announcement_id,
                attachment_url = EXCLUDED.attachment_url,
                batch_id = EXCLUDED.batch_id,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
        """
        cur.execute(
            insert_sql,
            {
                "period_date": period_date,
                "ticker": ticker,
                "total_shareholders": item["total_shareholders"],
                "prev_shareholders": item.get("prev_shareholders"),
                "change_shareholders": item.get("change_shareholders"),
                "pct_shareholders_change": item.get("pct_shareholders_change"),
                "bae_name": item.get("bae_name"),
                "announcement_id": announcement_id,
                "attachment_url": attachment_url,
                "batch_id": bid,
                "fetched_at": now_utc,
            },
        )

        cur.execute(
            f"""
            UPDATE {SCHEMA}.ingest_runs
            SET status = 'finished', finished_at = now()
            WHERE batch_id = %s
            """,
            (bid,),
        )

    conn.commit()
    return bid


