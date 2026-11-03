from fastapi.testclient import TestClient
from main import app
from database import get_db, SessionLocal
import models

client = TestClient(app)

def test_auth_gate_endpoints():
    # 1. Test GET auth-gate setting
    r = client.get("/api/users/settings/auth-gate")
    assert r.status_code == 200
    data = r.json()
    assert "require_login_full_feature" in data
    original_state = data["require_login_full_feature"]

    # 2. Test PATCH auth-gate setting (toggle state)
    new_state = not original_state
    r_patch = client.patch(
        "/api/users/settings/auth-gate",
        json={"require_login_full_feature": new_state}
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["require_login_full_feature"] == new_state

    # Verify GET reflects the update
    r_verify = client.get("/api/users/settings/auth-gate")
    assert r_verify.status_code == 200
    assert r_verify.json()["require_login_full_feature"] == new_state

    # 3. Restore to original state
    r_restore = client.patch(
        "/api/users/settings/auth-gate",
        json={"require_login_full_feature": original_state}
    )
    assert r_restore.status_code == 200
    assert r_restore.json()["require_login_full_feature"] == original_state

def test_auth_gate_non_admin_forbidden():
    db = SessionLocal()
    try:
        # Create or find a non-admin user
        user = db.query(models.User).filter(models.User.email == "test_guest_regular@example.com").first()
        if not user:
            user = models.User(
                email="test_guest_regular@example.com",
                name="Regular User",
                role="user",
                is_approved=True
            )
            db.add(user)
            db.commit()
            db.refresh(user)

        # Attempt to patch with non-admin email
        r = client.patch(
            "/api/users/settings/auth-gate",
            json={
                "require_login_full_feature": False,
                "admin_email": "test_guest_regular@example.com"
            }
        )
        assert r.status_code == 403
    finally:
        try:
            db.query(models.User).filter(models.User.email == "test_guest_regular@example.com").delete()
            db.commit()
        except Exception:
            pass
        db.close()

def test_default_lookback_in_endpoints():
    # Test foreign flow endpoint default lookback_days = 20
    r_ff = client.get("/api/foreign-flow/BBCA")
    assert r_ff.status_code == 200
    data_ff = r_ff.json()
    assert data_ff.get("lookback_days") == 20

    # Test bandarmology validation default window_days = 20
    r_val = client.get("/api/bandar/validation/BBCA")
    assert r_val.status_code == 200
