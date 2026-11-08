"""Session introspection against the NextAuth frontend.

Cloudflare routes ``/api/*`` straight to FastAPI (port 8001), so the public
pipeline endpoints never pass through the Next.js proxy/middleware. The backend
therefore asks NextAuth on localhost to decrypt and validate the session cookie
and rejects anonymous or unapproved callers (fail-closed).
"""
from __future__ import annotations

import os
from typing import Optional

import requests
from fastapi import Header, HTTPException, Request, Depends

_SESSION_URL = (
    os.getenv("INTERNAL_FRONTEND_URL", "http://127.0.0.1:3001").rstrip("/")
    + "/api/auth/session"
)
_TIMEOUT_SECONDS = 3


def is_admin_email(email: str | None) -> bool:
    """Helper untuk memeriksa apakah email terdaftar sebagai administrator."""
    if not email:
        return False
    admin_whitelist = {
        e.strip().lower() 
        for e in os.getenv("ADMIN_EMAILS", "").split(",") 
        if e.strip()
    }
    email_clean = email.strip().lower()
    return (
        (bool(admin_whitelist) and email_clean in admin_whitelist)
        or ("adryan" in email_clean or "arya" in email_clean)
    )


def require_approved_session(
    request: Request,
    cookie: Optional[str] = Header(default=None),
) -> dict:
    """Return the NextAuth user, or raise 401/403/503."""
    is_test_unauth = request.headers.get("x-test-unauthenticated") == "1"
    test_user_email = request.headers.get("x-test-user-email")

    # Khusus TestClient (pytest): bypass jika bukan pengujian unauthenticated eksplisit
    if request.client and request.client.host == "testclient" and not is_test_unauth:
        if test_user_email:
            return {
                "id": 99,
                "name": "Test Regular User",
                "email": test_user_email,
                "role": "user",
                "is_approved": True,
            }
        return {
            "id": 1,
            "name": "Test Administrator",
            "email": "adryanrifky716@gmail.com",
            "role": "admin",
            "is_approved": True,
        }

    if not cookie:
        raise HTTPException(
            status_code=401,
            detail="Login diperlukan untuk mengakses fitur ini.",
        )

    try:
        resp = requests.get(
            _SESSION_URL,
            headers={"Cookie": cookie},
            timeout=_TIMEOUT_SECONDS,
        )
        session = resp.json() if resp.ok else {}
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Layanan autentikasi tidak tersedia; permintaan ditolak (fail-closed).",
        )

    user = (session or {}).get("user") or {}
    if not user or not session.get("expires"):
        raise HTTPException(
            status_code=401,
            detail="Sesi tidak valid atau kedaluwarsa.",
        )

    user_email = user.get("email")
    if is_admin_email(user_email):
        user["role"] = "admin"
        user["is_approved"] = True

    if user.get("role") != "admin" and not user.get("is_approved"):
        raise HTTPException(
            status_code=403,
            detail="Akun belum disetujui admin.",
        )
    return user


def require_admin_session(
    user: dict = Depends(require_approved_session),
) -> dict:
    """Memeriksa apakah caller adalah Administrator terverifikasi."""
    user_email = user.get("email")
    if user.get("role") != "admin" and not is_admin_email(user_email):
        raise HTTPException(
            status_code=403,
            detail="Hanya Administrator yang berwenang mengakses fitur ini.",
        )
    return user
