from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user, get_current_user_optional
from app.models import Alert, Order, OrderReminder, PushDelivery, User
from app.schemas import OrderCreateIn, OrderLineIn, OrderOut, OrderUpdateIn, QuoteIn, QuoteOut
from app.services.payments import lock_order
from app.services.audit import log_event
from app.services.notifications import notify_order
from app.services.orders import (
    can_approve,
    can_edit_pending,
    can_view_order,
    create_order,
    list_orders_for,
    load_order,
    quote_lines,
    raise_if_conflicts,
    resolve_contact,
    release_stock,
    apply_quote_to_order,
)

router = APIRouter(prefix="/api/orders", tags=["Orders"])

ALLOWED_STATUS = {"pending", "approved", "ready", "fulfilled", "cancelled"}
SELLER_STATUSES = {"approved", "ready", "fulfilled"}


@router.post("/quote", response_model=QuoteOut, summary="Price an order without submitting")
def quote(
    payload: QuoteIn,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
) -> QuoteOut:
    return quote_lines(
        db, user, payload.selling_business_id, payload.items, payload.wants_shipping, payload.scheduled_at
    )


@router.post("", response_model=OrderOut, status_code=201, summary="Submit an order for one shop")
def submit_order(
    payload: OrderCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Order:
    order = create_order(
        db,
        user,
        payload.selling_business_id,
        payload.items,
        payload.wants_shipping,
        payload.contact_type,
        payload.contact_value,
        payload.notes,
        pay_later=False,
        scheduled_at=payload.scheduled_at,
    )
    log_event(db, user, "order.create", "order", order.id, order.public_ref)
    notify_order(db, order, "created")
    db.commit()
    loaded = load_order(db, order.id)
    assert loaded
    return loaded


@router.get("", response_model=list[OrderOut], summary="Orders you placed or received")
def list_orders(
    role: str | None = None,
    order_status: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[Order]:
    if role not in {None, "", "placed", "received"}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "role must be placed or received.")
    if order_status not in {None, "", *ALLOWED_STATUS}:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "status must be pending, approved, ready, fulfilled, or cancelled.",
        )
    return list_orders_for(db, user, role=role or None, status=order_status or None)


@router.get("/{order_id}", response_model=OrderOut)
def get_order(order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Order:
    order = load_order(db, order_id)
    if not order or not can_view_order(user, order):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found.")
    return order


@router.patch("/{order_id}", response_model=OrderOut)
def update_order(
    order_id: int,
    payload: OrderUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Order:
    order = lock_order(db, order_id)
    if not order or not can_view_order(user, order):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found.")

    if order.payment_status == "checkout":
        raise HTTPException(409, "El pago está en curso. Espera su confirmación o vencimiento.")
    if order.payment_status in {"paid", "recorded"} and payload.status == "cancelled":
        raise HTTPException(409, "Hay un cobro registrado. Revisa el pago antes de cancelar.")
    if payload.status and payload.status not in ALLOWED_STATUS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unknown status.")

    status_changed = payload.status and payload.status != order.status
    if status_changed:
        if payload.status in SELLER_STATUSES and not can_approve(user, order):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the selling shop can approve, mark ready, or fulfill.")
        if payload.status == "cancelled" and not can_edit_pending(user, order) and not can_approve(user, order):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This order can no longer be cancelled.")
        if payload.status not in {"cancelled", *SELLER_STATUSES} and not can_edit_pending(user, order):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This order is locked.")
        if payload.status in SELLER_STATUSES and order.status == "cancelled":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cancelled orders cannot be reopened here.")
        if payload.status == "cancelled":
            if order.status == "fulfilled":
                raise HTTPException(409, "El pedido ya fue entregado.")
            release_stock(db, order)
        order.status = payload.status
        log_event(db, user, "order.status", "order", order.id, payload.status)

    content_change = any(
        v is not None
        for v in (
            payload.items,
            payload.wants_shipping,
            payload.contact_type,
            payload.contact_value,
            payload.notes,
            payload.scheduled_at,
            payload.pay_later,
        )
    )
    if content_change:
        if order.payment_status != 'unpaid':
            raise HTTPException(409, 'El pedido tiene un pago registrado.')
        if not can_edit_pending(user, order):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Orders can only be edited before they are approved.")
        if payload.items is not None or payload.wants_shipping is not None or payload.scheduled_at is not None:
            lines = (
                payload.items
                if payload.items is not None
                else [
                    OrderLineIn(listing_id=i.listing_id or 0, quantity=i.quantity, variant_id=i.variant_id)
                    for i in order.items
                ]
            )
            wants = order.wants_shipping if payload.wants_shipping is None else payload.wants_shipping
            scheduled = order.scheduled_at if payload.scheduled_at is None else payload.scheduled_at
            release_stock(db, order)
            quote = quote_lines(db, user, order.selling_business_id, lines, wants, scheduled)
            raise_if_conflicts(quote)
            apply_quote_to_order(order, quote, db)
            order.scheduled_at = scheduled
        if payload.notes is not None:
            order.notes = payload.notes
        if payload.pay_later is not None:
            order.pay_later = payload.pay_later
        if payload.contact_type is not None or payload.contact_value is not None:
            ctype, cval = resolve_contact(
                user,
                payload.contact_type or order.contact_type,
                payload.contact_value or order.contact_value,
            )
            order.contact_type = ctype
            order.contact_value = cval

    if status_changed or content_change:
        notify_order(db, order, order.status if status_changed else "edited")
    db.commit()
    loaded = load_order(db, order.id)
    assert loaded
    return loaded


@router.delete("/{order_id}", summary="Delete a pending order")
def delete_order(order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    order = lock_order(db, order_id)
    if not order or not can_view_order(user, order):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found.")
    if order.payment_status != "unpaid" or order.status != "pending":
        raise HTTPException(409, "Solo puedes borrar pedidos pendientes sin pagos.")
    release_stock(db, order)
    db.query(OrderReminder).filter_by(order_id=order.id).delete()
    for role in ("placed", "received"):
        alerts = db.query(Alert).filter_by(url=f"/orders?role={role}#order-{order.id}")
        db.query(PushDelivery).filter(PushDelivery.alert_id.in_(alerts.with_entities(Alert.id))).delete(
            synchronize_session=False)
        alerts.update({"url": f"/orders?role={role}"})
    db.delete(order)
    db.commit()
    return {"ok": True}
