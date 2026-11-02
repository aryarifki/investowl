"""Stockbit Exodus Conglomerate Group Catalog Integration.

Automates the synchronization of official Indonesian conglomerate groups from
Stockbit Exodus REST API:
  - List of catalogs: GET /emitten/catalog?catalog_type=CATALOG_TYPE_KONGLO
  - Companies per catalog: GET /emitten/catalog/{catalog_code}/company

Writes to ``ownership_staging.stockbit_conglomerate_catalogs`` and
``ownership_staging.stockbit_conglomerate_members``, seamlessly updating
``ownership_staging.v_conglomerate_members`` without touching the Canary Exodus
signal path.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger("investowl.stockbit_catalog")

CATALOG_LIST_ENDPOINT = "/emitten/catalog?catalog_type=CATALOG_TYPE_KONGLO&page=1&limit=100"
CATALOG_COMPANY_ENDPOINT = "/emitten/catalog/{code}/company"

# Canonical mapping from Stockbit catalog_code to unified group slug
SLUG_MAP: dict[str, str] = {
    "SALIM": "salim-group",
    "DANANTARA": "danantara-group",
    "DJARUM": "djarum-group",
    "SINARMAS": "sinarmas-group",
    "PRAJOGO-PANGESTU": "barito-group",
    "THOHIR": "thohir-group",
    "SANDIAGA": "sandiaga-group",
    "SARATOGA": "saratoga-group",
    "HAJI-ISAM": "haji-isam-group",
    "LOW-TUCK-KWONG": "ltk-group",
    "ASTRA": "astra-group",
    "AGOES-PROJOSASMITO": "agoes-projosasmito-group",
    "TP-RACHMAT": "triputra-group",
    "PROVIDENT": "provident-group",
    "BAKRIE": "bakrie-group",
    "AGUAN": "aguan-group",
    "HAPSORO": "hapsoro-group",
    "EMTEK": "emtek-group",
    "LIPPO": "lippo-group",
    "DANATAMA": "danatama-group",
    "CT-CORP": "ct-corp-group",
    "HARITA": "harita-group",
    "TANCORP": "tancorp-group",
    "LO-KHENG-HONG": "lo-kheng-hong-group",
    "CIPUTRA": "ciputra-group",
    "PANIN": "panin-group",
    "RAJAWALI": "rajawali-group",
    "MNC": "mnc-group",
    "HASHIM": "hashim-group",
    "PUNJABI": "punjabi-group",
    "TOMMY-SOEHARTO": "tommy-soeharto-group",
    "PAM-GROUP": "pam-group",
    "TOMY-WINATA": "tomy-winata-group",
}

DEFAULT_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "salim-group": ("Konglomerasi konsumen primer, agribisnis, ritel, data center, dan infrastruktur.", "Anthoni Salim"),
    "danantara-group": ("Badan Pengelola Investasi Danantara / Holding BUMN Strategis Indonesia.", "Danantara Indonesia"),
    "djarum-group": ("Konglomerasi perbankan swasta, menara telekomunikasi, dan ekosistem digital.", "Robert Budi Hartono & Michael Hartono"),
    "sinarmas-group": ("Konglomerasi pulp & paper, agribisnis, jasa keuangan, energi, dan properti.", "Widjaja Family"),
    "barito-group": ("Konglomerasi petrokimia, energi baru terbarukan, dan pertambangan hilir.", "Prajogo Pangestu"),
    "thohir-group": ("Konglomerasi energi, pertambangan batubara, green power, dan investasi media.", "Garibaldi 'Boy' Thohir"),
    "sandiaga-group": ("Konglomerasi investasi private equity, infrastruktur, dan energi terbarukan.", "Sandiaga Salahuddin Uno"),
    "saratoga-group": ("Grup investasi private equity terkemuka pada sumber daya alam dan infrastruktur.", "Saratoga Investama Sedaya"),
    "haji-isam-group": ("Konglomerasi agribisnis sawit, tambang batubara, pelabuhan, dan aviasi (Jhonlin Group).", "Haji Samsudin Andi Arsyad"),
    "ltk-group": ("Konglomerasi tambang batubara terintegrasi dan logistik energi (Bayan Resources).", "Dato' Dr. Low Tuck Kwong"),
    "astra-group": ("Konglomerasi otomotif, alat berat, agribisnis, jasa keuangan, dan infrastruktur.", "PT Astra International Tbk"),
    "agoes-projosasmito-group": ("Konglomerasi pertambangan tembaga-emas dan energi nasional (Amman Mineral).", "Agoes Projosasmito"),
    "triputra-group": ("Konglomerasi agribisnis, manufaktur suku cadang, dan pertambangan (Triputra Group).", "Theodore Permadi Rachmat"),
    "provident-group": ("Grup investasi menara telekomunikasi, pertambangan emas, dan agribisnis.", "Provident Capital / Winato Kartono"),
    "bakrie-group": ("Konglomerasi sumber daya alam, energi, manufaktur, EV, dan infrastruktur media.", "Bakrie Family"),
    "aguan-group": ("Konglomerasi properti berskala kota mandiri dan kawasan tepi laut (Agung Sedayu Group).", "Sugianto Kusuma (Aguan)"),
    "hapsoro-group": ("Konglomerasi energi, pipa migas, infrastruktur industri, dan perhotelan.", "Hapsoro Sukmonohadi (Happy Hapsoro)"),
    "emtek-group": ("Konglomerasi penyiaran media terestrial, platform streaming, dan rumah sakit.", "Eddy Kusnadi Sariaatmadja"),
    "lippo-group": ("Konglomerasi jaringan rumah sakit swasta, properti kota mandiri, dan ritel.", "Mochtar Riady & James Riady"),
    "danatama-group": ("Grup jasa keuangan pasar modal, underwriting IPO, dan holding investasi.", "Danatama Makmur"),
    "ct-corp-group": ("Konglomerasi perbankan, jaringan media, ritel hypermarket, dan hospitality.", "Chairul Tanjung"),
    "harita-group": ("Konglomerasi tambang nikel terintegrasi, smelter HPAL, dan bauksit.", "Lim Hariyanto Wijaya Sarwono"),
    "tancorp-group": ("Konglomerasi cat manufaktur, logistik industri, dan barang konsumsi (Avian Brands).", "Hermanto Tanoko & Wijono Tanoko"),
    "lo-kheng-hong-group": ("Portofolio emiten kepemilikan substansial investor legendaris Indonesia.", "Lo Kheng Hong"),
    "ciputra-group": ("Konglomerasi pengembangan properti residensial dan kawasan komersial mandiri.", "Ciputra Family"),
    "panin-group": ("Konglomerasi perbankan komersial, asuransi, dan manajemen aset pasar modal.", "Mu'min Ali Gunawan"),
    "rajawali-group": ("Konglomerasi perkebunan kelapa sawit, infrastruktur, tambang, dan resort.", "Peter Sondakh"),
    "mnc-group": ("Konglomerasi jaringan media penyiaran, portal berita, fintech, dan resort.", "Hary Tanoesoedibjo"),
    "hashim-group": ("Konglomerasi energi, kehutanan, agroindustri, dan pertambangan (Arsari Group).", "Hashim Djojohadikusumo"),
    "punjabi-group": ("Konglomerasi industri perfilman bioskop, rumah produksi, dan media hiburan.", "Manoj Punjabi & Dhamoo Punjabi"),
    "tommy-soeharto-group": ("Konglomerasi properti, lapangan golf, transportasi, dan perhotelan (Humpuss Group).", "Hutomo Mandala Putra (Tommy Soeharto)"),
    "pam-group": ("Konglomerasi pertambangan nikel, mineral hilir, dan logistik perkapalan.", "Christopher Sumasto Tjia"),
    "tomy-winata-group": ("Konglomerasi perbankan, perhotelan, konstruksi, dan kawasan properti SCBD (Artha Graha).", "Tomy Winata"),
}


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name.lower()).strip("-")
    if not s.endswith("-group") and not s.endswith("-land"):
        s = f"{s}-group"
    return s


def canonical_slug(catalog_code: str, catalog_name: str) -> str:
    code = (catalog_code or "").strip().upper()
    if code in SLUG_MAP:
        return SLUG_MAP[code]
    return _slugify(catalog_name)


def fetch_stockbit_catalogs() -> list[dict[str, Any]]:
    """Fetch official conglomerate catalogs from Stockbit Exodus API."""
    try:
        from idx_bandarmology import broker_api
        if not broker_api.is_available():
            logger.warning("Stockbit broker_api not available (no token in .env)")
            return []
        res = broker_api.api_get(CATALOG_LIST_ENDPOINT)
        return res.get("data", {}).get("catalogs", [])
    except Exception as exc:
        logger.error(f"Failed to fetch Stockbit catalogs: {exc}")
        return []


def fetch_catalog_companies(catalog_code: str) -> list[dict[str, Any]]:
    """Fetch stock members for a given catalog code."""
    try:
        from idx_bandarmology import broker_api
        endpoint = CATALOG_COMPANY_ENDPOINT.format(code=catalog_code)
        res = broker_api.api_get(endpoint)
        return res.get("data", {}).get("companies", [])
    except Exception as exc:
        logger.error(f"Failed to fetch companies for catalog {catalog_code}: {exc}")
        return []


def ensure_catalog_schema(conn) -> None:
    """Ensure catalog tables and unified view exist in ownership_staging."""
    with conn.cursor() if hasattr(conn, "cursor") else conn.begin():
        cur = conn.cursor() if hasattr(conn, "cursor") else conn
        # Schema and tables
        ddl = """
        CREATE SCHEMA IF NOT EXISTS ownership_staging;

        CREATE TABLE IF NOT EXISTS ownership_staging.stockbit_conglomerate_catalogs (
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

        CREATE TABLE IF NOT EXISTS ownership_staging.stockbit_conglomerate_members (
            catalog_code text REFERENCES ownership_staging.stockbit_conglomerate_catalogs(catalog_code) ON DELETE CASCADE,
            ticker text NOT NULL,
            company_id text,
            company_name text,
            last_price numeric,
            market_cap numeric,
            icon_url text,
            updated_at timestamptz DEFAULT now(),
            PRIMARY KEY (catalog_code, ticker)
        );

        CREATE TABLE IF NOT EXISTS ownership_staging.conglomerate_groups (
            slug text PRIMARY KEY,
            name text NOT NULL,
            hub_entity text,
            description text,
            patterns text[],
            logo_url text,
            catalog_code text
        );

        ALTER TABLE ownership_staging.conglomerate_groups ADD COLUMN IF NOT EXISTS logo_url text;
        ALTER TABLE ownership_staging.conglomerate_groups ADD COLUMN IF NOT EXISTS catalog_code text;

        CREATE OR REPLACE VIEW ownership_staging.v_conglomerate_members AS
        WITH manual_members AS (
            SELECT lower(regexp_replace(g.group_name, '[^a-zA-Z0-9]+'::text, '-'::text, 'g'::text)) AS group_slug,
               COALESCE(cg.name, g.group_name) AS group_name,
               m.ticker,
               'curated_baseline'::text AS match_source
            FROM ct_baseline.groups g
            JOIN ct_baseline.group_members m ON m.group_name = g.group_name
            LEFT JOIN ownership_staging.conglomerate_groups cg 
              ON cg.slug = lower(regexp_replace(g.group_name, '[^a-zA-Z0-9]+'::text, '-'::text, 'g'::text))
        ), ubo_matches AS (
            SELECT cg.slug AS group_slug,
               cg.name AS group_name,
               u.ticker,
               'ubo_match'::text AS match_source
            FROM ownership_staging.conglomerate_groups cg
            CROSS JOIN LATERAL (
                SELECT DISTINCT uo.ticker
                FROM ownership_staging.ubo_owners uo
                WHERE EXISTS (
                    SELECT 1 FROM unnest(cg.patterns) pat(pat)
                    WHERE uo.name ~~* pat.pat OR uo.subholdings::text ~~* pat.pat
                )
            ) u
        ), stockbit_matches AS (
            SELECT
                scc.slug AS group_slug,
                COALESCE(cg.name, scc.catalog_name) AS group_name,
                scm.ticker,
                'stockbit_catalog'::text AS match_source
            FROM ownership_staging.stockbit_conglomerate_catalogs scc
            JOIN ownership_staging.stockbit_conglomerate_members scm ON scm.catalog_code = scc.catalog_code
            LEFT JOIN ownership_staging.conglomerate_groups cg ON cg.slug = scc.slug
        ), combined AS (
            SELECT group_slug, group_name, ticker, match_source FROM manual_members
            UNION
            SELECT group_slug, group_name, ticker, match_source FROM ubo_matches
            UNION
            SELECT group_slug, group_name, ticker, match_source FROM stockbit_matches
        )
        SELECT group_slug,
               group_name,
               ticker,
               string_agg(DISTINCT match_source, '+'::text) AS source_detail
        FROM combined
        GROUP BY group_slug, group_name, ticker;
        """
        cur.execute(text(ddl) if not hasattr(conn, "cursor") else ddl)


def sync_conglomerate_catalogs(conn_or_session) -> dict[str, Any]:
    """Orchestrate end-to-end sync of all conglomerate catalogs into database."""
    catalogs = fetch_stockbit_catalogs()
    if not catalogs:
        # Check if we can auto-renew token
        try:
            from idx_bandarmology import broker_api
            if hasattr(broker_api, "auto_renew_token"):
                logger.info("Attempting auto-renew token for catalog sync...")
                broker_api.auto_renew_token(force_clean_session=False)
                catalogs = fetch_stockbit_catalogs()
        except Exception as exc:
            logger.warning(f"Auto-renew token attempt failed: {exc}")

    if not catalogs:
        return {
            "status": "error",
            "message": "Tidak dapat mengambil katalog dari Stockbit (token kedaluwarsa atau API tidak tersedia)",
            "catalogs_synced": 0,
            "members_synced": 0,
            "unique_tickers": 0,
        }

    is_session = isinstance(conn_or_session, Session)
    execute = conn_or_session.execute if is_session else conn_or_session.cursor().execute

    ensure_catalog_schema(conn_or_session)

    total_members = 0
    all_tickers: set[str] = set()
    catalog_count = 0

    for cat in catalogs:
        code = str(cat.get("catalog_code", "")).strip().upper()
        if not code:
            continue

        cid = str(cat.get("id", ""))
        name = str(cat.get("catalog_name", code))
        logo_url = str(cat.get("logo_url", ""))
        desc = str(cat.get("catalog_desc", ""))
        sort_order = int(cat.get("sort_order", 0))
        is_active = bool(cat.get("is_active", True))
        slug = canonical_slug(code, name)

        # 1. Upsert catalog metadata
        sql_cat = text("""
            INSERT INTO ownership_staging.stockbit_conglomerate_catalogs
                (catalog_id, catalog_code, catalog_name, slug, logo_url, catalog_desc, sort_order, is_active, synced_at)
            VALUES
                (:cid, :code, :name, :slug, :logo_url, :desc, :sort_order, :is_active, now())
            ON CONFLICT (catalog_code) DO UPDATE SET
                catalog_id = EXCLUDED.catalog_id,
                catalog_name = EXCLUDED.catalog_name,
                slug = EXCLUDED.slug,
                logo_url = EXCLUDED.logo_url,
                catalog_desc = EXCLUDED.catalog_desc,
                sort_order = EXCLUDED.sort_order,
                is_active = EXCLUDED.is_active,
                synced_at = now()
        """)
        execute(sql_cat, {
            "cid": cid, "code": code, "name": name, "slug": slug,
            "logo_url": logo_url, "desc": desc, "sort_order": sort_order,
            "is_active": is_active
        })

        # 2. Also ensure conglomerate_groups has entry with logo_url and catalog_code
        default_desc, default_hub = DEFAULT_DESCRIPTIONS.get(slug, (f"Konglomerasi {name}.", name.removesuffix(" Group")))
        sql_grp = text("""
            INSERT INTO ownership_staging.conglomerate_groups
                (slug, name, hub_entity, description, logo_url, catalog_code)
            VALUES
                (:slug, :name, :hub_entity, :description, :logo_url, :code)
            ON CONFLICT (slug) DO UPDATE SET
                name = EXCLUDED.name,
                logo_url = EXCLUDED.logo_url,
                catalog_code = EXCLUDED.catalog_code,
                hub_entity = COALESCE(ownership_staging.conglomerate_groups.hub_entity, EXCLUDED.hub_entity),
                description = COALESCE(ownership_staging.conglomerate_groups.description, EXCLUDED.description)
        """)
        execute(sql_grp, {
            "slug": slug, "name": name, "hub_entity": default_hub,
            "description": default_desc, "logo_url": logo_url, "code": code
        })

        # 3. Fetch companies for this catalog
        companies = fetch_catalog_companies(code)
        member_count = 0

        for comp in companies:
            symbol = str(comp.get("symbol", "")).strip().upper()
            if not symbol:
                continue

            comp_id = str(comp.get("company_id", ""))
            comp_name = str(comp.get("name", ""))
            icon_url = str(comp.get("icon_url", ""))

            # Handle price & marketcap
            try:
                last_price = float(comp.get("last", 0)) if comp.get("last") is not None else None
            except (ValueError, TypeError):
                last_price = None

            try:
                market_cap = float(comp.get("marketcap", 0)) if comp.get("marketcap") is not None else None
            except (ValueError, TypeError):
                market_cap = None

            sql_mem = text("""
                INSERT INTO ownership_staging.stockbit_conglomerate_members
                    (catalog_code, ticker, company_id, company_name, last_price, market_cap, icon_url, updated_at)
                VALUES
                    (:code, :ticker, :comp_id, :comp_name, :last_price, :market_cap, :icon_url, now())
                ON CONFLICT (catalog_code, ticker) DO UPDATE SET
                    company_id = EXCLUDED.company_id,
                    company_name = EXCLUDED.company_name,
                    last_price = EXCLUDED.last_price,
                    market_cap = EXCLUDED.market_cap,
                    icon_url = EXCLUDED.icon_url,
                    updated_at = now()
            """)
            execute(sql_mem, {
                "code": code, "ticker": symbol, "comp_id": comp_id,
                "comp_name": comp_name, "last_price": last_price,
                "market_cap": market_cap, "icon_url": icon_url
            })

            member_count += 1
            total_members += 1
            all_tickers.add(symbol)

        # Update member count in catalog
        sql_cnt = text("""
            UPDATE ownership_staging.stockbit_conglomerate_catalogs
            SET member_count = :cnt
            WHERE catalog_code = :code
        """)
        execute(sql_cnt, {"cnt": member_count, "code": code})
        catalog_count += 1

    if is_session:
        conn_or_session.commit()
    elif hasattr(conn_or_session, "commit"):
        conn_or_session.commit()

    # Clear relevant redis caches so endpoints reflect new catalogs immediately
    _invalidate_group_caches()

    return {
        "status": "success",
        "message": f"Berhasil sinkronisasi {catalog_count} katalog konglomerasi dari Stockbit Exodus",
        "catalogs_synced": catalog_count,
        "members_synced": total_members,
        "unique_tickers": len(all_tickers),
        "synced_at": datetime.now(timezone.utc).isoformat(),
    }


def _invalidate_group_caches() -> None:
    """Clear Redis caches for ownership groups and network graph."""
    try:
        import redis
        from core.cache import get_redis_client
        r = get_redis_client()
        if r:
            for pattern in ["ownership_groups*", "ownership_group_detail*", "shareholders*"]:
                keys = list(r.scan_iter(match=pattern, count=100))
                if keys:
                    r.delete(*keys)
                    logger.info(f"Invalidated {len(keys)} Redis keys matching {pattern}")
    except Exception as exc:
        logger.debug(f"Redis cache invalidation skipped or failed: {exc}")
