"""Unit test P0-4 — kontrak API ml_win_prob: NULL tetap NULL (UI "N/A").

Jalankan:
    cd /root/investowl/backend && ./venv/bin/python -m pytest tests/test_ml_prob_honest_null.py -v
"""
from __future__ import annotations

from routers.signal import _normalize_prob


def test_none_tetap_none():
    """Model tidak tersedia -> JSON null, bukan 0.0."""
    assert _normalize_prob(None) is None


def test_skala_persen_dinormalisasi():
    assert _normalize_prob(64.0) == 0.64
    assert _normalize_prob(100.0) == 1.0


def test_skala_fraksi_dipertahankan():
    assert _normalize_prob(0.55) == 0.55


def test_nol_dari_model_tetap_nol():
    """0.0 adalah output model yang sah — bukan sinyal untuk menampilkan N/A."""
    assert _normalize_prob(0.0) == 0.0
