"""Seed reviewed CT/Exodus holder aliases into ``ownership_staging``.

Usage (from ``/root/investowl/backend``)::

    ./venv/bin/python scripts/seed_holder_aliases.py
    ./venv/bin/python scripts/seed_holder_aliases.py --reviewed-by "operator"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg2

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from config import settings  # noqa: E402
from services.ownership_staging import SCHEMA, seed_holder_aliases  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed reviewed holder aliases")
    parser.add_argument(
        "--reviewed-by",
        default="manual",
        help="Name recorded in holder_aliases.reviewed_by",
    )
    args = parser.parse_args()

    conn = psycopg2.connect(settings.DATABASE_URL)
    conn.autocommit = False
    try:
        count = seed_holder_aliases(conn, reviewed_by=args.reviewed_by)
    finally:
        conn.close()

    print(f"{count} alias di-upsert ke {SCHEMA}.holder_aliases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
