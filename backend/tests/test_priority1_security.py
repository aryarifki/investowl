"""
Security verification tests for Priority 1 Fixes (InvestOwl Backend):
1. Enforcement of require_admin_session on /api/users administrative endpoints.
2. Enforcement of require_admin_session on /api/logs/jobs and system diagnostics.
3. Enforcement of require_approved_session on cache purge & IDOR prevention on user watchlist.
4. Ensuring GET /api/users/settings/auth-gate remains accessible for Next.js public checks.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_unauthenticated_users_list_rejected():
    """Memastikan unauthenticated external requests ke GET /api/users ditolak (401)."""
    # 1. Unauthenticated -> 401
    r_unauth = client.get("/api/users", headers={"X-Test-Unauthenticated": "1"})
    assert r_unauth.status_code == 401

    # 2. Regular user (non-admin) -> 403
    r_forbidden = client.get("/api/users", headers={"X-Test-User-Email": "regular_user@example.com"})
    assert r_forbidden.status_code == 403


def test_unauthenticated_jobs_trigger_rejected():
    """Memastikan trigger job eksternal tanpa sesi admin ditolak (401/403)."""
    # 1. Unauthenticated -> 401
    r_run = client.post("/api/logs/jobs/scanner/run", headers={"X-Test-Unauthenticated": "1"})
    assert r_run.status_code == 401

    # 2. Non-admin -> 403
    r_run_forbidden = client.post(
        "/api/logs/jobs/scanner/run",
        headers={"X-Test-User-Email": "regular_user@example.com"}
    )
    assert r_run_forbidden.status_code == 403

    # 3. Clear logs non-admin -> 403
    r_clear = client.delete(
        "/api/logs/clear",
        headers={"X-Test-User-Email": "regular_user@example.com"}
    )
    assert r_clear.status_code == 403


def test_idor_protection_on_watchlist():
    """Memastikan user tidak dapat mengakses atau memodifikasi watchlist user lain (IDOR)."""
    headers_user_a = {"X-Test-User-Email": "user_a@example.com"}

    # User A mencoba membaca watchlist User B -> 403 Forbidden
    r_get = client.get("/api/users/user_b@example.com/watchlist", headers=headers_user_a)
    assert r_get.status_code == 403

    # User A mencoba mengupdate watchlist User B -> 403 Forbidden
    r_put = client.put(
        "/api/users/user_b@example.com/watchlist",
        headers=headers_user_a,
        json={"watchlist": ["BBCA", "BBRI"]}
    )
    assert r_put.status_code == 403

    # User A mengakses watchlist miliknya sendiri -> 200 OK
    r_own = client.get("/api/users/user_a@example.com/watchlist", headers=headers_user_a)
    assert r_own.status_code == 200


def test_auth_gate_public_read_preserved():
    """Memastikan GET /api/users/settings/auth-gate tetap dapat dibaca secara publik (200)."""
    r = client.get("/api/users/settings/auth-gate")
    assert r.status_code == 200
    assert "require_login_full_feature" in r.json()


def test_cache_purge_security():
    """Memastikan unauthenticated external request ke /api/logs/cache/purge ditolak (401)."""
    r_unauth = client.post("/api/logs/cache/purge", headers={"X-Test-Unauthenticated": "1"})
    assert r_unauth.status_code == 401

    # Authenticated user can purge cache -> 200 OK
    r_auth = client.post("/api/logs/cache/purge?pattern=test:*")
    assert r_auth.status_code == 200
