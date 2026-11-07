"""Pydantic schemas — serialization & validation for API I/O."""
from __future__ import annotations

from datetime import date as date_type
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class PriceBar(BaseModel):
    """One OHLCV row — shape matches TradingView Lightweight Charts."""
    model_config = ConfigDict(from_attributes=True)

    date: date_type
    ticker: str
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    volume: int | None = None


class BrokerFlowRow(BaseModel):
    """Full bandarmology row for one (date, ticker)."""
    model_config = ConfigDict(from_attributes=True)

    date: date_type
    ticker: str

    bandar_signal: str | None = None
    bandar_signal_score: float | None = None
    foreign_signal: str | None = None

    foreign_net_broker: float | None = None
    local_net_broker: float | None = None
    gov_net_broker: float | None = None

    foreign_net_flow: float | None = None
    domestic_net_flow: float | None = None
    total_value: float | None = None

    conclusion_broker: str | None = None
    conclusion_flow: str | None = None

    fetched_at: datetime | None = None


class PriceHistoryResponse(BaseModel):
    """Envelope for GET /api/stocks/{ticker}/history."""
    ticker: str
    count: int
    data: list[PriceBar]

    sort_order: Literal["asc", "desc"] = "asc"

# ══════════════════════════════════════════════════════════
# Broker Flow / Bandarmology Schemas
# ══════════════════════════════════════════════════════════

class BrokerFlowHistoryResponse(BaseModel):
    """Envelope for GET /api/broker-flow/{ticker}/history."""
    ticker: str
    count: int
    data: list[BrokerFlowRow]
    sort_order: Literal["asc", "desc"] = "asc"


class BrokerFlowSummary(BaseModel):
    """Agregat N hari terakhir — untuk overlay grafik & panel statistik."""
    ticker: str
    period_days: int
    trading_days: int

    foreign_net_broker_sum: float
    local_net_broker_sum: float
    gov_net_broker_sum: float
    total_value_sum: float

    foreign_dominance_pct: float

    latest_bandar_signal: str | None
    latest_bandar_signal_score: float | None
    latest_foreign_signal: str | None

    accumulation_days: int
    distribution_days: int

    latest_date: date_type | None


class ErrorResponse(BaseModel):
    detail: str

# ══════════════════════════════════════════════════════════
# Authentication Schemas
# ══════════════════════════════════════════════════════════

class UserBase(BaseModel):
    email: str
    name: str | None = None
    image: str | None = None
    provider: str | None = None

class UserSyncRequest(UserBase):
    pass

class UserApprovalRequest(BaseModel):
    is_approved: bool

class UserRead(UserBase):
    id: int
    role: str
    is_approved: bool
    watchlist: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class UserWatchlistUpdate(BaseModel):
    watchlist: list[str]

class AuthGateStatus(BaseModel):
    require_login_full_feature: bool

class AuthGateUpdateRequest(BaseModel):
    require_login_full_feature: bool
    admin_email: str | None = None


# ══════════════════════════════════════════════════════════
# Broker Whales Tracker Schemas
# ══════════════════════════════════════════════════════════

class WhaleStockItem(BaseModel):
    ticker: str
    net_value: float
    buy_value: float
    sell_value: float
    net_lot: float
    buy_avg_price: float | None = None
    sell_avg_price: float | None = None


class BrokerWhaleListItem(BaseModel):
    broker_code: str
    profile: str
    profile_label: str
    profile_desc: str
    is_smart: bool = False


class BrokerWhalesDetailResponse(BaseModel):
    broker_code: str
    profile: str
    profile_label: str
    profile_desc: str
    is_smart: bool
    period_days: int
    start_date: date_type
    end_date: date_type
    total_buy_value: float
    total_sell_value: float
    total_net_value: float
    top_accumulations: list[WhaleStockItem]
    top_distributions: list[WhaleStockItem]


# ══════════════════════════════════════════════════════════
# Dashboard Nyangkut Schemas
# ══════════════════════════════════════════════════════════

class OwnershipSlice(BaseModel):
    category: str
    pct: float
    color: str
    desc: str


class VolumeNode(BaseModel):
    price: float
    volumePct: float
    isNyangkutZone: bool


class StockOverviewStats(BaseModel):
    marketCap: str
    totalSahamScripless: str
    scriplessPctText: str
    freeFloat: str
    jumlahPemegangSaham: str
    avgSahamRetail: str
    konglo: str


class TrendDataPoint(BaseModel):
    month: str
    val: float


class MetricTrendCard(BaseModel):
    label: str
    value: str
    change: str
    color: str
    points: list[TrendDataPoint]


class NyangkutStockDataResponse(BaseModel):
    ticker: str
    name: str
    currentPrice: float
    avgAccumulationPrice: float
    underwaterPct: float
    estimatedNyangkutPct: float
    isEstimated: bool = False
    totalSid: int
    sidChangeMoM: int
    sidChangePct: float
    rarScore: float
    pbiScore: float
    isHeroBadge: bool
    ownership: list[OwnershipSlice]
    volumeNodes: list[VolumeNode]
    periodDate: str
    updateLagLabel: str
    sparklineSid: list[int]
    overviewStats: StockOverviewStats
    trendCards: list[MetricTrendCard]



class LeaderboardHeroItem(BaseModel):
    rank: int
    ticker: str
    name: str
    pbiScore: float
    rarScore: float
    priceDropPct: float
    sidGrowthMoM: int
    currentPrice: float
    avgAccumulationPrice: float


class NyangkutLeaderboardResponse(BaseModel):
    periodDate: str
    asOf: str
    count: int
    data: list[LeaderboardHeroItem]


class TickerSearchResult(BaseModel):
    ticker: str
    name: str
    sector: str
    isHeroBadge: bool = False
    underwaterPct: float | None = None


