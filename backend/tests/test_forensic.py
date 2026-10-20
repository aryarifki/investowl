"""Test Foreign Exodus Radar Endpoint."""
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_foreign_exodus_radar_endpoint():
    """Verify Foreign Exodus Radar returns correct structure and calculations."""
    resp = client.get("/api/forensic/foreign-exodus?days=45")
    assert resp.status_code == 200
    data = resp.json()

    # Schema validation
    assert "market_state" in data
    assert data["market_state"] in ["NORMAL", "WARNING", "CRASH", "BOTTOMING", "RECOVERY_TESTING", "CONFIRMED_BOTTOM"]
    assert "ihsg_current" in data
    assert isinstance(data["ihsg_current"], (int, float))
    assert "ihsg_change_pct" in data
    assert isinstance(data["ihsg_change_pct"], (int, float))

    # Timeline validation
    assert "timeline" in data
    assert isinstance(data["timeline"], list)
    assert len(data["timeline"]) > 0

    first_item = data["timeline"][0]
    assert "date" in first_item
    assert "ihsg_close" in first_item
    assert "daily_flow" in first_item
    assert "cumulative_flow" in first_item
    assert "market_state" in first_item
    assert first_item["market_state"] in ["NORMAL", "WARNING", "CRASH", "BOTTOMING", "RECOVERY_TESTING", "CONFIRMED_BOTTOM"]

    # Culprit brokers validation
    assert "culprit_brokers" in data
    assert isinstance(data["culprit_brokers"], list)
    assert len(data["culprit_brokers"]) <= 5

    if len(data["culprit_brokers"]) > 0:
        first_broker = data["culprit_brokers"][0]
        assert "broker_code" in first_broker
        assert "broker_name" in first_broker
        assert "net_sell_idr" in first_broker
        assert first_broker["net_sell_idr"] <= 0

    # Specifically test MSCI crash date 2026-10-02 (true value-weighted outflow)
    oct2_rows = [p for p in data["timeline"] if p["date"] == "2026-10-02"]
    if oct2_rows:
        oct2 = oct2_rows[0]
        assert oct2["daily_flow"] < 0
        assert oct2["daily_flow"] <= -1.0e12  # True value-weighted outflow in Trillions IDR
        assert oct2["cumulative_flow"] < 0


