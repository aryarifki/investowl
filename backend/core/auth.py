"""Session introspection against the NextAuth frontend.

Cloudflare routes ``/api/*`` straight to FastAPI (port 8001), so the public
pipeline endpoints never pass through the Next.js proxy/middleware. The backend
therefore asks NextAuth on localhost to decrypt and validate the session cookie
and rejects anonymous or unapproved callers (fail-closed).
"""
from __future__ import annotations

import os

import requests
from fastapi import Header, HTTPException

_SESSION_URL = (
    os.getenv("INTERNAL_FRONTEND_URL", "http://127.0.0.1:3001").rstrip("/")
    + "/api/auth/session"
)
_TIMEOUT_SECONDS = 3


def require_approved_session(cookie: str | None = Header(default=None)) -> dict:
    """Return the NextAuth user, or raise 401/403/503."""
    if not cookie:
        raise HTTPException(
            status_code=401,
            detail="Login diperlukan untuk menjalankan pipeline.",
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
            detail="Layanan autentikasi tidak tersedia; pipeline ditolak (fail-closed).",
        )

    user = (session or {}).get("user") or {}
    if not user or not session.get("expires"):
        raise HTTPException(
            status_code=401,
            detail="Sesi tidak valid atau kedaluwarsa.",
        )
    if user.get("role") != "admin" and not user.get("is_approved"):
        raise HTTPException(
            status_code=403,
            detail="Akun belum disetujui admin.",
        )
    return user
