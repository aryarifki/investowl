#!/usr/bin/env python3
"""Compatibility wrapper for the ownership backfill.

The ownership backfill has been refactored to SMtracker, which is the single
source of truth for data ingestion, ETL, and writing to the database.

This wrapper delegates execution to /root/SMtracker/backfill_ownership.py
using the SMtracker virtualenv (which includes curl_cffi and broker_api).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SMTRACKER_SCRIPT = Path("/root/SMtracker/backfill_ownership.py")
SMTRACKER_PYTHON = Path("/root/SMtracker/venv/bin/python3")

NO_DATA_MARKERS = (
    "tidak memiliki holders",
    "tidak memiliki periods",
    "tidak memiliki periods valid",
    "tidak memiliki legend",
    "tidak memiliki titik data",
    "tidak memiliki objek data",
    "tidak memiliki from_report_date",
    "tidak memiliki to_report_date",
)


def _is_no_data(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in NO_DATA_MARKERS)


def main() -> int:
    if not SMTRACKER_SCRIPT.exists():
        sys.stderr.write(f"[ERROR] Target script not found: {SMTRACKER_SCRIPT}\n")
        return 1

    python_bin = str(SMTRACKER_PYTHON) if SMTRACKER_PYTHON.exists() else sys.executable
    cmd = [python_bin, str(SMTRACKER_SCRIPT)] + sys.argv[1:]
    return subprocess.call(cmd)


if __name__ == "__main__":
    sys.exit(main())