def test_evaluate_market_state_unit_logic():
    """Unit test individual state machine transitions for v3.1 algorithm."""
    from routers.forensic import _evaluate_market_state

    # 1. Empty timeline -> NORMAL
    assert _evaluate_market_state([]) == "NORMAL"

    # 2. Normal market flow
    timeline_normal = [
        {"daily_flow": 200e9, "ihsg_close": 7000.0},
        {"daily_flow": -100e9, "ihsg_close": 7010.0},
        {"daily_flow": 300e9, "ihsg_close": 7020.0},
    ]
    assert _evaluate_market_state(timeline_normal) == "NORMAL"

    # 3. Crash followed by weak noise (+0.1T, +0.2T) -> must reject bottoming and remain CRASH
    timeline_noise = [
        {"daily_flow": -3.0e12, "ihsg_close": 6000.0},  # CRASH (-3.0T single day <= -2.5T)
        {"daily_flow": -1.0e12, "ihsg_close": 5900.0},  # CRASH continues
        {"daily_flow": 0.1e12, "ihsg_close": 5850.0},   # noise buyback 1
        {"daily_flow": 0.2e12, "ihsg_close": 5800.0},   # noise buyback 2 (fails conviction 300B)
    ]
    assert _evaluate_market_state(timeline_noise) == "CRASH"

    # 4. Crash followed by Climactic Whale Absorption (+0.35T, +1.25T) -> BOTTOMING
    timeline_climactic = [
        {"daily_flow": -3.5e12, "ihsg_close": 6036.0},  # Massive crash
        {"daily_flow": -0.5e12, "ihsg_close": 6093.0},  # Continued selling
        {"daily_flow": 0.35e12, "ihsg_close": 5863.0},  # Day 1 (+0.35T >= 300B)
        {"daily_flow": 1.25e12, "ihsg_close": 5185.0},  # Day 2 (+1.25T climactic absorption >= 1.20T)
    ]
    assert _evaluate_market_state(timeline_climactic) == "BOTTOMING"

    # 5. False Bottom: Climactic Absorption followed by Break Support (-3.6%) -> Returns to CRASH!
    timeline_false_bottom = [
        {"daily_flow": -3.5e12, "ihsg_close": 6036.0},
        {"daily_flow": 0.35e12, "ihsg_close": 5863.0},
        {"daily_flow": 1.25e12, "ihsg_close": 5185.11}, # BOTTOMING
        {"daily_flow": 0.20e12, "ihsg_close": 4996.61}, # Break support > 2% -> FALSE BOTTOM!
    ]
    assert _evaluate_market_state(timeline_false_bottom) == "CRASH"
    assert timeline_false_bottom[2]["market_state"] == "BOTTOMING"
    assert timeline_false_bottom[3]["market_state"] == "CRASH"

    # 6. Slow Bleed Crisis: 3-day cumulative outflow <= -3.0T triggers CRASH
    timeline_slow_bleed = [
        {"daily_flow": -1.1e12, "ihsg_close": 6100.0},
        {"daily_flow": -0.9e12, "ihsg_close": 6050.0},
        {"daily_flow": -1.2e12, "ihsg_close": 6000.0},  # Sum 3-day = -3.2T <= -3.0T -> CRASH!
    ]
    assert _evaluate_market_state(timeline_slow_bleed) == "CRASH"

    # 7. Successful Recovery Testing -> CONFIRMED_BOTTOM
    # P0-2: ambang pemulihan = max(1,0 T, 60% inflow 5-hari terbaik) -> 1,0 T di sini.
    timeline_confirmed = [
        {"daily_flow": -3.0e12, "ihsg_close": 6000.0},   # CRASH (-3.0T)
        {"daily_flow": 0.4e12, "ihsg_close": 5950.0},   # Day 1
        {"daily_flow": 0.5e12, "ihsg_close": 5980.0},   # Day 2 -> BOTTOMING
        {"daily_flow": 0.25e12, "ihsg_close": 6000.0},  # Recovery Day 1 (RECOVERY_TESTING)
        {"daily_flow": 0.25e12, "ihsg_close": 6020.0},  # Recovery Day 2 (RECOVERY_TESTING)
        {"daily_flow": 0.25e12, "ihsg_close": 6030.0},  # Recovery Day 3 (RECOVERY_TESTING)
        {"daily_flow": 0.25e12, "ihsg_close": 6040.0},  # Recovery Day 4 (RECOVERY_TESTING)
        {"daily_flow": 0.25e12, "ihsg_close": 6050.0},  # Day 5: 1,25 T >= 1,0 T -> CONFIRMED_BOTTOM
    ]
    assert _evaluate_market_state(timeline_confirmed) == "CONFIRMED_BOTTOM"
    assert timeline_confirmed[2]["market_state"] == "BOTTOMING"
    assert timeline_confirmed[3]["market_state"] == "RECOVERY_TESTING"
    assert timeline_confirmed[7]["market_state"] == "CONFIRMED_BOTTOM"

    # 8. Arus pemulihan terlalu tipis (0,1 T/hari = 0,5 T < floor 1,0 T) -> CRASH
    timeline_weak_recovery = [dict(row) for row in timeline_confirmed[:3]] + [
        {"daily_flow": 0.1e12, "ihsg_close": 6000.0 + i * 10} for i in range(5)
    ]
    assert _evaluate_market_state(timeline_weak_recovery) == "CRASH"
    assert not any(r["market_state"] == "CONFIRMED_BOTTOM" for r in timeline_weak_recovery)


def test_refresh_forensic_cache_endpoint():
    """Verify POST /api/forensic/refresh clears the cache and returns 200."""
    resp = client.post("/api/forensic/refresh")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"




def test_exodus_lookback_limit_modes():
    """Hybrid butuh histori penuh; absolute mempertahankan window lama."""
    from routers.forensic import _exodus_lookback_limit

    assert _exodus_lookback_limit(45, "absolute") == 45
    assert _exodus_lookback_limit(90, "  ABSOLUTE ") == 90
    assert _exodus_lookback_limit(45, "hybrid_p5_p15") == 5000
    assert _exodus_lookback_limit(45, "mode_tak_dikenal") == 45
