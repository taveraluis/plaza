import stripe
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Checkout, Order, Payment, User
from app.services.notifications import notify_order
from app.services.orders import can_approve, is_buyer_party


def lock_order(db: Session, order_id: int) -> Order:
    order = db.query(Order).filter_by(id=order_id).with_for_update().first()
    if not order:
        raise HTTPException(404, "Pedido no encontrado.")
    return order


def start_checkout(db: Session, order: Order, user: User) -> str:
    settings = get_settings()
    if not settings.stripe_enabled:
        raise HTTPException(503, "Los pagos en línea están desactivados.")
    if not is_buyer_party(user, order):
        raise HTTPException(403, "Solo el comprador puede pagar.")
    if order.status not in ("approved", "ready") or order.total <= 0:
        raise HTTPException(409, "Se necesita un pedido aprobado con saldo pendiente.")
    attempts = db.query(Checkout).filter_by(order_id=order.id)
    if order.payment_status == "checkout":
        return attempts.filter_by(state="open").one().url
    if order.payment_status != "unpaid":
        raise HTTPException(409, "Este pedido ya está pagado.")

    base = settings.public_base_url.rstrip("/")
    try:
        session = stripe.checkout.Session.create(
            api_key=settings.stripe_secret_key,
            idempotency_key=f"plaza-{order.public_ref}-{attempts.count()}",
            mode="payment",
            payment_method_types=["card"],
            client_reference_id=order.public_ref,
            metadata={"plaza_order": order.public_ref},
            success_url=f"{base}/orders?role=placed&checkout=return",
            cancel_url=f"{base}/orders?role=placed",
            line_items=[{
                "quantity": 1,
                "price_data": {
                    "currency": "mxn",
                    "unit_amount": int(order.total * 100),
                    "product_data": {"name": f"Pedido {order.public_ref} · {order.seller.name}"},
                },
            }],
        )
    except stripe.StripeError as exc:
        raise HTTPException(502, "Stripe no pudo abrir el pago. Inténtalo de nuevo.") from exc
    db.add(Checkout(order_id=order.id, session_id=session.id, url=session.url))
    order.payment_status = "checkout"
    db.commit()
    return session.url


def record_collected(db: Session, order: Order, user: User) -> None:
    if not can_approve(user, order):
        raise HTTPException(403, "Solo el negocio puede confirmar el cobro.")
    if order.payment_status != "unpaid" or order.status not in ("approved", "ready", "fulfilled"):
        raise HTTPException(409, "No se puede registrar este cobro.")
    db.add(Payment(order_id=order.id, amount=order.total, status="succeeded",
                   provider="direct", payer_label=f"Cobrado por {user.username}"))
    order.payment_status = "recorded"
    notify_order(db, order, "paid")
    db.commit()


def settle(db: Session, event) -> None:
    if event.type not in {"checkout.session.completed", "checkout.session.expired"}:
        return
    session = event.data.object
    if not session.get("metadata", {}).get("plaza_order"):
        return
    attempt = db.query(Checkout).filter_by(session_id=session.id).with_for_update().first()
    if not attempt:
        raise HTTPException(409, "Sesión sin registrar.")
    if attempt.state != "open":
        return
    order = lock_order(db, attempt.order_id)
    if order.payment_status != "checkout" or session.client_reference_id != order.public_ref:
        raise HTTPException(409, "Pedido incorrecto.")
    if event.type == "checkout.session.expired":
        attempt.state = "expired"
        order.payment_status = "unpaid"
    else:
        if (session.payment_status != "paid" or session.currency != "mxn"
                or session.amount_total != int(order.total * 100) or not session.payment_intent):
            raise HTTPException(409, "El cobro no coincide con el pedido.")
        attempt.state = "paid"
        order.payment_status = "paid"
        notify_order(db, order, "paid")
        db.add(Payment(order_id=order.id, amount=order.total, status="succeeded",
                       provider="stripe", payer_label="Stripe Checkout",
                       stripe_payment_intent_id=session.payment_intent))
    db.commit()
