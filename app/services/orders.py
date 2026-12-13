import secrets
from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, selectinload

from app.services.notifications import notify_stock
from app.models import (
    LISTING_APPOINTMENT,
    LISTING_COMMISSION,
    LISTING_PHYSICAL,
    PAYMENT_UNPAID,
    Business,
    Listing,
    ListingVariant,
    Order,
    OrderItem,
    RecurringOrder,
    SystemSettings,
    User,
)
from app.pricing import line_cost, money, shipping_total
from app.schemas import LineConflict, OrderLineIn, QuotedLine, QuoteOut
from app.services.catalog import get_variant, get_visible_listing


def settings_row(db: Session) -> SystemSettings:
    row = db.query(SystemSettings).first()
    if not row:
        row = SystemSettings()
        db.add(row)
        db.flush()
    return row


def new_ref() -> str:
    return secrets.token_hex(4).upper()


def is_seller_staff(user: User, selling_business_id: int) -> bool:
    return bool(user.business_id == selling_business_id and user.is_business_manager)


def is_buyer_party(user: User, order: Order) -> bool:
    if order.buying_user_id == user.id:
        return True
    return bool(user.business_id and order.buying_business_id == user.business_id)


def can_view_order(user: User, order: Order) -> bool:
    if user.is_platform_admin:
        return True
    if is_buyer_party(user, order):
        return True
    return is_seller_staff(user, order.selling_business_id)


def can_edit_pending(user: User, order: Order) -> bool:
    if order.status != "pending":
        return False
    return can_view_order(user, order)


def can_approve(user: User, order: Order) -> bool:
    return user.is_platform_admin or is_seller_staff(user, order.selling_business_id)


def quote_lines(
    db: Session,
    user: User | None,
    selling_business_id: int,
    items: list[OrderLineIn],
    wants_shipping: bool,
    scheduled_at: datetime | None = None,
) -> QuoteOut:
    seller = db.get(Business, selling_business_id)
    if not seller:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Shop not found.")
    quoted: list[QuotedLine] = []
    conflicts: list[LineConflict] = []
    subtotal = money(0)
    needs_slot = False
    ships = False
    for line in items:
        listing = get_visible_listing(db, line.listing_id, user)
        if not listing or listing.catalog.business_id != selling_business_id:
            conflicts.append(
                LineConflict(
                    listing_id=line.listing_id,
                    name="Unknown item",
                    quantity=line.quantity,
                    min_order_qty=1,
                    error="This item is not available from this shop.",
                )
            )
            continue
        if listing.kind == LISTING_COMMISSION:
            conflicts.append(
                LineConflict(
                    listing_id=listing.id,
                    name=listing.name,
                    quantity=line.quantity,
                    min_order_qty=1,
                    error="Commission listings need a request, not a cart checkout.",
                )
            )
            continue
        variant = get_variant(listing, line.variant_id)
        if line.variant_id and not variant:
            conflicts.append(
                LineConflict(
                    listing_id=listing.id,
                    name=listing.name,
                    quantity=line.quantity,
                    min_order_qty=listing.min_order_qty,
                    error="Choose a valid variant.",
                )
            )
            continue
        if listing.kind == LISTING_APPOINTMENT:
            needs_slot = True
        if listing.kind == LISTING_PHYSICAL and seller.category and seller.category.physical_ship:
            ships = True
        unit = variant.unit_price if variant and variant.unit_price is not None else listing.unit_price
        stock = variant.stock if variant and variant.stock is not None else listing.stock
        display = listing.name if not variant else f"{listing.name} ({variant.name})"
        total, error = line_cost(
            line.quantity,
            unit,
            listing.min_order_qty,
            listing.preferential_after_qty,
            listing.preferential_unit_price,
        )
        if error is None and stock is not None and line.quantity > stock:
            error = f"Only {stock} in stock."
        quoted.append(
            QuotedLine(
                listing_id=listing.id,
                name=display,
                quantity=line.quantity,
                variant_id=variant.id if variant else None,
                variant_name=variant.name if variant else None,
                unit_price=unit,
                min_order_qty=listing.min_order_qty,
                preferential_after_qty=listing.preferential_after_qty,
                preferential_unit_price=listing.preferential_unit_price,
                line_total=total,
                conflict=error,
            )
        )
        if error:
            conflicts.append(
                LineConflict(
                    listing_id=listing.id,
                    name=display,
                    quantity=line.quantity,
                    min_order_qty=listing.min_order_qty,
                    error=error,
                )
            )
        else:
            subtotal += total
    if needs_slot and not scheduled_at:
        conflicts.append(
            LineConflict(
                listing_id=0,
                name="Appointment",
                quantity=1,
                min_order_qty=1,
                error="Bookings need a scheduled time.",
            )
        )
    if wants_shipping and not ships:
        wants_shipping = False
    ship = shipping_total(wants_shipping, seller.shipping_flat_cost)
    return QuoteOut(
        selling_business_id=selling_business_id,
        items=quoted,
        conflicts=conflicts,
        subtotal=subtotal,
        shipping_cost=ship,
        total=money(subtotal + ship) if not conflicts else money(0),
        wants_shipping=wants_shipping,
        allow_unpaid_orders=seller.allow_unpaid_orders,
        ok=not conflicts and bool(quoted),
    )


