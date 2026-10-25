"""Read-only helpers for CT baseline vs Exodus staging parity.

The CT snapshot uses legacy slot keys ``mei``/``jun`` in its holder table, but
those keys are *not* calendar months. ``ct_baseline.snapshot_meta.meta`` records:

    date_mei = "31 Agustus 2026"
    date_jun = "30 September 2026"

Always resolve the dates from the metadata before comparing holders. Treating
``mei``/``jun`` as May/June produces phantom residuals (GOTO, ASII, ADRO).
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date

INDONESIAN_MONTHS = {
    "januari": 1,
    "februari": 2,
    "maret": 3,
    "april": 4,
    "mei": 5,
    "juni": 6,
    "juli": 7,
    "agustus": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "desember": 12,
}


def parse_indonesian_date(value: str) -> date:
    """Parse ``31 Agustus 2026`` into a ``date``."""
    parts = str(value or "").strip().split()
    if len(parts) != 3:
        raise ValueError(f"Tanggal Indonesia tidak valid: {value!r}")
    day_text, month_text, year_text = parts
    try:
        day = int(day_text)
        month = INDONESIAN_MONTHS[month_text.lower()]
        year = int(year_text)
    except (KeyError, ValueError) as exc:
        raise ValueError(f"Tanggal Indonesia tidak valid: {value!r}") from exc
    return date(year, month, day)


def ct_holder_periods(conn) -> dict[str, date]:
    """Return the actual report dates for the CT ``mei``/``jun`` holder slots."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT value FROM ct_baseline.snapshot_meta WHERE key = 'meta'"
        )
        row = cur.fetchone()
    if not row:
        raise ValueError("ct_baseline.snapshot_meta.meta tidak ditemukan")

    meta = row[0]
    if isinstance(meta, str):
        meta = json.loads(meta)
    if not isinstance(meta, Mapping):
        raise ValueError("ct_baseline.snapshot_meta.meta bukan objek JSON")

    try:
        mei = parse_indonesian_date(meta["date_mei"])
        jun = parse_indonesian_date(meta["date_jun"])
    except KeyError as exc:
        raise ValueError(f"Metadata CT tidak memiliki {exc.args[0]!r}") from exc
    if jun <= mei:
        raise ValueError(f"Urutan tanggal CT tidak valid: mei={mei}, jun={jun}")
    return {"mei": mei, "jun": jun}
