import json
import os
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func
from sqlalchemy.orm import Session
from database import get_db
import models
import schemas

# KITA GANTI PREFIX MENJADI /users AGAR TIDAK DIBJAK CLOUDFLARE
router = APIRouter(prefix="/users", tags=["users"])

@router.post("/sync", response_model=schemas.UserRead)
def sync_user(user_req: schemas.UserSyncRequest, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == user_req.email).first()
    
    if not user:
        # Pengecekan admin: jika ADMIN_EMAILS disetel di .env, gunakan whitelist presisi.
        # Fallback kompatibilitas otomatis jika env belum disetel agar tidak lock out.
        admin_whitelist = {
            e.strip().lower() 
            for e in os.getenv("ADMIN_EMAILS", "").split(",") 
            if e.strip()
        }
        
        email_clean = user_req.email.strip().lower()
        if admin_whitelist:
            is_owner = email_clean in admin_whitelist
        else:
            is_owner = "adryan" in email_clean or "arya" in email_clean
        
        user = models.User(
            email=user_req.email,
            name=user_req.name,
            image=user_req.image,
            provider=user_req.provider,
            role="admin" if is_owner else "user",
            is_approved=True if is_owner else False  # Non-admin accounts require admin approval
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        
    return user

@router.get("", response_model=list[schemas.UserRead])
@router.get("/", response_model=list[schemas.UserRead])
def get_users(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return db.query(models.User).order_by(models.User.created_at.desc()).all()

@router.patch("/{user_id}/approve", response_model=schemas.UserRead)
def approve_user(user_id: int, approval: schemas.UserApprovalRequest, response: Response, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User tidak ditemukan")
        
    user.is_approved = approval.is_approved
    db.commit()
    db.refresh(user)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return user

@router.delete("/{user_id}")
def delete_user(user_id: int, response: Response, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User tidak ditemukan")
    if user.role == "admin":
        raise HTTPException(status_code=400, detail="Akun Administrator tidak dapat dihapus")
    db.delete(user)
    db.commit()
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return {"status": "ok", "message": f"User {user.email} berhasil dihapus"}

@router.get("/{email}/watchlist")
def get_user_watchlist(email: str, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == email).first()
    if not user or not user.watchlist:
        return {"watchlist": []}
    try:
        data = json.loads(user.watchlist)
        return {"watchlist": data if isinstance(data, list) else []}
    except Exception:
        return {"watchlist": []}

@router.put("/{email}/watchlist")
def update_user_watchlist(email: str, payload: schemas.UserWatchlistUpdate, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="User tidak ditemukan")
    user.watchlist = json.dumps(payload.watchlist)
    db.commit()
    return {"status": "ok", "watchlist": payload.watchlist}


AUTH_GATE_SETTING_KEY = "require_login_full_feature"

def _get_auth_gate_value(db: Session) -> bool:
    try:
        from main import redis_client
        if redis_client:
            cached = redis_client.get(f"setting:{AUTH_GATE_SETTING_KEY}")
            if cached is not None:
                return str(cached).lower() in ("1", "true", "yes")
    except Exception:
        pass

    setting = db.query(models.AppSetting).filter(models.AppSetting.key == AUTH_GATE_SETTING_KEY).first()
    if not setting:
        default_val = "true"
        setting = models.AppSetting(key=AUTH_GATE_SETTING_KEY, value=default_val)
        db.add(setting)
        db.commit()
        db.refresh(setting)
        val = True
    else:
        val = setting.value.lower() in ("1", "true", "yes")

    try:
        from main import redis_client
        if redis_client:
            redis_client.set(f"setting:{AUTH_GATE_SETTING_KEY}", "true" if val else "false")
    except Exception:
        pass

    return val

@router.get("/settings/auth-gate", response_model=schemas.AuthGateStatus)
def get_auth_gate(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return schemas.AuthGateStatus(require_login_full_feature=_get_auth_gate_value(db))

@router.patch("/settings/auth-gate", response_model=schemas.AuthGateStatus)
def update_auth_gate(payload: schemas.AuthGateUpdateRequest, response: Response, db: Session = Depends(get_db)):
    if payload.admin_email and payload.admin_email.strip():
        email_clean = payload.admin_email.strip().lower()
        admin_whitelist = {
            e.strip().lower() 
            for e in os.getenv("ADMIN_EMAILS", "").split(",") 
            if e.strip()
        }
        
        is_admin = False
        if email_clean in admin_whitelist:
            is_admin = True
        else:
            admin_user = db.query(models.User).filter(func.lower(models.User.email) == email_clean).first()
            if admin_user and admin_user.role == "admin":
                is_admin = True
                
        if not is_admin:
            raise HTTPException(status_code=403, detail="Hanya Administrator yang berwenang mengubah pengaturan ini.")

    setting = db.query(models.AppSetting).filter(models.AppSetting.key == AUTH_GATE_SETTING_KEY).first()
    str_val = "true" if payload.require_login_full_feature else "false"
    if not setting:
        setting = models.AppSetting(key=AUTH_GATE_SETTING_KEY, value=str_val)
        db.add(setting)
    else:
        setting.value = str_val
        from datetime import datetime
        setting.updated_at = datetime.utcnow()
    
    db.commit()
    
    try:
        from main import redis_client
        if redis_client:
            redis_client.set(f"setting:{AUTH_GATE_SETTING_KEY}", str_val)
    except Exception:
        pass

    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return schemas.AuthGateStatus(require_login_full_feature=payload.require_login_full_feature)