def quote_recurring(db: Session, user: User, row: RecurringOrder) -> QuoteOut:
    lines = [
        OrderLineIn(listing_id=item.listing_id, quantity=item.quantity, variant_id=item.variant_id)
        for item in row.items
    ]
    return quote_lines(db, user, row.selling_business_id, lines, row.wants_shipping)


def raise_if_conflicts(quote: QuoteOut) -> None:
    if quote.conflicts:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "message": "One or more items cannot be ordered as requested.",
                "conflicts": [c.model_dump() for c in quote.conflicts],
            },
        )
    if not quote.ok:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The order is empty or invalid.")


def resolve_contact(user: User, contact_type: str | None, contact_value: str | None) -> tuple[str, str]:
    if user.business:
        return user.business.preferred_contact_type, user.business.preferred_contact_value
    ctype = contact_type or user.preferred_contact_type
    cval = contact_value or user.preferred_contact_value
    if not ctype or not cval:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Orders need a preferred contact method (type and value).",
        )
    return ctype, cval


def _adjust_stock(db: Session, listing_id: int, variant_id: int | None, delta: int) -> None:
    # Lock inventory at reservation time. A quote may have become stale.
    target = db.query(Listing).filter_by(id=listing_id).populate_existing().with_for_update().first()
    listing = target
    if variant_id:
        variant = (db.query(ListingVariant).filter_by(id=variant_id, listing_id=listing_id)
                   .populate_existing().with_for_update().first())
        if variant and variant.stock is not None:
            target = variant
    if target is None or target.stock is None:
        return
    if target.stock + delta < 0:
        raise HTTPException(409, "Ya no hay suficientes unidades disponibles.")
    initial = db.info.setdefault("initial_stock", {}).setdefault(target, target.stock)
    target.stock += delta
    if initial > 5 >= target.stock:
        notify_stock(db, listing, target)
        db.info["initial_stock"][target] = target.stock
    db.flush()


def release_stock(db: Session, order: Order) -> None:
    for existing in order.items:
        if existing.listing_id:
            _adjust_stock(db, existing.listing_id, existing.variant_id, existing.quantity)


def apply_quote_to_order(order: Order, quote: QuoteOut, db: Session) -> None:
    order.items.clear()
    db.flush()
    for line in quote.items:
        order.items.append(
            OrderItem(
                listing_id=line.listing_id,
                listing_name=line.name,
                variant_id=line.variant_id,
                variant_name=line.variant_name,
                quantity=line.quantity,
                unit_price=line.unit_price,
                min_order_qty=line.min_order_qty,
                preferential_after_qty=line.preferential_after_qty,
                preferential_unit_price=line.preferential_unit_price,
                line_total=line.line_total,
            )
        )
        _adjust_stock(db, line.listing_id, line.variant_id, -line.quantity)
    order.subtotal = quote.subtotal
    order.shipping_cost = quote.shipping_cost
    order.total = quote.total
    order.wants_shipping = quote.wants_shipping


