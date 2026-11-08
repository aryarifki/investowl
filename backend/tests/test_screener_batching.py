"""Screener batching contract tests.

Mengukur *jumlah query SQL*, bukan wall-clock: latensi cold-cache didominasi
IO/pandas (6-11s) dan tidak deterministik di CI. Yang harus dijamin adalah
tidak ada round-trip per ticker — semua tabel besar dibaca sekali secara bulk.
"""
from __future__ import annotations

import re
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

import core.cache as cache_module
import routers.bandarmology as bandarmology_router
import routers.signal as signal_router
from core.cache import TTLCache, UnifiedCache
from database import engine as db_engine
from idx_bandarmology.storage import engine as storage_engine
from main import app

client = TestClient(app)

# Subset likuid tetap agar cold path tetap cepat; batching tidak bergantung
# pada ukuran universe (target_tickers = tickers[:100]).
TICKERS = "BBCA,BBRI,BMRI,BBNI,TLKM,ASII,UNTR,ADRO,ANTM,ICBP"

_ENGINES = []
for _engine in (db_engine, storage_engine):
    if all(_engine is not seen for seen in _ENGINES):
        _ENGINES.append(_engine)


class _MemoryOnlyCache(UnifiedCache):
    """UnifiedCache tanpa Redis agar setiap test mulai dari cold cache."""

    def __init__(self) -> None:
        super().__init__()
        self._redis = None

    @property
    def is_redis_available(self) -> bool:  # noqa: D401 - property override
        return False


@pytest.fixture
def cold_cache(monkeypatch):
    fresh = _MemoryOnlyCache()
    monkeypatch.setattr(cache_module, "cache", fresh)
    monkeypatch.setattr(signal_router, "cache", fresh)
    monkeypatch.setattr(bandarmology_router, "screener_cache", TTLCache(enable_redis=False))


@contextmanager
def capture_sql():
    statements: list[str] = []

    def _listener(conn, cursor, statement, parameters, context, executemany):
        statements.append(" ".join(statement.split()))

    for engine in _ENGINES:
        event.listen(engine, "before_cursor_execute", _listener)
    try:
        yield statements
    finally:
        for engine in _ENGINES:
            event.remove(engine, "before_cursor_execute", _listener)


def _data_queries(statements: list[str]) -> list[str]:
    return [
        sql
        for sql in statements
        if not sql.lstrip().upper().startswith("SELECT PG_CATALOG")
        and "INFORMATION_SCHEMA" not in sql.upper()
    ]


def _assert_batched(statements: list[str]) -> None:
    data = _data_queries(statements)
    assert data, "Endpoint tidak menjalankan query data apa pun."

    for table in ("broker_flow", "broker_activity", "prices"):
        hits = [sql for sql in data if f"FROM {table}" in sql]
        assert len(hits) == 1, f"{table} harus dibaca sekali secara bulk, ditemukan {len(hits)}: {hits}"

    # Bulk read memakai `ticker = ANY(...)`; pola `ticker = %(...)` berarti N+1.
    per_ticker = [sql for sql in data if re.search(r"ticker\s*=\s*%\(ticker", sql)]
    assert not per_ticker, f"Terdeteksi query per-ticker: {per_ticker}"

    # 3 tabel inti + maksimal 3 query konteks lain (mis. foreign flow/index).
    assert len(data) <= 6, f"Terlalu banyak query data ({len(data)}): {data}"


def test_screener_v2_uses_batched_queries(cold_cache):
    with capture_sql() as statements:
        resp = client.get(
            f"/api/bandar/screener-v2?universe_mode=lq45&window_days=20&tickers={TICKERS}"
        )

    assert resp.status_code == 200
    assert resp.json()["data"]
    _assert_batched(statements)


def test_confluence_screener_uses_batched_queries_and_cache(cold_cache):
    url = f"/api/signal/confluence-screener?universe_mode=lq45&window_days=20&tickers={TICKERS}"

    with capture_sql() as first_statements:
        resp = client.get(url)
    assert resp.status_code == 200
    assert resp.json()["data"]
    _assert_batched(first_statements)

    # Request kedua harus dilayani cache: nol query data.
    with capture_sql() as second_statements:
        cached = client.get(url)
    assert cached.status_code == 200
    assert _data_queries(second_statements) == []
