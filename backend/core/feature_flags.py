"""Feature flags InvestOwl backend.

Sumber kebenaran tunggal ada di file yang sama dengan pipeline SMtracker:
`/root/SMtracker/config/feature_flags.yaml` (dapat di-override lewat env
`FEATURE_FLAGS_PATH`). Satu file untuk dua proses yang harus berperilaku sama
(scanner scoring & API/UI state machine) — mencegah drift konfigurasi.

Format: `KEY: value` satu baris, tanpa nesting (tanpa dependensi PyYAML).
Override runtime: `FLAG_<NAMA_FLAG>=0|1`.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

_DEFAULT_PATH = Path(
    os.getenv("FEATURE_FLAGS_PATH", "/root/SMtracker/config/feature_flags.yaml")
)

_cache: dict[str, Any] | None = None


def _coerce(raw: str) -> Any:
    v = raw.strip().strip('"').strip("'")
    low = v.lower()
    if low in ("true", "yes", "on", "1"):
        return True
    if low in ("false", "no", "off", "0"):
        return False
    try:
        return int(v)
    except ValueError:
        return v


def load_flags(force: bool = False) -> dict[str, Any]:
    global _cache
    if _cache is not None and not force:
        return _cache

    flags: dict[str, Any] = {}
    try:
        with open(_DEFAULT_PATH, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or ":" not in line:
                    continue
                key, _, val = line.partition(":")
                flags[key.strip()] = _coerce(val)
    except FileNotFoundError:
        pass
    _cache = flags
    return flags


def get_flag(name: str, default: Any = False) -> Any:
    env_key = f"FLAG_{name}"
    if env_key in os.environ:
        return _coerce(os.environ[env_key])
    return load_flags().get(name, default)
