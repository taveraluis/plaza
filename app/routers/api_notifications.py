import jwt
from fastapi import APIRouter, Depends, Response, Request, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.deps import get_current_user
from app.models import Alert, InAppNotice, PushDelivery, PushMute, PushSubscription, User
from app.services.notifications import CATEGORIES, SELLER_CATEGORIES, PUSH_UNAVAILABLE, inbox, remember_notice
from app.services.delivery import supported_endpoint

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


class SubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=8, max_length=2000)
    keys: dict[str, str]


class Renewal(SubscriptionIn):
    previous: str


class PublicKeyOut(BaseModel):
    public_key: str


@router.get("/vapid-public-key", response_model=PublicKeyOut, summary="Public key for the browser push subscription")
def vapid_public_key() -> PublicKeyOut:
    return PublicKeyOut(public_key=get_settings().vapid_public_key)


@router.put("/subscription", summary="Save this browser's push subscription for the current user")
def save_subscription(
    payload: SubscriptionIn,
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    p256dh = payload.keys.get("p256dh") or ""
    auth = payload.keys.get("auth") or ""
    if not supported_endpoint(payload.endpoint):
        raise HTTPException(400, "El servicio de notificaciones de este navegador no es compatible.")
    if not p256dh or not auth or max(len(p256dh), len(auth)) > 255:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Subscription keys are required.")
    row = db.query(PushSubscription).filter(PushSubscription.endpoint == payload.endpoint).first()
    if row and row.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That subscription belongs to another account.")
    previous = current_device(request, db, user)
    if previous and previous != row:
        remove_device(db, previous)
    if not row:
        row = PushSubscription(user_id=user.id, endpoint=payload.endpoint, p256dh=p256dh, auth=auth)
        db.add(row)
    else:
        row.p256dh = p256dh
        row.auth = auth
    db.commit()
    token = jwt.encode({"device": row.id, "owner": user.id}, get_settings().secret_key, algorithm="HS256")
    response.set_cookie("plaza_device", token, httponly=True, secure=get_settings().cookie_secure,
                        samesite="lax", max_age=31536000)
    return {"ok": True, "id": row.id}


@router.delete("/subscription", summary="Remove the current user's push subscription")
def delete_subscription(
    endpoint: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    row = db.query(PushSubscription).filter(PushSubscription.endpoint == endpoint).first()
    if not row or row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Subscription not found.")
    remove_device(db, row)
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


def browser_device(request, db):
    try:
        value = jwt.decode(request.cookies.get("plaza_device", ""), get_settings().secret_key, algorithms=["HS256"])
        return db.query(PushSubscription).filter_by(id=value["device"], user_id=value["owner"]).first()
    except (jwt.PyJWTError, KeyError):
        return None


def current_device(request, db, user):
    device = browser_device(request, db)
    return device if device and user and device.user_id == user.id else None


def remove_device(db, device):
    db.query(PushDelivery).filter_by(subscription_id=device.id).delete()
    db.delete(device)


@router.delete("/devices/{device_id}")
def revoke_device(device_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    device = db.query(PushSubscription).filter_by(id=device_id, user_id=user.id).first()
    if not device:
        raise HTTPException(404, "Dispositivo no encontrado.")
    remove_device(db, device)
    db.commit()
    return {"ok": True}


@router.put("/preferences/{category}")
def preference(category: str, enabled: bool, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if category not in CATEGORIES and not (user.is_business_manager and category in SELLER_CATEGORIES):
        raise HTTPException(404, "Categoría no disponible.")
    mute = db.get(PushMute, (user.id, category))
    if enabled and mute:
        db.delete(mute)
    elif not enabled and not mute:
        db.add(PushMute(user_id=user.id, category=category))
    db.commit()
    return {"ok": True}


@router.get("/unread")
def unread(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"count": inbox(db, user).filter_by(unread=True).count()}


@router.post("/read")
def mark_read(alert_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = inbox(db, user)
    if alert_id is not None:
        query = query.filter(Alert.id == alert_id)
    query.update({"unread": False})
    db.commit()
    return {"ok": True}


@router.put("/renew")
def renew(payload: Renewal, request: Request, response: Response, db: Session = Depends(get_db),
          user: User = Depends(get_current_user)):
    device = current_device(request, db, user)
    if not device or device.endpoint != payload.previous:
        raise HTTPException(404, "Dispositivo no encontrado.")
    return save_subscription(payload, response, request, db, user)
