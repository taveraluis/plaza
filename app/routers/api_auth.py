from typing import Literal

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.auth import clear_login_cookie, create_token, hash_password, set_login_cookie, verify_password
from app.database import get_db
from app.deps import get_current_user
from app.routers.api_notifications import browser_device, remove_device
from app.models import SystemSettings, User
from app.rate_limit import enforce_auth_rate_limit
from app.schemas import LoginIn, PasswordChangeIn, RegisterIn, TokenOut, UserOut
from app.services.audit import log_event

router = APIRouter(prefix="/api/auth", tags=["Auth"])


@router.post(
    "/register",
    response_model=TokenOut,
    summary="Register a public customer",
    description="Username and password. The first account becomes the platform admin. Shop staff cannot self-register.",
)
def register(payload: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)) -> TokenOut:
    enforce_auth_rate_limit(request)
    if db.query(User).filter(User.username == payload.username).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Ese usuario ya existe.")
    # Serialize bootstrap so two simultaneous signups cannot both become admins.
    db.query(SystemSettings).with_for_update().one()
    is_first = db.query(User).first() is None
    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        is_platform_admin=is_first,
        preferred_contact_type=payload.preferred_contact_type,
        preferred_contact_value=payload.preferred_contact_value,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    unlink_previous_browser(request, response, db, user)
    token = create_token(user.id)
    set_login_cookie(response, token)
    return TokenOut(access_token=token)


@router.post("/login", response_model=TokenOut, summary="Log in")
def login(payload: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> TokenOut:
    enforce_auth_rate_limit(request)
    user = db.query(User).filter(User.username == payload.username).first()
    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuario o contraseña incorrectos.")
    unlink_previous_browser(request, response, db, user)
    token = create_token(user.id)
    set_login_cookie(response, token)
    return TokenOut(access_token=token)


def unlink_previous_browser(request, response, db, user):
    device = browser_device(request, db)
    if device and device.user_id != user.id:
        remove_device(db, device)
        db.commit()
        response.delete_cookie("plaza_device")


@router.post("/logout", summary="Log out")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    device = browser_device(request, db)
    if device:
        remove_device(db, device)
        db.commit()
    response.delete_cookie("plaza_device")
    clear_login_cookie(response)
    return {"ok": True}


@router.get("/me", response_model=UserOut, summary="Current user")
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.post("/password", summary="Change your password")
def change_password(
    payload: PasswordChangeIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La contraseña actual no es correcta.")
    if payload.new_password != payload.new_password_confirm:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La confirmación no coincide con la nueva contraseña.")
    if payload.new_password == payload.current_password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Elige una contraseña distinta a la actual.")
    user.password_hash = hash_password(payload.new_password)
    log_event(db, user, "user.password_change", "user", user.id)
    db.commit()
    return {"ok": True}


class ContactIn(BaseModel):
    preferred_contact_type: Literal["phone", "whatsapp", "sms", "email", "other"]
    preferred_contact_value: str = Field(max_length=255)


@router.patch("/contact")
def contact(payload: ContactIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    value = payload.preferred_contact_value.strip()
    if not value:
        raise HTTPException(400, "Escribe tu dato de contacto.")
    user.preferred_contact_type = payload.preferred_contact_type
    user.preferred_contact_value = value
    db.commit()
    return {"ok": True}
