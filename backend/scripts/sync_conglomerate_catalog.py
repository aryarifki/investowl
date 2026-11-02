#!/usr/bin/env python3
"""CLI utility to sync Stockbit Exodus conglomerate catalogs into ownership_staging.

Usage:
    ./venv/bin/python scripts/sync_conglomerate_catalog.py
"""
import sys
import logging
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(backend_dir))

from database import SessionLocal
from services.stockbit_catalog import sync_conglomerate_catalogs

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("sync_conglomerate_catalog")


def main() -> int:
    logger.info("Starting synchronization of Stockbit Exodus Conglomerate Catalogs...")
    db = SessionLocal()
    try:
        res = sync_conglomerate_catalogs(db)
        logger.info(f"Sync result: {res}")
        if res.get("status") == "success":
            print(f"\n✅ SUKSES: {res['message']}")
            print(f"   Katalog tersinkronisasi : {res['catalogs_synced']}")
            print(f"   Total konstituen        : {res['members_synced']}")
            print(f"   Ticker unik             : {res['unique_tickers']}\n")
            return 0
        else:
            print(f"\n❌ GAGAL: {res.get('message')}\n")
            return 1
    except Exception as exc:
        logger.exception(f"Unhandled error during sync: {exc}")
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
