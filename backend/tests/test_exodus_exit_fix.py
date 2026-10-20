"""Unit test P0-3 — exit CRASH pada Foreign Exodus state machine.

Skenario sintetis, tanpa DB:
  1. Latch CRASH dilepas tepat setelah 8 sesi tanpa trigger & tanpa low baru.
  2. Selama harga masih mencetak low baru, CRASH tidak boleh dilepas.
  3. Recovery gagal (harga < low episode x 0,98) -> kembali CRASH.
  4. Flag EXODUS_EXIT_FIX=false mengembalikan perilaku latch lama.

Jalankan:
    cd /root/investowl/backend && ./venv/bin/python -m pytest tests/test_exodus_exit_fix.py -v
"""
from __future__ import annotations

from routers.forensic import _evaluate_market_state

TRIGGER = -5.0e12  # <= CRASH_1D_THRESHOLD (-2,5 T)


def _tl(flows, prices, start_day: int = 1):
    return [
        {"date": f"2026-01-{start_day + i:02d}", "ihsg_close": float(p), "daily_flow": float(f)}
        for i, (f, p) in enumerate(zip(flows, prices))
    ]


def _prefix_states(flows, prices):
    tl = _tl(flows, prices)
    return [_evaluate_market_state(tl[: i + 1]) for i in range(len(tl))]


def test_exit_after_eight_quiet_sessions():
    """Trigger 3-hari mereda di sesi ke-3; 8 sesi tenang setelahnya -> WARNING.

    Catatan: trigger hari tunggal (-5 T) masih membuat f3 <= -3 T pada 2 sesi
    berikutnya, sehingga hitungan "quiet" baru mulai di sesi ke-3.
    """
    flows = [TRIGGER] + [0.0] * 15
    prices = [1000.0] + [1000.0 + 5 * i for i in range(1, 16)]
    st = _prefix_states(flows, prices)

    assert st[0] == "CRASH"
    assert st[9] == "CRASH", "7 sesi tenang belum cukup"
    assert st[10] == "WARNING", "8 sesi tanpa trigger & low baru harus keluar dari CRASH"


def test_no_exit_while_printing_new_lows():
    """Harga terus membuat low baru -> CRASH tetap (bukan timeout buta)."""
    flows = [TRIGGER] + [0.0] * 20
    prices = [1000.0 - 5 * i for i in range(0, 21)]
    st = _prefix_states(flows, prices)
    assert set(st) == {"CRASH"}


def test_reentry_after_failed_recovery():
    """Setelah keluar ke WARNING, tembus low episode > 2% -> CRASH lagi."""
    flows = [TRIGGER] + [0.0] * 12
    prices = [1000.0] + [1005.0 + 5 * i for i in range(0, 10)] + [970.0, 968.0]
    st = _prefix_states(flows, prices)

    assert st[10] == "WARNING", "exit terjadi setelah 8 sesi tenang"
    assert st[11] == "CRASH", "harga < low episode x 0,98 harus memicu re-entry CRASH"


def test_flag_off_keeps_old_latch(monkeypatch):
    """Rollback: flag false -> CRASH terkunci seperti perilaku lama."""
    monkeypatch.setenv("FLAG_EXODUS_EXIT_FIX", "0")
    flows = [TRIGGER] + [0.0] * 20
    prices = [1000.0] + [1000.0 + 5 * i for i in range(1, 21)]
    st = _prefix_states(flows, prices)
    assert set(st) == {"CRASH"}


def test_flag_on_from_config_file():
    """Default (tanpa override env) membaca config/feature_flags.yaml -> true."""
    from core.feature_flags import get_flag, load_flags

    assert load_flags().get("EXODUS_EXIT_FIX") is True
    assert get_flag("EXODUS_EXIT_FIX", False) is True
