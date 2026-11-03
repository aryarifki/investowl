"""FastAPI entry point — SM Tracker API.

Run locally:
    uvicorn main:app --reload --port 8000
"""
from __future__ import annotations

from contextlib import asynccontextmanager
import redis
import time

from fastapi import FastAPI, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from models import BrokerFlow
from routers import stocks, broker, auth, signal, system, foreign_flow, bandarmology, shareholders, nyangkut, forensic, ownership
from idx_bandarmology.universe import refresh_master_tickers


# Inisialisasi Redis Terpusat untuk Rate Limiting
try:
    redis_client = redis.Redis(
        host=settings.REDIS_HOST, 
        port=settings.REDIS_PORT, 
        db=settings.REDIS_DB, 
        decode_responses=True,
        socket_timeout=2.0,
        socket_connect_timeout=2.0,
    )
    redis_client.ping()
except Exception:
    redis_client = None
    print("[FastAPI Startup] Peringatan: Redis tidak terhubung. Rate limiting nonaktif.")

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        count = refresh_master_tickers(force=False)
        print(f"[FastAPI Startup] Master tickers siap: {count} emiten aktif.")
    except Exception as e:
        print(f"[FastAPI Startup] Gagal memuat master tickers: {e}")
    yield

app = FastAPI(
    title="SM Tracker API",
    description="Backend untuk pelacak saham & bandarmologi IDX (migrasi dari Streamlit).",
    version="1.0.0",
    lifespan=lifespan,
)

# ── GZip Middleware (Mempercepat transfer JSON besar ke frontend) ──
app.add_middleware(GZipMiddleware, minimum_size=1000)

# ── CORS: izinkan Next.js (localhost:3000) mengakses API ──
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
)

def extract_client_ip(request: Request) -> str:
    """Mengekstrak IP asli pengunjung melalui header Cloudflare atau reverse proxy."""
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip and cf_ip.strip():
        return cf_ip.strip()
    
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and forwarded.strip():
        return forwarded.split(",")[0].strip()
        
    real_ip = request.headers.get("x-real-ip")
    if real_ip and real_ip.strip():
        return real_ip.strip()

    if request.client and request.client.host:
        return request.client.host.strip()

    return "127.0.0.1"

# ── Custom Rate Limiting Middleware (Keamanan Anti-Spam/Bot & Real IP Protection) ──
@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    # Bypass rate limiting untuk test client (pytest)
    if request.client and request.client.host == "testclient":
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    path = request.url.path

    # Tentukan batas limit berdasarkan kelompok endpoint
    limit = 0
    group = ""
    
    if path.startswith("/api/users/sync") or path.startswith("/api/v1/auth"):
        limit = 20  # Max 20 req/menit untuk auth/sync
        group = "auth"
    elif any(path.startswith(prefix) for prefix in [
        "/api/bandar", "/api/foreign-flow", "/api/broker-flow", 
        "/api/signal", "/api/forensic", "/api/nyangkut", "/api/stocks",
        "/api/v1/ownership"
    ]):
        limit = 80  # Max 80 req/menit untuk data browsing, mencegah scraping masif
        group = "data"

    if limit > 0 and redis_client:
        try:
            client_ip = extract_client_ip(request)
            key = f"rate_limit:{group}:{client_ip}"
            count = redis_client.incr(key)
            if count == 1:
                redis_client.expire(key, 60)
            if count > limit:
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": f"Rate limit exceeded. Terlalu banyak permintaan pada grup '{group}'. Silakan tunggu 1 menit.",
                        "retry_after": 60
                    },
                    headers={"Retry-After": "60"}
                )
        except Exception as e:
            # Jika Redis mengalami kegagalan sesaat, bypass agar tidak memblokir pengguna normal
            pass

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response

# ── Routers ──
app.include_router(stocks.router, prefix=settings.API_V1_PREFIX)
app.include_router(broker.router, prefix=settings.API_V1_PREFIX)
app.include_router(auth.router, prefix=settings.API_V1_PREFIX)
app.include_router(bandarmology.router)
app.include_router(foreign_flow.router)
app.include_router(signal.router)
app.include_router(system.router)
app.include_router(shareholders.router) 
app.include_router(nyangkut.router)
app.include_router(forensic.router)
app.include_router(ownership.router)

@app.get("/", tags=["Health"])
def root():
    return {"status": "ok", "service": "SM Tracker API", "version": "1.0.0"}

@app.get("/api/health", tags=["Health"])
def health_check(db: Session = Depends(get_db)):
    latest_date = db.query(func.max(BrokerFlow.date)).scalar()
    return {
        "status": "healthy",
        "latest_date": latest_date.isoformat() if latest_date else None
    }
