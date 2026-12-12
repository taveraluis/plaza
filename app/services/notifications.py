import json
import logging

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import BUSINESS_ROLES, InAppNotice, Order, PushSubscription, User

logger = logging.getLogger(__name__)

PUSH_UNAVAILABLE = (
    "No se pudieron entregar notificaciones en este navegador. Los pedidos siguen en esta página."
)
PUSH_FAILED = "No se pudo entregar una notificación de un pedido. Revisa Pedidos."

STATUS_ES = {
    "pending": "pendiente",
    "approved": "aprobado",
    "ready": "listo para recoger",
    "fulfilled": "entregado",
    "cancelled": "cancelado",
}


def remember_notice(db: Session, user_id: int, message: str) -> None:
    existing = (
        db.query(InAppNotice)
        .filter(
            InAppNotice.user_id == user_id,
            InAppNotice.dismissed.is_(False),
            InAppNotice.message == message,
        )
        .first()
    )
    if existing:
        return
    db.add(InAppNotice(user_id=user_id, message=message))


def order_recipients(db: Session, order: Order) -> list[User]:
    users = {order.buying_user_id: db.get(User, order.buying_user_id)}
    staff = (
        db.query(User)
        .filter(
            User.business_id == order.selling_business_id,
            User.is_active.is_(True),
            User.business_role.in_(BUSINESS_ROLES),
        )
        .all()
    )
    for person in staff:
        users[person.id] = person
    return [person for person in users.values() if person and person.is_active]


def notify_order(db: Session, order: Order, event: str) -> None:
    status = STATUS_ES.get(order.status, order.status)
    if event == "created":
        title = f"Nuevo pedido #{order.public_ref}"
        body = f"Pedido #{order.public_ref} por ${order.total}."
    else:
        title = f"Pedido #{order.public_ref}"
        body = f"El pedido #{order.public_ref} está {status}."
    payload = json.dumps({"title": title, "body": body, "url": "/orders"})
    settings = get_settings()
    recipients = order_recipients(db, order)
    if not settings.vapid_private_key or not settings.vapid_public_key:
        return
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        logger.exception("pywebpush is not installed")
        for person in recipients:
            remember_notice(db, person.id, PUSH_FAILED)
        db.commit()
        return

    for person in recipients:
        subs = db.query(PushSubscription).filter(PushSubscription.user_id == person.id).all()
        if not subs:
            continue
        for sub in subs:
            try:
                webpush(
                    subscription_info={
                        "endpoint": sub.endpoint,
                        "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
                    },
                    data=payload,
                    vapid_private_key=settings.vapid_private_key,
                    vapid_claims={"sub": settings.vapid_subject},
                )
            except WebPushException as exc:
                status_code = getattr(getattr(exc, "response", None), "status_code", None)
                if status_code in {404, 410}:
                    db.delete(sub)
                remember_notice(db, person.id, PUSH_FAILED)
                logger.warning("Push failed for user %s: %s", person.id, exc)
            except Exception:
                remember_notice(db, person.id, PUSH_FAILED)
                logger.exception("Push failed for user %s", person.id)
    db.commit()
