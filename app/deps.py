from fastapi import Cookie, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, joinedload

from app.auth import COOKIE_NAME, decode_token
from app.database import get_db
from app.models import ROLE_ADMIN, User

bearer = HTTPBearer(auto_error=False)


def get_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    plaza_token: str | None = Cookie(default=None, alias=COOKIE_NAME),
) -> str | None:
    if credentials:
        return credentials.credentials
    return plaza_token


def get_current_user_optional(
    db: Session = Depends(get_db),
    token: str | None = Depends(get_token),
) -> User | None:
    if not token:
        return None
    user_id = decode_token(token)
    if not user_id:
        return None
    user = db.query(User).options(joinedload(User.business)).filter(User.id == user_id).first()
    if not user or not user.is_active:
        return None
    return user


def get_current_user(user: User | None = Depends(get_current_user_optional)) -> User:
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Entra a tu cuenta.")
    return user


def get_platform_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_platform_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo administración de la plataforma.")
    return user


def get_business_staff(user: User = Depends(get_current_user)) -> User:
    if not user.business_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Se necesita una cuenta de negocio.")
    return user


def get_business_admin(user: User = Depends(get_business_staff)) -> User:
    if user.business_role != ROLE_ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo administradores del negocio.")
    return user