def create_commission_order(
    db: Session,
    user: User,
    listing: Listing,
    quoted_price,
    notes: str,
    pay_later: bool,
) -> Order:
    seller_id = listing.catalog.business_id
    if user.business_id == seller_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A shop cannot order from itself.")
    ctype, cval = resolve_contact(user, None, None)
    price = money(quoted_price)
    order = Order(
        public_ref=new_ref(),
        buying_user_id=user.id,
        buying_business_id=user.business_id,
        selling_business_id=seller_id,
        status="pending",
        payment_status=PAYMENT_UNPAID,
        pay_later=pay_later,
        notes=notes or "",
        contact_type=ctype,
        contact_value=cval,
        subtotal=price,
        total=price,
    )
    db.add(order)
    db.flush()
    order.items.append(
        OrderItem(
            listing_id=listing.id,
            listing_name=listing.name,
            quantity=1,
            unit_price=price,
            min_order_qty=1,
            line_total=price,
        )
    )
    return order


def create_order(
    db: Session,
    user: User,
    selling_business_id: int,
    items: list[OrderLineIn],
    wants_shipping: bool,
    contact_type: str | None,
    contact_value: str | None,
    notes: str,
    pay_later: bool = False,
    scheduled_at: datetime | None = None,
    recurring_id: int | None = None,
) -> Order:
    if user.business_id == selling_business_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A shop cannot order from itself.")
    seller = db.get(Business, selling_business_id)
    if not seller:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Shop not found.")
    quote = quote_lines(db, user, selling_business_id, items, wants_shipping, scheduled_at)
    raise_if_conflicts(quote)
    ctype, cval = resolve_contact(user, contact_type, contact_value)
    order = Order(
        public_ref=new_ref(),
        buying_user_id=user.id,
        buying_business_id=user.business_id,
        selling_business_id=selling_business_id,
        status="pending",
        payment_status=PAYMENT_UNPAID,
        pay_later=pay_later,
        notes=notes or "",
        contact_type=ctype,
        contact_value=cval,
        scheduled_at=scheduled_at,
        recurring_id=recurring_id,
    )
    db.add(order)
    db.flush()
    apply_quote_to_order(order, quote, db)
    return order


def load_order(db: Session, order_id: int) -> Order | None:
    return (
        db.query(Order)
        .options(
            selectinload(Order.items),
            selectinload(Order.payments),
            selectinload(Order.seller),
            selectinload(Order.buyer_business),
        )
        .filter(Order.id == order_id)
        .first()
    )


def list_orders_for(
    db: Session,
    user: User,
    *,
    role: str | None = None,
    status: str | None = None,
) -> list[Order]:
    q = (
        db.query(Order)
        .options(
            selectinload(Order.items),
            selectinload(Order.payments),
            selectinload(Order.seller),
            selectinload(Order.buyer_business),
        )
    )
    if user.is_platform_admin:
        scoped = q
    elif user.business_id:
        scoped = q.filter(
            (Order.buying_business_id == user.business_id) | (Order.selling_business_id == user.business_id)
        )
    else:
        scoped = q.filter(Order.buying_user_id == user.id)
    if role == "placed":
        if user.business_id:
            scoped = scoped.filter(Order.buying_business_id == user.business_id)
        else:
            scoped = scoped.filter(Order.buying_user_id == user.id, Order.buying_business_id.is_(None))
    elif role == "received":
        if not user.business_id and not user.is_platform_admin:
            return []
        if user.business_id:
            scoped = scoped.filter(Order.selling_business_id == user.business_id)
    if status:
        scoped = scoped.filter(Order.status == status)
    return scoped.order_by(Order.id.desc()).all()
