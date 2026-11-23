"""SQLAlchemy engine & session management."""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from config import settings

# Dioptimasi untuk menghemat RAM idle kontainer:
# pool_size diperkecil dari 10 ke 3, pool_recycle dari 3600 ke 300s, max_overflow 5
engine = create_engine(
    settings.DATABASE_URL, 
    pool_pre_ping=True, 
    pool_size=3, 
    max_overflow=5,
    pool_recycle=300,
    pool_timeout=20
)

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI dependency — one session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
