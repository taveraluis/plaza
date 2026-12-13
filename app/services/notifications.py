"""Write inbox entries and delivery jobs in the transaction that changed the order."""
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import (
    BUSINESS_ROLES, Alert, InAppNotice, Order, OrderReminder, PushDelivery,
    PushMute, PushSubscription, User,
)

PUSH_UNAVAILABLE = "Este navegador no recibe avisos. Puedes consultar tus notificaciones en Plaza."
CATEGORIES = {
    "orders": "Mis compras y su estado",
    "payments": "Pagos confirmados",
    "commissions": "Encargos y cotizaciones",
    "reminders": "Recordatorios de citas y pedidos",
}
SELLER_CATEGORIES = {
    "sales": "Pedidos recibidos, cambios y cancelaciones",
    "stock": "Pocas existencias",
}


def remember_notice(db: Session, user_id: int, message: str) -> None:
    if not db.query(InAppNotice).filter_by(user_id=user_id, dismissed=False, message=message).first():
        db.add(InAppNotice(user_id=user_id, message=message))


def inbox(db, user):
    return db.query(Alert).filter_by(
        user_id=user.id, business_id=user.business_id if user.is_business_manager else None
    )


def staff(db, business_id):
    return db.query(User).filter(
        User.business_id == business_id, User.is_active.is_(True),
        User.business_role.in_(BUSINESS_ROLES),
    ).all()


def publish(db, user, category, title, body, url):
    alert = Alert(user_id=user.id, business_id=user.business_id, category=category,
                  title=title, body=body, url=url)
    db.add(alert)
    if db.get(PushMute, (user.id, category)):
        return
    devices = db.query(PushSubscription).filter_by(user_id=user.id).all()
    if devices:
        db.flush()
        for device in devices:
            db.add(PushDelivery(alert_id=alert.id, subscription_id=device.id))


def notify_order(db: Session, order: Order, event: str) -> None:
    ref = f"#{order.public_ref}"
    shop = order.seller.name
    buyer_title = {
        "created": "Pedido semanal enviado" if order.recurring_id else "Pedido enviado",
        "approved": "Pedido aprobado",
        "ready": "Pedido listo para envío" if order.wants_shipping else "¡Listo para recoger!",
        "fulfilled": "Pedido entregado",
        "cancelled": "Pedido cancelado",
        "paid": "Pago confirmado",
        "appointment": "Tu cita empieza en una hora",
    }.get(event)
    seller_title = {
        "created": "Nuevo pedido semanal" if order.recurring_id else "Nuevo pedido",
        "edited": "Pedido modificado",
        "cancelled": "Pedido cancelado",
        "paid": "Pago recibido",
        "pending": "Pedido pendiente de revisión",
        "appointment": "Cita en una hora",
    }.get(event)
    category = {"paid": "payments", "appointment": "reminders", "pending": "reminders"}.get(event)
    buyer = order.buyer
    if (buyer_title and buyer.is_active and buyer.business_id == order.buying_business_id):
        publish(db, buyer, category or "orders", buyer_title, f"{shop} · Pedido {ref}",
                f"/orders?role=placed#order-{order.id}")
    if seller_title:
        for person in staff(db, order.selling_business_id):
            publish(db, person, category or "sales", seller_title, f"{shop} · Pedido {ref}",
                    f"/orders?role=received#order-{order.id}")

    now = datetime.now(UTC)
    if event == "created" and order.status == "pending":
        db.add(OrderReminder(order_id=order.id, kind="pending", due=now + timedelta(minutes=5)))
    if event == "approved" and order.scheduled_at:
        slot = order.scheduled_at
        if not slot.tzinfo:
            slot = slot.replace(tzinfo=UTC)
        if slot > now + timedelta(hours=1):
            db.merge(OrderReminder(order_id=order.id, kind="appointment", due=slot - timedelta(hours=1)))


def notify_commission(db, row):
    if row.status == "requested":
        for person in staff(db, row.selling_business_id):
            publish(db, person, "commissions", "Nueva solicitud de encargo",
                    f"Encargo #{row.id} · Prepara una cotización", f"/business#commission-{row.id}")
    elif row.status == "quoted" and row.buyer.is_active and row.buyer.business_id == row.buying_business_id:
        publish(db, row.buyer, "commissions", "Cotización disponible",
                f"Revisa tu encargo #{row.id}", f"/account#commission-{row.id}")


def notify_stock(db, listing, target):
    name = listing.name if target is listing else f"{listing.name} · {target.name}"
    for person in staff(db, listing.catalog.business_id):
        publish(db, person, "stock", "Pocas existencias", f"{name} · Quedan {target.stock}", "/business")
