from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.database import get_db
from app.deps import get_platform_admin
from app.models import AuditLog, Order, User
from app.schemas import AuditOut, SettingsOut, SettingsUpdateIn, UserOut, UserUpdateIn
from app.services.audit import log_event
from app.services.orders import settings_row

router = APIRouter(prefix="/api/admin", tags=["Admin"])


@router.get("/settings", response_model=SettingsOut)
def get_settings(db: Session = Depends(get_db), _: User = Depends(get_platform_admin)) -> SettingsOut:
    return settings_row(db)


@router.patch("/settings", response_model=SettingsOut)
def update_settings(
    payload: SettingsUpdateIn, db: Session = Depends(get_db), admin: User = Depends(get_platform_admin)
) -> SettingsOut:
    row = settings_row(db)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    log_event(db, admin, "settings.update", "settings", row.id)
    db.commit()
    db.refresh(row)
    return row


@router.get("/audit", response_model=list[AuditOut])
def list_audit(db: Session = Depends(get_db), _: User = Depends(get_platform_admin)) -> list[AuditLog]:
    return db.query(AuditLog).order_by(AuditLog.id.desc()).limit(200).all()


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, payload: UserUpdateIn, db: Session = Depends(get_db), admin: User = Depends(get_platform_admin)
) -> User:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    data = payload.model_dump(exclude_unset=True)
    password = data.pop("password", None)
    if password:
        user.password_hash = hash_password(password)
    for key, value in data.items():
        setattr(user, key, value)
    if user.id == admin.id and user.is_platform_admin is False:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Do not remove your own platform admin flag.")
    db.commit()
    db.refresh(user)
    return user


@router.delete("/users/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db), admin: User = Depends(get_platform_admin)) -> dict:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    if user.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Do not delete your own account.")
    if db.query(Order).filter(Order.buying_user_id == user.id).first():
        user.is_active = False
        db.commit()
        return {"ok": True, "deactivated": True, "reason": "User has orders, so the account was deactivated."}
    db.delete(user)
    db.commit()
    return {"ok": True}
