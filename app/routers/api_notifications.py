from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.deps import get_current_user
from app.models import InAppNotice, PushSubscription, User
from app.services.notifications import PUSH_UNAVAILABLE, remember_notice

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


class SubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=8)
    keys: dict[str, str]


class PublicKeyOut(BaseModel):
    public_key: str


@router.get("/vapid-public-key", response_model=PublicKeyOut, summary="Public key for the browser push subscription")
def vapid_public_key() -> PublicKeyOut:
    return PublicKeyOut(public_key=get_settings().vapid_public_key)


@router.put("/subscription", summary="Save this browser's push subscription for the current user")
def save_subscription(
    payload: SubscriptionIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    p256dh = payload.keys.get("p256dh") or ""
    auth = payload.keys.get("auth") or ""
    if not p256dh or not auth:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Subscription keys are required.")
    row = db.query(PushSubscription).filter(PushSubscription.endpoint == payload.endpoint).first()
    if row and row.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That subscription belongs to another account.")
    if not row:
        row = PushSubscription(user_id=user.id, endpoint=payload.endpoint, p256dh=p256dh, auth=auth)
        db.add(row)
    else:
        row.p256dh = p256dh
        row.auth = auth
    db.commit()
    return {"ok": True}


@router.delete("/subscription", summary="Remove the current user's push subscription")
def delete_subscription(
    endpoint: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    row = db.query(PushSubscription).filter(PushSubscription.endpoint == endpoint).first()
    if not row or row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Subscription not found.")
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.post("/unavailable", summary="Record that this browser cannot receive push")
def unavailable(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    remember_notice(db, user.id, PUSH_UNAVAILABLE)
    db.commit()
    return {"ok": True}


@router.post("/notices/{notice_id}/dismiss", summary="Hide one in-app notice")
def dismiss_notice(
    notice_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    notice = db.get(InAppNotice, notice_id)
    if not notice or notice.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notice not found.")
    notice.dismissed = True
    db.commit()
    return {"ok": True}
